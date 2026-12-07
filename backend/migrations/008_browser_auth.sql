CREATE TABLE account_password (
    account_id uuid PRIMARY KEY REFERENCES account(id),
    salt bytea NOT NULL CHECK (octet_length(salt) = 16),
    password_hash bytea NOT NULL CHECK (octet_length(password_hash) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE browser_session (
    digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
    account_id uuid NOT NULL REFERENCES account(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX browser_session_account_expiry ON browser_session(account_id, expires_at)
    WHERE revoked_at IS NULL;

CREATE TABLE auth_login_attempt (
    identity_digest bytea PRIMARY KEY CHECK (octet_length(identity_digest) = 32),
    failed_attempts integer NOT NULL CHECK (failed_attempts >= 0),
    window_started_at timestamptz NOT NULL,
    locked_until timestamptz
);

CREATE TABLE project_membership_event (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES project(id),
    actor_id uuid NOT NULL REFERENCES account(id),
    target_account_id uuid NOT NULL REFERENCES account(id),
    action text NOT NULL CHECK (action IN ('grant', 'revoke')),
    role text NOT NULL CHECK (role IN ('owner', 'analyst', 'reviewer', 'regulatory_curator')),
    reason text NOT NULL CHECK (length(trim(reason)) > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX project_membership_event_project_time ON project_membership_event(project_id, created_at DESC);

CREATE FUNCTION reject_review_event_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'review_event is append-only';
END;
$$;
CREATE TRIGGER review_event_append_only
    BEFORE UPDATE OR DELETE ON review_event
    FOR EACH ROW EXECUTE FUNCTION reject_review_event_mutation();

CREATE FUNCTION reject_membership_event_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'project_membership_event is append-only';
END;
$$;
CREATE TRIGGER project_membership_event_append_only
    BEFORE UPDATE OR DELETE ON project_membership_event
    FOR EACH ROW EXECUTE FUNCTION reject_membership_event_mutation();
