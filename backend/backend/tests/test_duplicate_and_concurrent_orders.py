"""Repeated and simultaneous requests must not create a second charge, payment or stock deduction.

Every test fires real concurrent transactions and then counts the rows and totals in the database."""
import contextvars
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)
from utils.database import add_invoice_items, add_visit_charge_to_invoice, create_invoice, record_invoice_payment, tenant_scope

N = 6


def together(fn, *args, **kwargs):
    with ThreadPoolExecutor(max_workers=N) as pool:
        futures = [pool.submit(contextvars.copy_context().run, fn, *args, **kwargs) for _ in range(N)]
        return [f.result() for f in futures]


@pytest.fixture
def visit(owner_cursor):
    tag = uuid.uuid4().hex[:8]
    patient, medicine = f"DUP-{tag}", f"Dupamol {tag}"
    owner_cursor.execute("INSERT INTO patients (patient_id, name, last_name, hospital_id) VALUES (%s, 'Dup', 'Test', 1)", (patient,))
    owner_cursor.execute(
        "INSERT INTO appointments (patient_id, patient_name, hospital_id, status, appointment_date, visit_type, token_no) "
        "VALUES (%s, 'Dup Test', 1, 'checked_in', NOW(), 'OP', 1) RETURNING id", (patient,))
    appointment = owner_cursor.fetchone()[0]

    def one(sql, *params):
        owner_cursor.execute(sql, params)
        return owner_cursor.fetchone()[0]

    class Visit:
        pass

    v = Visit()
    v.patient, v.appointment, v.medicine, v.one, v.cursor = patient, appointment, medicine, one, owner_cursor
    with tenant_scope(1):
        yield v
    owner_cursor.execute("DELETE FROM invoice_items WHERE invoice_id IN (SELECT id FROM invoices WHERE patient_id = %s)", (patient,))
    owner_cursor.execute("DELETE FROM invoice_payments WHERE invoice_id IN (SELECT id FROM invoices WHERE patient_id = %s)", (patient,))
    owner_cursor.execute("DELETE FROM pharmacy_inventory WHERE medicine_name = %s", (medicine,))
    for table in ("pharmacy_sales", "pharmacy_prescriptions", "invoices", "appointments", "patients"):
        owner_cursor.execute(f"DELETE FROM {table} WHERE patient_id = %s", (patient,))


def invoices_of(v):
    return v.one("SELECT COUNT(*) FROM invoices WHERE patient_id = %s", v.patient)


def test_the_same_invoice_raised_at_once_is_one_invoice(visit):
    data = {"invoice_no": f"INV-{visit.patient}", "patient_id": visit.patient, "module": "LAB", "total_amount": 500}
    ids = together(create_invoice, data, hospital_id=1)
    assert len(set(ids)) == 1 and invoices_of(visit) == 1


def test_orders_charged_at_once_share_one_visit_invoice_with_the_right_total(visit):
    item = [{"description": "Serum creatinine", "category": "Laboratory", "quantity": 1, "unit_price": 100}]
    together(add_visit_charge_to_invoice, visit.appointment, item, hospital_id=1)
    assert invoices_of(visit) == 1
    lines = visit.one("SELECT COALESCE(SUM(total),0) FROM invoice_items i JOIN invoices v ON v.id = i.invoice_id WHERE v.patient_id = %s", visit.patient)
    total = visit.one("SELECT total_amount FROM invoices WHERE patient_id = %s", visit.patient)
    assert float(total) == float(lines)


def test_idempotent_invoice_lines_sent_at_once_are_stored_once(visit):
    invoice = create_invoice({"invoice_no": f"INV-{visit.patient}", "patient_id": visit.patient, "module": "LAB", "total_amount": 100}, hospital_id=1)
    together(add_invoice_items, invoice, [{"description": "CBC", "category": "Laboratory", "unit_price": 100}], idempotent=True)
    assert visit.one("SELECT COUNT(*) FROM invoice_items WHERE invoice_id = %s", invoice) == 1


def test_a_payment_submitted_at_once_is_taken_once(visit):
    invoice = create_invoice({"invoice_no": f"INV-{visit.patient}", "patient_id": visit.patient, "module": "LAB", "total_amount": 500}, hospital_id=1)
    ids = together(record_invoice_payment, invoice, {"amount": 200, "payment_mode": "cash", "idempotency_key": "k1"}, hospital_id=1)
    assert len(set(ids)) == 1
    assert float(visit.one("SELECT paid_amount FROM invoices WHERE id = %s", invoice)) == 200


