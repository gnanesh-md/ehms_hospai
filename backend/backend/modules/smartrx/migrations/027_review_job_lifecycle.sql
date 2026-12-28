-- Review jobs: who has taken a queued job, what exactly it was asked about, and one open job per identical request.
-- Additive only. Sessions written before this have no hashes and are left alone.
ALTER TABLE smartrx.ai_review_session ADD COLUMN IF NOT EXISTS claimed_at timestamptz;
ALTER TABLE smartrx.ai_review_session ADD COLUMN IF NOT EXISTS prescription_sha256 varchar(64);
ALTER TABLE smartrx.ai_review_session ADD COLUMN IF NOT EXISTS clinical_context_sha256 varchar(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_review_open_job ON smartrx.ai_review_session
    (hospital_id, patient_id, COALESCE(encounter_id, ''), COALESCE(user_id, ''), prescription_sha256, clinical_context_sha256, COALESCE(rule_set_version, ''))
    WHERE ai_status = 'pending' AND status = 'current' AND patient_id <> 'unknown' AND prescription_sha256 IS NOT NULL;
