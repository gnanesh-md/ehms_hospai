"""Synthetic patient journeys, run side by side against a throwaway server, with the integrity checks that matter under load.

    LOAD_BASE_URL=http://127.0.0.1:8021 LOAD_PASSWORD=... LOAD_DATABASE_URL=postgresql://...  \
        python tests/load/journey_load.py --users 10 25 50 --journeys 4 --out load.json

NEVER point it at a real hospital: it registers patients, orders, bills and dispenses. Every order, payment and dispense is sent twice at
once, so the figures include duplicate protection. It measures this server on this machine; it is not a capacity certificate.
"""
import argparse
import json
import os
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests

BASE = os.getenv("LOAD_BASE_URL", "").rstrip("/")
TIMEOUT = 60
timings: list[tuple[str, float, int]] = []


def login() -> requests.Session:
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/login", json={"username": os.getenv("LOAD_USERNAME", "admin"), "password": os.environ["LOAD_PASSWORD"]}, timeout=TIMEOUT)
    r.raise_for_status()
    s.get(f"{BASE}/api/queue", timeout=TIMEOUT)      # picks up the CSRF cookie
    return s


def call(base: requests.Session, step: str, method: str, path: str, body=None):
    s = requests.Session()
    s.cookies.update(base.cookies)
    started = time.perf_counter()
    try:
        r = s.request(method, f"{BASE}{path}", json=body, timeout=TIMEOUT, headers={"X-CSRF-Token": s.cookies.get("csrf_token", "")})
        status, data = r.status_code, (r.json() if "json" in r.headers.get("content-type", "") else {})
    except requests.RequestException as exc:
        status, data = 0, {"error": type(exc).__name__}
    timings.append((step, (time.perf_counter() - started) * 1000, status))
    return status, data


def twice(*args):
    with ThreadPoolExecutor(max_workers=2) as pool:
        return [f.result() for f in [pool.submit(call, *args), pool.submit(call, *args)]]