@pytest.fixture
def client(monkeypatch):
    from app import app
    from core.auth import SESSION_COOKIE_NAME
    from shared import session_auth

    user = {"id": 1, "username": "duppharm", "hospital_id": 1, "role": "staff", "role_key": "ROLE_PHARMACIST",
            "access_role": "pharmacist", "user_type": "normal", "status": "active",
            "module_access": ["dashboard", "pharmacy", "pharmacy.prescriptions", "pharmacy.sales"]}
    monkeypatch.setattr(session_auth, "get_session_user", lambda token: user if token == "ok" else None)
    monkeypatch.setitem(app.config, "TESTING", True)      # CSRF is covered by the security tests

    def post(url, body):
        c = app.test_client()
        c.set_cookie(SESSION_COOKIE_NAME, "ok")
        return c.post(url, json=body)

    return post


def stock(v, batch, qty, expiry="2030-01-01"):
    v.cursor.execute(
        "INSERT INTO pharmacy_inventory (medicine_name, batch_no, quantity, unit_price, expiry_date, hospital_id) VALUES (%s, %s, %s, 2, %s, 1)",
        (v.medicine, batch, qty, expiry))


def batches(v):
    v.cursor.execute("SELECT batch_no, quantity FROM pharmacy_inventory WHERE medicine_name = %s", (v.medicine,))
    return dict(v.cursor.fetchall())


def prescription(v, qty, price=0):
    v.cursor.execute(
        "INSERT INTO pharmacy_prescriptions (hospital_id, patient_id, doctor_username, status, medicines_json) VALUES (1, %s, 'dupdoc', 'pending', %s) RETURNING id",
        (v.patient, json.dumps([{"name": v.medicine, "quantity": qty, "unit_price": price}])))
    return v.cursor.fetchone()[0]


def test_dispensing_the_same_prescription_at_once_deducts_stock_once(visit, client):
    stock(visit, "A", 100)
    rx = prescription(visit, 10)
    codes = sorted(r.status_code for r in together(client, f"/api/pharmacy/prescriptions/{rx}/fulfill", {"uhid": visit.patient}))
    assert codes == [200] + [400] * (N - 1)
    assert batches(visit) == {"A": 90}
    assert visit.one("SELECT COUNT(*) FROM pharmacy_sales WHERE patient_id = %s", visit.patient) == 1


def test_two_prescriptions_cannot_both_take_the_last_stock(visit, client):
    stock(visit, "A", 10)
    first, second = prescription(visit, 8), prescription(visit, 8)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(contextvars.copy_context().run, client, f"/api/pharmacy/prescriptions/{rx}/fulfill", {"uhid": visit.patient})
                   for rx in (first, second)]
        codes = sorted(f.result().status_code for f in futures)
    assert codes == [200, 409] and batches(visit) == {"A": 2}


def test_dispensing_takes_the_quantity_once_from_the_earliest_expiring_batches(visit, client):
    """It used to take the whole quantity from every batch of the medicine, expired ones included."""
    stock(visit, "LATE", 50, "2031-01-01")
    stock(visit, "SOON", 6, "2029-01-01")
    stock(visit, "EXPIRED", 40, "2020-01-01")
    rx = prescription(visit, 10)
    assert client(f"/api/pharmacy/prescriptions/{rx}/fulfill", {"uhid": visit.patient}).status_code == 200
    assert batches(visit) == {"SOON": 0, "LATE": 46, "EXPIRED": 40}


def test_verifying_a_prescription_does_not_charge_it_again(visit, client):
    rx = prescription(visit, 5, price=2)
    visit.cursor.execute("UPDATE pharmacy_prescriptions SET appointment_id = %s WHERE id = %s", (visit.appointment, rx))
    for _ in range(2):
        assert client(f"/api/pharmacy/prescriptions/{rx}/verify", {}).status_code == 200
    together(client, f"/api/pharmacy/prescriptions/{rx}/verify", {})
    assert float(visit.one("SELECT COALESCE(SUM(total_amount),0) FROM invoices WHERE patient_id = %s", visit.patient)) == 10


def billing_client(monkeypatch, hospital_id):
    from app import app
    from core.auth import SESSION_COOKIE_NAME
    from shared import session_auth

    user = {"id": 1, "username": "biller", "hospital_id": hospital_id, "role": "staff", "role_key": "ROLE_BILLING",
            "access_role": "billing", "user_type": "normal", "status": "active",
            "module_access": ["dashboard", "billing", "billing.invoices", "billing.claims"]}
    monkeypatch.setattr(session_auth, "get_session_user", lambda token: user if token == "ok" else None)
    monkeypatch.setitem(app.config, "TESTING", True)

    def client():
        c = app.test_client()
        c.set_cookie(SESSION_COOKIE_NAME, "ok")
        return c

    return client


