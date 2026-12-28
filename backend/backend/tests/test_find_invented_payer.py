"""The reconciliation report finds the invented numbers, leaves a genuine insurer alone and changes nothing."""
import json
import os
import uuid

import pytest

from scripts.find_invented_payer import scan_database, scan_sync_store
from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)


@pytest.fixture
def patients(owner_cursor):
    tag = uuid.uuid4().hex[:8]
    for pid, policy in ((f"INVENT-{tag}", "SH-POL-2026"), (f"REAL-{tag}", "SH-77812")):
        owner_cursor.execute("INSERT INTO invoices (invoice_no, patient_id, module, total_amount, hospital_id, created_by) VALUES (%s, %s, 'IP', 0, 1, %s)",
                             (f"INV-{pid}", pid, policy))
    yield tag
    owner_cursor.execute("DELETE FROM invoices WHERE patient_id IN (%s, %s)", (f"INVENT-{tag}", f"REAL-{tag}"))


def test_only_the_invented_numbers_are_reported(patients):
    url = os.getenv("DATABASE_ADMIN_URL") or os.environ["DATABASE_URL"]
    found = [h for h in scan_database(url) if str(h["patient_id"]).endswith(patients)]
    assert [(h["where"], h["patient_id"]) for h in found] == [("public.invoices.created_by", f"INVENT-{patients}")]


def test_the_browser_store_is_read_too(tmp_path):
    store = tmp_path / "sync-kv.json"
    store.write_text(json.dumps({"ledger": json.dumps([{"id": "L1", "mrn": "M1", "policyNo": "SH-9921045"}, {"id": "L2", "policyNo": "SH-77812"}])}), encoding="utf-8")
    before = store.read_bytes()
    assert scan_sync_store(str(store)) == [{"where": "sync-store:ledger", "id": "L1", "patient_id": "M1", "hospital_id": None}]
    assert store.read_bytes() == before
