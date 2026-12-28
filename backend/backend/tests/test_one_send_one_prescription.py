"""One send from the doctor screen is one pharmacy prescription, and saving a consultation alone sends nothing."""
import uuid

import pytest

from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)
from utils.database import create_op_diagnostic_orders, list_pending_pharmacy_prescriptions, save_op_consultation, send_visit_prescription, tenant_scope

MEDS = '[{"name": "Paracetamol", "quantity": 15}]'


@pytest.fixture
def visit(owner_cursor):
    patient = f"RXONCE-{uuid.uuid4().hex[:8]}"
    owner_cursor.execute("INSERT INTO patients (patient_id, name, last_name, hospital_id) VALUES (%s, 'Rx', 'Once', 1)", (patient,))
    owner_cursor.execute(
        "INSERT INTO appointments (patient_id, patient_name, hospital_id, status, appointment_date, visit_type, token_no) VALUES (%s, 'Rx Once', 1, 'checked_in', NOW(), 'OP', 1) RETURNING id", (patient,))
    appointment = owner_cursor.fetchone()[0]

    def rows():
        owner_cursor.execute("SELECT status FROM pharmacy_prescriptions WHERE patient_id = %s ORDER BY id", (patient,))
        return [r[0] for r in owner_cursor.fetchall()]

    with tenant_scope(1):
        yield patient, appointment, rows
    for table in ("pharmacy_prescriptions", "clinical_notes", "diagnosis_records", "diagnostics", "appointments", "patients"):
        owner_cursor.execute(f"DELETE FROM {table} WHERE patient_id = %s", (patient,))


def consult(appointment):
    return save_op_consultation(appointment, {"diagnosis": "Fever", "medicines": [{"name": "Paracetamol"}]}, hospital_id=1)


def queued(patient):
    return [r for r in list_pending_pharmacy_prescriptions(hospital_id=1) if r["patient_id"] == patient]


def test_saving_the_consultation_queues_nothing(visit):
    patient, appointment, rows = visit
    consult(appointment)
    consult(appointment)
    assert rows() == ["draft"] and queued(patient) == []


def test_sending_turns_the_draft_into_the_only_prescription_however_often_it_is_repeated(visit):
    patient, appointment, rows = visit
    drafted = consult(appointment)["prescription_id"]
    first = send_visit_prescription(1, appointment, patient, "doc", MEDS, smartrx_checked=True)
    again = send_visit_prescription(1, appointment, patient, "doc", MEDS, smartrx_checked=True)
    consult(appointment)
    assert first[:2] == (drafted, True) and again[:2] == (drafted, False)
    assert rows() == ["pending"] and len(queued(patient)) == 1


def test_simultaneous_sends_queue_one(visit):
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    patient, appointment, rows = visit
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(contextvars.copy_context().run, send_visit_prescription, 1, appointment, patient, "doc", MEDS) for _ in range(6)]
        results = [f.result() for f in futures]
    assert len({r[0] for r in results}) == 1 and sum(r[1] for r in results) == 1
    assert rows() == ["pending"]


def test_an_additional_medicine_after_sending_is_its_own_prescription(visit):
    patient, appointment, rows = visit
    send_visit_prescription(1, appointment, patient, "doc", MEDS)
    send_visit_prescription(1, appointment, patient, "doc", '[{"name": "Cetirizine", "quantity": 5}]')
    assert rows() == ["pending", "pending"]


@pytest.mark.parametrize("modules,expected", [(["dashboard", "clinical", "doctor_workflow", "patients", "queue"], 200), (["dashboard"], 403)])
def test_a_doctor_added_through_doctor_master_can_read_the_queue(monkeypatch, modules, expected):
    """Their module list has no "op", so the queue used to answer 403 and their screen stayed empty."""
    from app import app
    from core.auth import SESSION_COOKIE_NAME
    from shared import session_auth

    user = {"id": 1, "username": "queuedoc", "hospital_id": 1, "role": "staff", "role_key": "ROLE_DOCTOR", "access_role": "clinician",
            "user_type": "normal", "module_access": modules, "status": "active"}
    monkeypatch.setattr(session_auth, "get_session_user", lambda token: user if token == "ok" else None)
    client = app.test_client()
    client.set_cookie(SESSION_COOKIE_NAME, "ok")
    assert client.get("/api/queue").status_code == expected


def test_an_investigation_written_and_then_ordered_is_one_row(visit, owner_cursor):
    """Saving the consultation and sending the orders each inserted it: one unbilled copy, typed as a lab test, and one real one."""
    patient, appointment, _ = visit
    sheet = {"diagnosis": "Fever", "tests": [{"name": "Complete Blood Count (CBC)"}, {"name": "Chest X-Ray PA View"}]}
    orders = [{"test_name": "Complete Blood Count (CBC)", "order_type": "lab", "amount": 350},
              {"test_name": "Chest X-Ray PA View", "order_type": "radiology", "amount": 500}]

    def rows():
        owner_cursor.execute("SELECT test_name, order_type, amount, appointment_id, invoice_id IS NOT NULL FROM diagnostics WHERE patient_id = %s ORDER BY id", (patient,))
        return [(r[0], r[1], float(r[2]), r[3], r[4]) for r in owner_cursor.fetchall()]

    save_op_consultation(appointment, sheet, hospital_id=1)
    save_op_consultation(appointment, sheet, hospital_id=1)
    assert len(rows()) == 2
    create_op_diagnostic_orders(appointment, orders, hospital_id=1, actor="doctor")
    save_op_consultation(appointment, sheet, hospital_id=1)
    again = create_op_diagnostic_orders(appointment, orders, hospital_id=1, actor="doctor")
    assert rows() == [("Complete Blood Count (CBC)", "lab", 350.0, appointment, True),
                      ("Chest X-Ray PA View", "radiology", 500.0, appointment, True)]
    assert len(again["already_ordered"]) == 2
    owner_cursor.execute("SELECT COALESCE(SUM(total), 0) FROM invoice_items WHERE invoice_id IN (SELECT id FROM invoices WHERE patient_id = %s)", (patient,))
    assert float(owner_cursor.fetchone()[0]) == 850.0, "charged once"
    owner_cursor.execute("DELETE FROM invoice_items WHERE invoice_id IN (SELECT id FROM invoices WHERE patient_id = %s)", (patient,))
    owner_cursor.execute("DELETE FROM op_timeline WHERE patient_id = %s", (patient,))
    owner_cursor.execute("DELETE FROM invoices WHERE patient_id = %s", (patient,))