def test_a_claim_submitted_at_once_is_one_claim(visit, monkeypatch):
    invoice = create_invoice({"invoice_no": f"INV-{visit.patient}", "patient_id": visit.patient, "module": "IP", "total_amount": 900}, hospital_id=1)
    client = billing_client(monkeypatch, 1)
    body = {"invoice_id": invoice, "insurer_name": "Test Insurer", "claim_amount": 900}
    responses = together(lambda: client().post("/api/billing/claims", json=body))
    assert [r.status_code for r in responses] == [200] * N
    assert len({r.get_json()["claim_id"] for r in responses}) == 1
    assert visit.one("SELECT COUNT(*) FROM insurance_claims WHERE invoice_id = %s", invoice) == 1
    visit.cursor.execute("DELETE FROM insurance_claims WHERE invoice_id = %s", (invoice,))


def test_another_hospital_cannot_read_or_claim_an_invoice(visit, monkeypatch):
    invoice = create_invoice({"invoice_no": f"INV-{visit.patient}", "patient_id": visit.patient, "module": "IP", "total_amount": 900}, hospital_id=1)
    add_invoice_items(invoice, [{"description": "Private room", "unit_price": 900}])
    client = billing_client(monkeypatch, 999999)
    assert client().get(f"/api/billing/invoices/{invoice}/items").status_code == 404
    claim = {"invoice_id": invoice, "insurer_name": "Test Insurer", "claim_amount": 900}
    assert client().post("/api/billing/claims", json=claim).status_code == 404
    assert client().post(f"/api/billing/invoices/{invoice}/items", json={"items": [{"description": "x"}]}).status_code == 404
    assert visit.one("SELECT COUNT(*) FROM insurance_claims WHERE invoice_id = %s", invoice) == 0


def test_investigations_sent_at_once_or_again_are_ordered_and_charged_once(visit):
    from utils.database import create_op_diagnostic_orders

    orders = [{"test_name": "CBC", "order_type": "lab", "amount": 300},
              {"test_name": "Chest X-Ray", "order_type": "radiology", "amount": 600}]
    together(create_op_diagnostic_orders, visit.appointment, orders, hospital_id=1)
    again = create_op_diagnostic_orders(visit.appointment, orders + [{"test_name": "CBC", "order_type": "lab", "amount": 300}], hospital_id=1)
    assert sorted(again["already_ordered"]) == ["CBC", "CBC", "Chest X-Ray"]
    assert visit.one("SELECT COUNT(*) FROM diagnostics WHERE patient_id = %s", visit.patient) == 2
    assert float(visit.one("SELECT total_amount FROM invoices WHERE patient_id = %s", visit.patient)) == 900
    visit.cursor.execute("DELETE FROM diagnostics WHERE patient_id = %s", (visit.patient,))


def test_a_deliberate_repeat_investigation_is_still_possible(visit):
    from utils.database import create_op_diagnostic_orders

    sugar = {"test_name": "Blood Glucose", "order_type": "lab", "amount": 50}
    create_op_diagnostic_orders(visit.appointment, [sugar], hospital_id=1)
    create_op_diagnostic_orders(visit.appointment, [{**sugar, "repeat": True}], hospital_id=1)
    assert visit.one("SELECT COUNT(*) FROM diagnostics WHERE patient_id = %s", visit.patient) == 2
    visit.cursor.execute("DELETE FROM diagnostics WHERE patient_id = %s", (visit.patient,))


def test_different_visits_billed_at_once_each_get_their_own_invoice_number(owner_cursor):
    """Found under load: the number was MAX(id)+1, so two visits billed together collided and one request failed. The appointment lock
    hid it from the tests above, which all bill one visit."""
    patient = f"NUM-{uuid.uuid4().hex[:8]}"
    appointments = []
    for _ in range(N):
        owner_cursor.execute("INSERT INTO appointments (hospital_id, patient_id, patient_name, appointment_date, visit_type, token_no) VALUES (1, %s, 'Numbering', NOW(), 'OP', 1) RETURNING id", (patient,))
        appointments.append(owner_cursor.fetchone()[0])
    item = [{"description": "CBC", "category": "Laboratory", "quantity": 1, "unit_price": 100}]
    try:
        with tenant_scope(1), ThreadPoolExecutor(max_workers=N) as pool:
            charged = [f.result() for f in [pool.submit(contextvars.copy_context().run, add_visit_charge_to_invoice, a, item, 1) for a in appointments]]
        assert len({c["invoice_no"] for c in charged}) == N
    finally:
        owner_cursor.execute("DELETE FROM invoice_items WHERE invoice_id IN (SELECT id FROM invoices WHERE patient_id = %s)", (patient,))
        owner_cursor.execute("DELETE FROM invoices WHERE patient_id = %s", (patient,))
        owner_cursor.execute("DELETE FROM appointments WHERE patient_id = %s", (patient,))
