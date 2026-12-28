"""Who may reach a stored AI review and its job: nobody signed out, nobody without patient access, nobody from another hospital."""
import pytest

from tests.test_cancel_review import pending  # noqa: F401  (fixture)
from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)


@pytest.fixture
def signed_in(monkeypatch):
    from app import app
    from core.auth import SESSION_COOKIE_NAME
    from shared import session_auth

    def user(name, hospital, modules):
        return {"id": 90 + hospital, "username": name, "hospital_id": hospital, "role": "staff", "role_key": "ROLE_DOCTOR", "access_role": "clinician",
                "user_type": "normal", "module_access": modules, "status": "active"}

    clinical = ["dashboard", "patients.clinical_records"]
    users = {"asker": user("asker", 1, clinical), "other-hospital": user("asker", 2, clinical), "no-patients": user("asker", 1, [])}
    monkeypatch.setattr(session_auth, "get_session_user", lambda token: users.get(token))
    monkeypatch.setitem(app.config, "TESTING", True)

    def as_user(name=None):
        c = app.test_client()
        if name:
            c.set_cookie(SESSION_COOKIE_NAME, name)
        return c

    return as_user


def every_route(c, sid):
    base = f"/api/smartrx/case-review/{sid}"
    return [c.get(base), c.get(f"/api/smartrx/case-review/job/{sid}"), c.post(f"{base}/cancel"), c.post(f"{base}/decision", json={"decision": "acknowledged"})]


@pytest.mark.parametrize("who,expected", [(None, 401), ("no-patients", 403), ("other-hospital", 404)])
def test_a_stored_review_is_out_of_reach(signed_in, pending, owner_cursor, who, expected):
    sid, status = pending
    assert [r.status_code for r in every_route(signed_in(who), sid)] == [expected] * 4
    assert status() == "pending"
    owner_cursor.execute("SELECT COUNT(*) FROM smartrx.ai_review_decision WHERE session_id::text = %s", (sid,))
    assert owner_cursor.fetchone()[0] == 0


def test_the_asker_can_reach_it(signed_in, pending):
    sid, _ = pending
    assert signed_in("asker").get(f"/api/smartrx/case-review/{sid}").get_json()["job_state"] == "QUEUED"
