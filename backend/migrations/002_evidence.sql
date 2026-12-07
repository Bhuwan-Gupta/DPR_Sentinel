CREATE TABLE revision (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES project(id),
    parent_revision_id uuid,
    label text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    sealed_at timestamptz,
    manifest_sha256 text,
    parser_version text,
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, parent_revision_id) REFERENCES revision(project_id, id),
    CHECK ((sealed_at IS NULL) = (manifest_sha256 IS NULL)),
    CHECK ((sealed_at IS NULL) = (parser_version IS NULL))
);

CREATE TABLE source_file (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    byte_size bigint NOT NULL CHECK (byte_size > 0)
);

CREATE TABLE revision_document (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL REFERENCES revision(id),
    source_sha256 text NOT NULL REFERENCES source_file(sha256),
    filename text NOT NULL,
    role text NOT NULL,
    UNIQUE (revision_id, role, source_sha256),
    UNIQUE (revision_id, id)
);

CREATE TABLE page (
    document_id uuid NOT NULL REFERENCES revision_document(id),
    page_index integer NOT NULL CHECK (page_index >= 0),
    printed_label text NOT NULL,
    rotation integer NOT NULL CHECK (rotation IN (0, 90, 180, 270)),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'extracted', 'needs_review', 'failed')),
    issue text,
    PRIMARY KEY (document_id, page_index)
);

CREATE TABLE evidence_anchor (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL,
    document_id uuid NOT NULL,
    page_index integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('page', 'passage', 'table_cell', 'drawing_callout', 'section')),
    method text NOT NULL CHECK (method IN ('inventory', 'pdf_text', 'pdf_table', 'ocr', 'docling')),
    raw_text text,
    region double precision[],
    UNIQUE (revision_id, id),
    FOREIGN KEY (revision_id, document_id) REFERENCES revision_document(revision_id, id),
    FOREIGN KEY (document_id, page_index) REFERENCES page(document_id, page_index),
    CHECK ((kind = 'page') = (region IS NULL)),
    CHECK (region IS NULL OR (
        array_length(region, 1) = 4 AND
        0 <= region[1] AND region[1] < region[3] AND region[3] <= 1 AND
        0 <= region[2] AND region[2] < region[4] AND region[4] <= 1
    ))
);
CREATE INDEX evidence_anchor_page_idx ON evidence_anchor (document_id, page_index, id);

CREATE TABLE extraction_fact (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL REFERENCES revision(id),
    current_version integer NOT NULL CHECK (current_version > 0),
    UNIQUE (revision_id, id)
);

CREATE TABLE fact_version (
    revision_id uuid NOT NULL,
    fact_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    raw_value text NOT NULL,
    normalized_value numeric NOT NULL,
    unit text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (fact_id, version),
    UNIQUE (revision_id, fact_id, version),
    FOREIGN KEY (revision_id, fact_id) REFERENCES extraction_fact(revision_id, id)
);

ALTER TABLE extraction_fact ADD FOREIGN KEY (id, current_version)
    REFERENCES fact_version(fact_id, version) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE fact_evidence (
    revision_id uuid NOT NULL,
    fact_id uuid NOT NULL,
    version integer NOT NULL,
    evidence_id uuid NOT NULL,
    PRIMARY KEY (fact_id, version, evidence_id),
    FOREIGN KEY (revision_id, fact_id, version) REFERENCES fact_version(revision_id, fact_id, version),
    FOREIGN KEY (revision_id, evidence_id) REFERENCES evidence_anchor(revision_id, id)
);
CREATE INDEX fact_evidence_anchor_idx ON fact_evidence(evidence_id);

CREATE TABLE correction_event (
    id uuid PRIMARY KEY,
    fact_id uuid NOT NULL,
    prior_version integer NOT NULL,
    new_version integer NOT NULL CHECK (new_version = prior_version + 1),
    reviewer_id uuid NOT NULL REFERENCES account(id),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fact_id, new_version),
    FOREIGN KEY (fact_id, prior_version) REFERENCES fact_version(fact_id, version),
    FOREIGN KEY (fact_id, new_version) REFERENCES fact_version(fact_id, version)
);

ALTER TABLE job DROP CONSTRAINT job_kind_check;
ALTER TABLE job ADD COLUMN document_id uuid UNIQUE REFERENCES revision_document(id);
ALTER TABLE job ADD CHECK (
    (kind = 'probe' AND document_id IS NULL) OR
    (kind = 'extract_document' AND document_id IS NOT NULL)
);
CREATE INDEX job_queued_idx ON job (available_at, id) WHERE status = 'queued';
