"""A pending AI review can be cancelled by the person who asked for it, and what arrives afterwards is thrown away."""
import uuid

import pytest

from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)


@pytest.fixture
def client(monkeypatch):
    from app import app
    from core.auth import SESSION_COOKIE_NAME
    from shared import session_auth

    users = {name: {"id": i, "username": name, "hospital_id": 1, "role": "staff", "role_key": "ROLE_DOCTOR", "access_role": "clinician",
                    "user_type": "normal", "module_access": ["dashboard", "patients.clinical_records"], "status": "active"}
             for i, name in enumerate(("asker", "colleague"), start=1)}
    monkeypatch.setattr(session_auth, "get_session_user", lambda token: users.get(token))

    monkeypatch.setitem(app.config, "TESTING", True)      # CSRF is covered by the security tests

    def as_user(name):
        c = app.test_client()
        c.set_cookie(SESSION_COOKIE_NAME, name)
        return c

    return as_user


@pytest.fixture
def pending(owner_cursor):
    sid = str(uuid.uuid4())
    owner_cursor.execute(
        """INSERT INTO smartrx.ai_review_session (id, hospital_id, user_id, patient_id, status, context_sha256, ai_status, snapshot, report)
           VALUES (%s, 1, 'asker', 'CANCEL-1', 'current', 'x', 'pending', '{}', '{}')""", (sid,))

    def status():
        owner_cursor.execute("SELECT ai_status FROM smartrx.ai_review_session WHERE id::text = %s", (sid,))
        return owner_cursor.fetchone()[0]

    yield sid, status
    owner_cursor.execute("DELETE FROM smartrx.ai_review_session WHERE id::text = %s", (sid,))


def test_only_the_person_who_asked_can_cancel(client, pending):
    sid, status = pending
    assert client("colleague").post(f"/api/smartrx/case-review/{sid}/cancel", json={}).status_code == 404
    assert status() == "pending"
    assert client("asker").post(f"/api/smartrx/case-review/{sid}/cancel", json={}).get_json() == {"cancelled": True}
    assert status() == "cancelled"
    assert client("asker").post(f"/api/smartrx/case-review/{sid}/cancel", json={}).get_json() == {"cancelled": False}


def test_a_cancelled_review_is_not_run(client, pending, monkeypatch):
    from app import app
    from modules.smartrx import case_review_pipeline, tasks
    from utils.database import tenant_scope

    sid, status = pending
    client("asker").post(f"/api/smartrx/case-review/{sid}/cancel", json={})
    monkeypatch.setattr(case_review_pipeline, "run_review", lambda *a, **k: pytest.fail("the model was asked about a cancelled review"))
    with app.app_context(), tenant_scope(1):
        assert tasks.finish_review(sid, {}, 1) == "cancelled"
    assert status() == "cancelled"
