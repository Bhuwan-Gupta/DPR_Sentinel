# DPR Sentinel

Local highway DPR review with cited PDF evidence, project roles and officer decisions.

## Start on Windows

Install Docker Desktop with Compose, then double-click start-dpr-sentinel.bat. First startup builds local processing models. Create an owner account with a new username and a passphrase of at least 12 characters. Owners grant Analyst, Reviewer and Regulatory Curator roles. Analysts submit authorized revisions, curators manage rules, and reviewers inspect findings and record decisions with reasons.

PDF uploads, credentials and generated reports stay in the local installation. Use synthetic fixtures for shared development.

See docs/ARCHITECTURE.md, docs/API_CONTRACT.md and docs/DATA_SCHEMA.md.
