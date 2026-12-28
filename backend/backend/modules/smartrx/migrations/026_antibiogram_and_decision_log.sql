-- These two were created by the web app on first use. The production runtime role cannot create tables, and row-level security
-- can only protect tables that exist when deploy/db/02_row_level_security.sql runs.
CREATE TABLE IF NOT EXISTS smartrx.hospital_antibiogram (
    id SERIAL PRIMARY KEY,
    hospital_id INTEGER NOT NULL DEFAULT 1,
    organism TEXT NOT NULL,
    antibiotic TEXT NOT NULL,
    susceptibility_pct NUMERIC(5,2) NOT NULL,
    sample_count INTEGER DEFAULT 0,
    effective_date DATE NOT NULL DEFAULT CURRENT_DATE,
    updated_by TEXT,
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (hospital_id, organism, antibiotic)
);

CREATE TABLE IF NOT EXISTS smartrx.doctor_decision_log (
    id SERIAL PRIMARY KEY,
    hospital_id INTEGER NOT NULL DEFAULT 1,
    review_id TEXT,
    patient_id TEXT NOT NULL,
    encounter_id TEXT,
    doctor_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('accept', 'modify', 'reject')),
    justification TEXT,
    missing_data JSONB DEFAULT '[]'::jsonb,
    diagnosis TEXT,
    icd10_code TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
