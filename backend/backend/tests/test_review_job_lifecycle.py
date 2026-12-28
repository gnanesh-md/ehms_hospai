"""One AI review is one job: its states, one model call per identical request, and nothing run for a request that was overtaken.

The queue here is the Celery call, replaced by a list, so no model, broker or worker thread is involved. These are contract tests of the job
row; they say nothing about a distributed worker."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from modules.smartrx import case_review_pipeline, job_state, tasks
from tests.test_cancel_review import client  # noqa: F401  (fixture)
from tests.test_smartrx_api import owner_cursor  # noqa: F401  (fixture)

PATIENT = "JOB-LIFECYCLE-1"


def body(medicine="Paracetamol", **extra):
    return {"async": True, "patient_id": PATIENT, "diagnosis": "fever", "medicines": [{"medicine": medicine, "frequency": "1-0-1"}], **extra}


@pytest.fixture
def queued(monkeypatch, owner_cursor):
    calls = []
    monkeypatch.setattr(tasks, "use_celery", lambda: True)
    monkeypatch.setattr(tasks.run_case_review_task, "delay", lambda session_id, *_a, **_k: calls.append(session_id))
    yield calls
    owner_cursor.execute("DELETE FROM smartrx.ai_review_session WHERE patient_id = %s", (PATIENT,))


def ask(as_user, **kw):
    res = as_user("asker").post("/api/smartrx/case-review", json=body(**kw))
    assert res.status_code == 200, res.get_json()
    return res.get_json()


def state_of(as_user, sid):
    return as_user("asker").get(f"/api/smartrx/case-review/{sid}").get_json()["job_state"]


def run(sid):
    from app import app
    from utils.database import tenant_scope

    with app.app_context(), tenant_scope(1):
        return tasks.finish_review(sid, {}, 1)


def test_states_are_read_from_the_row():
    now = datetime.now(timezone.utc)
    old = now - timedelta(minutes=30)
    cases = [("pending", "current", None, now, "QUEUED"), ("pending", "current", now, now, "PROCESSING"), ("pending", "current", None, old, "EXPIRED"),
             ("expired", "current", None, old, "EXPIRED"), ("ok", "current", now, now, "COMPLETED"), ("ok", "stale", now, now, "STALE"),
             ("error", "current", now, now, "FAILED"), ("cancelled", "stale", None, now, "CANCELLED"), ("superseded", "stale", None, now, "STALE"),
             ("unreachable", "current", now, now, "UNAVAILABLE")]
    for ai_status, row_status, claimed, created, expected in cases:
        assert job_state.job_state(ai_status, row_status, claimed, created, 10) == expected, (ai_status, row_status, claimed)


def test_the_same_request_is_one_job(client, queued):
    first = ask(client)
    again = ask(client)
    assert again["session_id"] == first["session_id"] and again["duplicate"] is True
    assert queued == [first["session_id"]]
    assert state_of(client, first["session_id"]) == "QUEUED"


def test_the_same_request_sent_at_once_is_one_job(client, queued):
    got, errors = [], []

    def go():
        try:
            got.append(ask(client)["session_id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors and len(got) == 6
    assert len(set(got)) == 1 and len(queued) == 1, (got, queued)


def test_a_changed_prescription_or_context_is_a_new_job_and_the_old_one_is_not_run(client, queued, monkeypatch):
    first = ask(client)["session_id"]
    second = ask(client, medicine="Ibuprofen")["session_id"]
    third = ask(client, medicine="Ibuprofen", vitals="BP 90/60")["session_id"]
    assert len({first, second, third}) == 3 and queued == [first, second, third]
    assert state_of(client, first) == "STALE" and state_of(client, third) == "QUEUED"
    monkeypatch.setattr(case_review_pipeline, "run_review", lambda *a, **k: pytest.fail("the model was asked about an overtaken prescription"))
    assert run(first) == "superseded"
    assert state_of(client, first) == "STALE"


def test_a_job_is_taken_once(client, queued, monkeypatch):
    sid = ask(client)["session_id"]
    calls = []

    def review(*_a, **_k):
        calls.append(1)
        assert state_of(client, sid) == "PROCESSING"
        assert run(sid) == "pending"      # the same task delivered again while the first is still working
        raise RuntimeError("model gone")

    monkeypatch.setattr(case_review_pipeline, "run_review", review)
    assert run(sid) == "error"
    assert len(calls) == 1
    assert state_of(client, sid) == "FAILED"


def test_a_lost_job_expires_and_can_be_asked_again(client, queued, owner_cursor):
    first = ask(client)["session_id"]
    owner_cursor.execute("UPDATE smartrx.ai_review_session SET created_at = NOW() - interval '1 hour' WHERE id::text = %s", (first,))
    assert state_of(client, first) == "EXPIRED"
    second = ask(client)["session_id"]
    assert second != first and queued == [first, second]
