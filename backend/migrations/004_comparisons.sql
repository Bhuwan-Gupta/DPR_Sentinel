CREATE TABLE comparison_approval (
    project_id uuid REFERENCES project(id),
    rule_pack_version text NOT NULL,
    reviewer_id uuid NOT NULL REFERENCES account(id),
    reason text NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, rule_pack_version)
);

CREATE TABLE analysis_run (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL,
    revision_id uuid NOT NULL,
    request_key text NOT NULL,
    rule_pack_version text NOT NULL,
    corpus_version text NOT NULL,
    manifest_sha256 text NOT NULL,
    parser_version text NOT NULL,
    coverage jsonb NOT NULL,
    counts jsonb NOT NULL DEFAULT '{}',
    errors jsonb NOT NULL DEFAULT '[]',
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','completed','failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    UNIQUE (revision_id, request_key),
    UNIQUE (revision_id, id),
    FOREIGN KEY (project_id, revision_id) REFERENCES revision(project_id, id),
    FOREIGN KEY (project_id, rule_pack_version) REFERENCES comparison_approval
);

CREATE TABLE run_fact (
    revision_id uuid NOT NULL,
    run_id uuid NOT NULL,
    fact_id uuid NOT NULL,
    version integer NOT NULL,
    PRIMARY KEY (run_id, fact_id),
    FOREIGN KEY (revision_id, run_id) REFERENCES analysis_run(revision_id,id),
    FOREIGN KEY (revision_id,fact_id,version) REFERENCES fact_version(revision_id,fact_id,version)
);

CREATE TABLE observation (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL,
    run_id uuid NOT NULL,
    issue_key text NOT NULL,
    finding jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','amended','dismissed','agreed')),
    current_version integer NOT NULL DEFAULT 1,
    UNIQUE (run_id,issue_key),
    UNIQUE (revision_id,id),
    FOREIGN KEY (revision_id,run_id) REFERENCES analysis_run(revision_id,id)
);
CREATE TABLE observation_evidence (
    revision_id uuid NOT NULL,
    observation_id uuid NOT NULL,
    evidence_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('observed','comparator')),
    PRIMARY KEY (observation_id,evidence_id,role),
    FOREIGN KEY (revision_id,observation_id) REFERENCES observation(revision_id,id),
    FOREIGN KEY (revision_id,evidence_id) REFERENCES evidence_anchor(revision_id,id)
);
CREATE TABLE review_event (
    id uuid PRIMARY KEY,
    observation_id uuid NOT NULL REFERENCES observation(id),
    reviewer_id uuid NOT NULL REFERENCES account(id),
    prior_version integer NOT NULL,
    new_version integer NOT NULL CHECK (new_version = prior_version + 1),
    decision text NOT NULL CHECK (decision IN ('confirm','amend','dismiss')),
    amendments jsonb,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (observation_id,new_version)
);
CREATE TABLE report_export (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES analysis_run(id),
    scope text NOT NULL CHECK (scope IN ('draft','reviewed')),
    snapshot jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','completed','failed')),
    content bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'completed') = (content IS NOT NULL))
);
ALTER TABLE job DROP CONSTRAINT job_check;
ALTER TABLE job ADD COLUMN run_id uuid UNIQUE REFERENCES analysis_run(id);
ALTER TABLE job ADD COLUMN export_id uuid UNIQUE REFERENCES report_export(id);
ALTER TABLE job ADD CHECK (
    (kind = 'probe' AND num_nonnulls(document_id,run_id,export_id) = 0) OR
    (num_nonnulls(document_id,run_id,export_id) = 1 AND (
        (kind = 'extract_document' AND document_id IS NOT NULL) OR
        (kind = 'compare' AND run_id IS NOT NULL) OR
        (kind = 'export' AND export_id IS NOT NULL)
    ))
);
