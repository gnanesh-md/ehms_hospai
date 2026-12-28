"""The lifecycle of one AI review, read from its session row.

QUEUED -> PROCESSING -> COMPLETED | FAILED | UNAVAILABLE, and at any point before an answer is written: CANCELLED (the doctor stopped it),
EXPIRED (its worker was lost) or STALE (the prescription or the patient's context moved on). The queue is a thread in the web process unless
Celery is configured; either way the row is the job, so every web worker gives the same answer.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

QUEUED, PROCESSING, COMPLETED, FAILED = "QUEUED", "PROCESSING", "COMPLETED", "FAILED"
CANCELLED, EXPIRED, STALE, UNAVAILABLE = "CANCELLED", "EXPIRED", "STALE", "UNAVAILABLE"


def job_state(ai_status: str, row_status: str, claimed_at: datetime | None, created_at: datetime, grace_minutes: int) -> str:
    if ai_status == "cancelled":
        return CANCELLED
    if row_status == "stale" or ai_status == "superseded":
        return STALE
    if ai_status == "expired":
        return EXPIRED
    if ai_status == "pending":
        if datetime.now(timezone.utc) - created_at > timedelta(minutes=grace_minutes):
            return EXPIRED
        return PROCESSING if claimed_at else QUEUED
    if ai_status == "ok":
        return COMPLETED
    return FAILED if ai_status == "error" else UNAVAILABLE


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def binding(body: dict) -> dict[str, str]:
    """What the job is about: the prescription as written, and everything else the doctor's screen sent about the patient."""
    prescription = {k: body.get(k) for k in ("medicines", "prescription_text")}
    context = {k: v for k, v in body.items() if k not in ("medicines", "prescription_text", "evaluation", "async")}
    return {"prescription_sha256": _digest(prescription), "clinical_context_sha256": _digest(context)}
