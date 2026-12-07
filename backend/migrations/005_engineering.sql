CREATE TABLE regulatory_edition (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES project(id),
    authority text NOT NULL,
    edition text NOT NULL,
    effective_from date NOT NULL,
    effective_to date,
    usage_rights text NOT NULL,
    filename text NOT NULL,
    source_sha256 text NOT NULL REFERENCES source_file(sha256),
    pages integer NOT NULL CHECK (pages BETWEEN 1 AND 300),
    created_by uuid NOT NULL REFERENCES account(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (effective_to IS NULL OR effective_to >= effective_from),
    UNIQUE (project_id,id),
    UNIQUE (project_id,authority,edition)
);

CREATE TABLE regulatory_clause (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL,
    edition_id uuid NOT NULL,
    label text NOT NULL,
    applicability text NOT NULL,
    page_index integer NOT NULL CHECK (page_index >= 0),
    printed_label text NOT NULL,
    rotation integer NOT NULL,
    raw_text text NOT NULL,
    region double precision[] NOT NULL CHECK (cardinality(region) = 4),
    created_by uuid NOT NULL REFERENCES account(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id,id),
    FOREIGN KEY (project_id,edition_id) REFERENCES regulatory_edition(project_id,id)
);
CREATE INDEX regulatory_clause_edition_idx ON regulatory_clause(project_id,edition_id);
CREATE INDEX regulatory_clause_search_idx ON regulatory_clause USING gin
    (to_tsvector('simple',label || ' ' || applicability || ' ' || raw_text));

CREATE TABLE regulatory_rule (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES project(id),
    code text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    specification jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES account(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id,id),
    UNIQUE (project_id,code,version)
);

CREATE TABLE regulatory_rule_clause (
    project_id uuid NOT NULL,
    rule_id uuid NOT NULL,
    clause_id uuid NOT NULL,
    PRIMARY KEY (rule_id,clause_id),
    FOREIGN KEY (project_id,rule_id) REFERENCES regulatory_rule(project_id,id),
    FOREIGN KEY (project_id,clause_id) REFERENCES regulatory_clause(project_id,id)
);

CREATE TABLE regulatory_decision (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL,
    rule_id uuid NOT NULL,
    version integer NOT NULL,
    decision text NOT NULL,
    reason text NOT NULL,
    reviewer_id uuid NOT NULL REFERENCES account(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((version = 2 AND decision IN ('approve','reject')) OR (version = 3 AND decision = 'retire')),
    UNIQUE (rule_id,version),
    UNIQUE (project_id,rule_id,id),
    FOREIGN KEY (project_id,rule_id) REFERENCES regulatory_rule(project_id,id)
);

ALTER TABLE analysis_run ADD COLUMN engineering_date date;
ALTER TABLE analysis_run ADD COLUMN regulatory_version text;
ALTER TABLE analysis_run ADD COLUMN impact_summary jsonb;
ALTER TABLE analysis_run ADD CHECK ((engineering_date IS NULL) = (regulatory_version IS NULL));
ALTER TABLE analysis_run ADD UNIQUE (project_id,id);

CREATE TABLE run_regulatory_rule (
    project_id uuid NOT NULL,
    run_id uuid NOT NULL,
    rule_id uuid NOT NULL,
    approval_id uuid NOT NULL,
    PRIMARY KEY (run_id,rule_id),
    FOREIGN KEY (project_id,run_id) REFERENCES analysis_run(project_id,id),
    FOREIGN KEY (project_id,rule_id,approval_id) REFERENCES regulatory_decision(project_id,rule_id,id)
);

CREATE TABLE observation_requirement (
    project_id uuid NOT NULL,
    revision_id uuid NOT NULL,
    observation_id uuid NOT NULL,
    clause_id uuid NOT NULL,
    PRIMARY KEY (observation_id,clause_id),
    FOREIGN KEY (project_id,revision_id) REFERENCES revision(project_id,id),
    FOREIGN KEY (revision_id,observation_id) REFERENCES observation(revision_id,id),
    FOREIGN KEY (project_id,clause_id) REFERENCES regulatory_clause(project_id,id)
);