def journey(session) -> dict:
    """One patient, from registration to dispensing. Returns what was created, so the database can be checked against it."""
    tag = uuid.uuid4().hex[:10]
    name, medicine = f"Load{tag}", "Paracetamol"
    made = {"name": name, "failed": []}

    def step(label, method, path, body=None, ok=(200, 201)):
        status, data = call(session, label, method, path, body)
        if status not in ok:
            made["failed"].append(f"{label}: {status} {str(data)[:160]}")
        return data

    patient = step("register", "POST", "/api/patients", {"name": name, "last_name": "Synthetic", "phone": f"9{int(tag[:8], 16) % 10**9:09d}", "gender": "female", "age": 40})
    pid = patient.get("patient_id") or (patient.get("patient") or {}).get("patient_id")
    if not pid:
        made["failed"].append(f"register: no patient id in {str(patient)[:160]}")
        return made
    made["patient_id"] = pid
    when = (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S")
    appt = step("appointment", "POST", "/api/appointments", {"patient_id": pid, "patient_name": f"{name} Synthetic", "visit_type": "OP", "appointment_date": when})
    aid = appt.get("appointment_id") or appt.get("id")
    step("queue", "GET", "/api/queue")
    seen = step("patient record", "GET", f"/api/patients/{pid}")
    got = (seen.get("patient") or seen).get("patient_id")
    if got != pid:
        made["failed"].append(f"patient record: asked for {pid}, got {got}")
    if not aid:
        made["failed"].append(f"appointment: no id in {str(appt)[:160]}")
        return made
    made["appointment_id"] = aid

    orders = {"orders": [{"test_name": "CBC", "order_type": "lab", "amount": 300}, {"test_name": "Chest X-Ray", "order_type": "radiology", "amount": 600}]}
    for status, data in twice(session, "investigation orders", "POST", f"/api/op/visits/{aid}/orders", orders):
        if status not in (200, 201):
            made["failed"].append(f"investigation orders: {status} {str(data)[:160]}")

    cleared = step("safety check", "POST", "/api/smartrx/clearance", {"patient_id": pid, "items": [{"medicine": medicine, "frequency": "1-0-1", "duration": "3 days"}]})
    if not cleared.get("token"):
        made["failed"].append(f"safety check: not cleared {str(cleared)[:160]}")
    rx = step("prescription", "POST", "/api/pharmacy/prescriptions",
              {"patient_id": pid, "appointment_id": aid, "clearance_token": cleared.get("token"), "medicines_json": [{"name": medicine, "quantity": 2, "unit_price": 5}]})
    rx_id = rx.get("prescription_id") or rx.get("id")

    invoice = step("invoice", "POST", "/api/billing/invoices",
                   {"invoice_no": f"INV-LOAD-{tag}", "module": "LAB", "patient_id": pid, "subtotal": 100, "total_amount": 100, "payment_status": "due"})
    invoice_id = invoice.get("invoice_id") or invoice.get("id")
    if invoice_id:
        made["paid_invoice_id"] = invoice_id
        for status, data in twice(session, "payment", "POST", f"/api/billing/invoices/{invoice_id}/payments",
                                  {"amount": 100, "payment_mode": "cash", "idempotency_key": f"load-{tag}"}):
            if status not in (200, 201):
                made["failed"].append(f"payment: {status} {str(data)[:160]}")
    if rx_id:
        # dispensing an unpaid visit prescription is refused; pay its bill first, as reception would
        early, _ = call(session, "dispense before payment", "POST", f"/api/pharmacy/prescriptions/{rx_id}/fulfill", {"uhid": pid})
        made["unpaid_dispense_code"] = early
        # one bill per visit: both investigations and the medicine are settled together
        bill = step("pharmacy verify", "POST", f"/api/pharmacy/prescriptions/{rx_id}/verify", {})
        if bill.get("invoice_id"):
            for status, data in twice(session, "pharmacy payment", "POST", f"/api/billing/invoices/{bill['invoice_id']}/payments",
                                      {"amount": 910, "payment_mode": "cash", "idempotency_key": f"load-rx-{tag}"}):
                if status not in (200, 201):
                    made["failed"].append(f"pharmacy payment: {status} {str(data)[:160]}")
        sent = twice(session, "dispense", "POST", f"/api/pharmacy/prescriptions/{rx_id}/fulfill", {"uhid": pid})
        made["dispense_codes"] = sorted(code for code, _ in sent)
        if made["dispense_codes"].count(200) != 1:
            made["failed"].append(f"dispense: {made['dispense_codes']} {str([d for _, d in sent])[:200]}")
    return made


def integrity(made: list[dict]) -> dict:
    import psycopg2

    conn = psycopg2.connect(os.environ["LOAD_DATABASE_URL"])
    cur = conn.cursor()
    ids = [m["patient_id"] for m in made if m.get("patient_id")]

    def one(sql, *args):
        cur.execute(sql, args)
        return cur.fetchone()[0]

    out = {
        "patients_expected": len(ids), "distinct_patient_ids": len(set(ids)),
        "duplicate_investigations": one("SELECT COUNT(*) FROM (SELECT 1 FROM diagnostics WHERE patient_id = ANY(%s) GROUP BY patient_id, test_name HAVING COUNT(*) > 1) d", ids),
        "invoices_paid_more_than_once": one("SELECT COUNT(*) FROM (SELECT 1 FROM invoice_payments WHERE invoice_id = ANY(%s) GROUP BY invoice_id HAVING COUNT(*) > 1) p",
                                            [m["paid_invoice_id"] for m in made if m.get("paid_invoice_id")]),
        "prescriptions_dispensed_more_than_once": one("SELECT COUNT(*) FROM (SELECT 1 FROM pharmacy_sales WHERE patient_id = ANY(%s) GROUP BY patient_id HAVING COUNT(*) > 1) s", ids),
        "stock_units_taken": one("SELECT 100000 * (SELECT COUNT(*) FROM pharmacy_inventory WHERE batch_no = %s) - COALESCE(SUM(quantity), 0) FROM pharmacy_inventory WHERE batch_no = %s", "LOAD-L1", "LOAD-L1"),
        "stock_units_expected": 2 * sum(1 for m in made if 200 in (m.get("dispense_codes") or [])),
        "invoice_totals_not_matching_their_lines": one(
            """SELECT COUNT(*) FROM invoices v WHERE v.patient_id = ANY(%s) AND EXISTS (SELECT 1 FROM invoice_items i WHERE i.invoice_id = v.id)
               AND ABS(v.total_amount - (SELECT COALESCE(SUM(total), 0) FROM invoice_items i WHERE i.invoice_id = v.id)) > 0.01""", ids),
    }
    conn.close()
    return out


def summary(rows):
    ms = sorted(r[1] for r in rows)
    return {"requests": len(rows), "median_ms": round(statistics.median(ms), 1), "p95_ms": round(ms[int(0.95 * (len(ms) - 1))], 1),
            "server_errors": sum(1 for r in rows if r[2] == 0 or r[2] >= 500), "rate_limited": sum(1 for r in rows if r[2] == 429)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, nargs="+", default=[5, 10, 25])
    ap.add_argument("--journeys", type=int, default=3, help="journeys per user at each level")
    ap.add_argument("--stock", action="store_true", help="put synthetic stock in first, so dispensing can succeed")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not BASE.startswith(("http://127.0.0.1", "http://localhost")) and not os.getenv("LOAD_ALLOW_REMOTE"):
        sys.exit("refusing: LOAD_BASE_URL is not this machine (set LOAD_ALLOW_REMOTE=1 for an authorised test server)")
    if args.stock:
        import psycopg2

        conn = psycopg2.connect(os.environ["LOAD_DATABASE_URL"])
        conn.cursor().execute("INSERT INTO pharmacy_inventory (medicine_name, batch_no, quantity, unit_price, expiry_date, hospital_id) VALUES ('Paracetamol', 'LOAD-L1', 100000, 5, '2031-01-01', 1)")
        conn.commit()
        conn.close()

    session = login()
    levels, everything = [], []
    for users in args.users:
        timings.clear()
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=users) as pool:
            made = list(pool.map(lambda _: journey(session), range(users * args.journeys)))
        seconds = time.perf_counter() - started
        everything += made
        failures = [f for m in made for f in m["failed"]]
        levels.append({
            "concurrent_users": users, "journeys": len(made), "seconds": round(seconds, 1), "requests_per_second": round(len(timings) / seconds, 1),
            "journeys_without_failure": sum(1 for m in made if not m["failed"]), "failures_sample": sorted(set(failures))[:8], "failure_count": len(failures),
            "dispense_codes": sorted({str(m.get("dispense_codes")) for m in made}), "unpaid_dispense_codes": sorted({str(m.get("unpaid_dispense_code")) for m in made}),
            "all": summary(timings), "by_step": {s: summary([r for r in timings if r[0] == s]) for s in sorted({r[0] for r in timings})},
        })
        print(json.dumps({k: levels[-1][k] for k in ("concurrent_users", "requests_per_second", "journeys_without_failure", "journeys", "failure_count", "failures_sample", "dispense_codes", "unpaid_dispense_codes", "all")}), flush=True)
    result = {"levels": levels, "integrity": integrity(everything)}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result["integrity"]))


if __name__ == "__main__":
    main()
