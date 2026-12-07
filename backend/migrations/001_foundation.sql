CREATE TABLE account (
    id uuid PRIMARY KEY,
    username text NOT NULL UNIQUE
);

CREATE TABLE access_token (
    digest bytea PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES account(id),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);

CREATE TABLE project (
    id uuid PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE project_member (
    project_id uuid NOT NULL REFERENCES project(id),
    account_id uuid NOT NULL REFERENCES account(id),
    role text NOT NULL CHECK (role IN ('owner', 'analyst', 'reviewer', 'regulatory_curator')),
    PRIMARY KEY (project_id, account_id, role)
);

CREATE TABLE job (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind = 'probe'),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'succeeded', 'failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    available_at timestamptz NOT NULL DEFAULT now()
);
