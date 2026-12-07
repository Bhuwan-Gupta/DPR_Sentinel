# Data schema

Migration 007 adds nullable `revision_document.source_pages`. For a selected-page submission it stores sorted one-based physical page numbers, also included in the sealed manifest. A null value retains the previous full-document manifest encoding. Existing manifests, parser pins and evidence IDs retain their original values.

Migration 008 is additive: it adds salted password credentials, hashed revocable browser sessions, a persistent login-throttle table, project membership audit events, and a database trigger enforcing append-only `review_event` rows. Existing account/token/project/evidence/revision/run records remain unchanged.

M1 migration defines account, access_token, project, project_member, job and schema_migration. Membership uses a project/account/role key. Token digests are unique with expiration and revocation. Jobs have queued, running, succeeded and failed states. The attempt count is durable, and the next eligible time doubles as the deadline for reclaiming an abandoned running job.

| Migration 008 group | Keys and integrity |
| --- | --- |
| account_password, browser_session, auth_login_attempt | Password hashes use a per-account salt. Browser session digests expire or revoke server-side; failed-login counters and lock expiry are persistent. Raw passwords and session tokens are not stored. |
| project_membership_event | Append-only owner grant/revoke history stores project, actor, target, role, timestamp and nonblank reason. |

| Implemented M2 group | Keys and integrity |
| --- | --- |
| revision, source_file, revision_document | Composite parent foreign key enforces project lineage. Draft submissions use one document per revision, role and file SHA-256. Sealing pins the hash of the ordered role, hash and filename records along with the parser version. |
| page, evidence_anchor | Page key is document ID and zero-based index. Evidence belongs to the same revision as its document and references an existing page. A region is `[left,top,right,bottom]`, normalized to the displayed crop after rotation. Page-only anchors have a null region. Migration 006 adds nullable `drawing_category`. Categorized drawing table cells follow displayed row order. Earlier anchors retain their original geometry and parsing convention. |
| extraction_fact, fact_version, fact_evidence | Fact identity is stable within its revision. The current pointer references a version with a decimal value and explicit unit. Composite foreign keys constrain every citation to that revision. |
| correction_event | Append-only history records prior and successor version, reviewer account, timestamp, and reason. A fact row lock and expected version guard pointer updates. |
| job | One extraction job per document. The M1 probe shares the queue and bounded retry policy. |

| Implemented M3 group | Keys and integrity |
| --- | --- |
| comparison_approval, analysis_run, run_fact | Approval is keyed by project and pack version. A run references the approved project pack and sealed revision, with a unique request key within the revision. Composite foreign keys constrain pinned fact versions to that revision. |
| observation, observation_evidence | A run and stable issue key identify a result. The original finding holds the pinned values and match basis. Composite foreign keys bind each observed and comparator anchor to the observation revision. An equivalent pair has agreed status. |
| review_event | A row lock serializes expected-version checks. The decision, rationale, reviewer and optional comparator selection append at a unique successor version. Migration 008 blocks UPDATE and DELETE to preserve the review audit. |
| report_export, job | The export stores its request-time snapshot and completed PDF. Jobs reference exactly one run, export or extraction document according to kind. |

| Implemented M4 group | Keys and integrity |
| --- | --- |
| regulatory_edition, regulatory_clause | An immutable project edition references a local source digest and records authority, usage rights and inclusive effective dates. A clause belongs to that edition and stores the PDF-verified text, printed page and displayed region. |
| regulatory_rule, regulatory_rule_clause, regulatory_decision | A project rule code and version identify one immutable specification and a fixed set of same-project clause IDs. Expected decision versions serialize approval, rejection and retirement. Decision history retains the curator, timestamp and rationale. |
| analysis_run, run_regulatory_rule | An engineering run records its explicit applicability date, regulatory snapshot digest and final decimal impact summary. Same-project keys pin each current approved rule to its approval event at submission. Future retirement leaves that event and prior runs intact. |
| observation_requirement | Each requirement link belongs to the observation's project and revision scope. It points to an immutable clause. DPR evidence remains in observation_evidence and is constrained to the sealed revision. |

| Implemented M5 read model | Keys and integrity |
| --- | --- |
| Structure, source row, clause and observation | Structure IDs are deterministic UUIDs scoped to the revision and normalized alignment, carriageway, station bounds and explicit structure identifier. Source rows use their localized anchor ID. Clause and observation nodes use the canonical PostgreSQL IDs. The Neo4j projection stores revision-scoped IDs and evidence relationships and is reconstructable without a PostgreSQL migration. |
| Chainage | Original label and exact decimal bounds come from localized rows. Alignment and carriageway are normalized independently. An unresolved equation has null bounds. Observation markers reuse the same pinned evidence and observation IDs as the graph. |
| Revision matches | Documentary fields match on role, location, structure and parameter, or role, BOQ group and item code. Pinned findings compare by engineering identity and check, using existing commercial issue keys where applicable. Duplicate candidates retain their citations. Source-field values come from the original PDF anchors. Officer corrections remain in the fact history and in runs that pin them. |

| Planned group | Keys and integrity |
| --- | --- |
| provider_authorization | Exact source hash, classification, provider, purpose, allowed scope, approver, expiration and revocation. Restricted classifications reject any external authorization. |
| step_result | Additional stage tracking. |

Graph nodes and vector points resolve to PostgreSQL IDs and validated source scopes. Chainage intervals use alignment and carriageway keys. Earlier run results and revision snapshots preserve the evidence versions used at execution time.
