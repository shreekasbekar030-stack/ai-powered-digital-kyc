-- Schema for the KYC prototype. Matches architecture section 9.

CREATE TABLE IF NOT EXISTS applications (
    id uuid PRIMARY KEY,
    reference_code text NOT NULL UNIQUE,
    access_token_hash text NOT NULL UNIQUE,
    product text NOT NULL,
    status text NOT NULL,
    consent_text_version text,
    consent_accepted_at timestamptz,
    confirmed_profile jsonb,
    ready_for_account_opening boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    CONSTRAINT applications_status_check CHECK (
        status IN (
            'draft',
            'collecting',
            'processing',
            'approved',
            'in_review',
            'recapture_required',
            'verification_unavailable',
            'declined'
        )
    )
);

CREATE TABLE IF NOT EXISTS documents (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    slot text NOT NULL,
    declared_type text NOT NULL,
    storage_key text NOT NULL,
    sha256 text NOT NULL,
    mime text NOT NULL,
    byte_size integer NOT NULL,
    quality jsonb,
    is_current boolean NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT documents_slot_check CHECK (
        slot IN ('pan', 'ovd', 'selfie', 'liveness_secondary')
    )
);

CREATE TABLE IF NOT EXISTS extractions (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    schema_version text NOT NULL,
    prompt_version text NOT NULL,
    model_name text NOT NULL,
    raw_response jsonb NOT NULL,
    parsed jsonb NOT NULL,
    valid boolean NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS verification_runs (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    status text NOT NULL,
    threshold_snapshot jsonb NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    CONSTRAINT verification_runs_status_check CHECK (
        status IN ('running', 'completed', 'interrupted', 'failed')
    )
);

CREATE TABLE IF NOT EXISTS checks (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES verification_runs (id) ON DELETE CASCADE,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    name text NOT NULL,
    outcome text NOT NULL,
    severity text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT checks_outcome_check CHECK (
        outcome IN ('pass', 'fail', 'recapture', 'skipped', 'unavailable')
    ),
    CONSTRAINT checks_severity_check CHECK (severity IN ('info', 'normal', 'high'))
);

CREATE TABLE IF NOT EXISTS decisions (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    run_id uuid REFERENCES verification_runs (id) ON DELETE CASCADE,
    actor_type text NOT NULL,
    action text NOT NULL,
    note text,
    override boolean NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT decisions_actor_check CHECK (actor_type IN ('system', 'reviewer'))
);

CREATE TABLE IF NOT EXISTS audit_events (
    id uuid PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES applications (id) ON DELETE CASCADE,
    run_id uuid REFERENCES verification_runs (id) ON DELETE CASCADE,
    event_type text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS applications_status_updated_idx
    ON applications (status, updated_at);

CREATE INDEX IF NOT EXISTS documents_application_slot_current_idx
    ON documents (application_id, slot, is_current);

CREATE UNIQUE INDEX IF NOT EXISTS documents_one_current_per_slot
    ON documents (application_id, slot)
    WHERE is_current;

CREATE INDEX IF NOT EXISTS checks_run_idx
    ON checks (run_id);

CREATE INDEX IF NOT EXISTS audit_events_application_created_idx
    ON audit_events (application_id, created_at);

CREATE INDEX IF NOT EXISTS decisions_application_created_idx
    ON decisions (application_id, created_at);
