# DPR Sentinel

**Evidence-linked review for highway project reports.**

Highway project reviews bring together technical schedules, reports, drawings, regulatory requirements, and commercial records. Finding a discrepancy is only useful when an officer can trace it back to the source and record a defensible decision.

DPR Sentinel brings those materials into a local review workbench. Teams organize documents into project revisions, inspect evidence on original PDF pages, review supported comparisons, and record officer decisions with reasons and history.

## What you can do

- **Trace findings to their sources.** Upload PDFs, select physical pages when needed, and open cited page regions in the PDF viewer.
- **Work with project roles.** Owners manage access. Analysts submit revisions and request checks. Reviewers correct facts and adjudicate findings. Regulatory Curators manage project rules.
- **Review findings together.** Use the project-wide queue to open pending findings and record Confirm, Amend, or Dismiss decisions with a rationale.
- **Explore connected views.** Inspect observations and impact, a source-linked knowledge graph, chainage markers, and differences between revisions.
- **Keep uncertainty visible.** Unreadable pages and ambiguous matches remain reviewable. Evidence and review state appear in the workspaces.
- **Run locally.** Documents are uploaded to local storage and processed by the local worker.

## Review workflow

1. An owner creates a project and grants access to named users.
2. An Analyst creates a revision and uploads authorized reports, schedules, or drawings. Physical PDF pages can be selected for processing.
3. The Analyst seals the revision and requests supported checks after extraction completes.
4. A Reviewer opens a pending finding, follows its cited evidence, and records a decision with a reason.
5. A Regulatory Curator manages the project's rule sources and approvals.

## Architecture

The React and TypeScript frontend is served by Caddy and communicates with a FastAPI backend. PostgreSQL stores projects, revisions, evidence, analysis, and review history. A background worker handles document extraction and analysis. Neo4j and Qdrant provide graph and search projections. Docker Compose connects these services and stores local documents in a named volume.

## Technology

| Area | Technology |
| --- | --- |
| Web interface | React, TypeScript, Vite, Tailwind CSS |
| PDF and graph views | PDF.js, Cytoscape |
| API and worker | Python, FastAPI, Uvicorn, Psycopg |
| Relational data | PostgreSQL |
| Graph and search projections | Neo4j, Qdrant |
| Document processing | Docling, PyMuPDF, OpenCV, English Tesseract OCR |
| Local deployment | Docker Compose, Caddy |

## Screenshots

No screenshots are included in this release.

## Installation

### Windows

1. Install Docker Desktop with Docker Compose and Linux containers enabled.
2. Download or clone this repository.
3. Double-click **start-dpr-sentinel.bat** in the project folder.
4. In the browser at [http://127.0.0.1:5173](http://127.0.0.1:5173), create the first local account with a new username and a passphrase of at least 12 characters.
5. Create a project, or select a project where your account has access.

On first launch, the launcher creates local service credentials if no .env file exists, starts the Compose services, and opens the workbench. The first image build downloads the pinned local processing models and may take several minutes.

### Other Docker Compose environments

Install Docker Compose, create a local .env file from .env.example, and replace the template values with unique service credentials. Then start the stack from the repository directory:

~~~sh
docker compose --env-file .env up --build -d --wait
~~~

Open [http://127.0.0.1:5173](http://127.0.0.1:5173) and complete first-run account setup. Advanced configuration and service operations are in the [deployment guide](docs/DEPLOYMENT.md).

## Security

Browser passwords use salted scrypt hashes. Browser sessions are expiring, revocable HttpOnly cookies, and cookie-authenticated mutations require a same-origin request. The API enforces project membership and role permissions. Review decisions and membership changes have audit history.

Compose binds its published services to loopback addresses. The worker runs on an internal network. Keep service credentials, uploaded PDFs, extracted evidence, reports, and database backups in the local installation.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API contract](docs/API_CONTRACT.md)
- [Data schema](docs/DATA_SCHEMA.md)
- [Deployment guide](docs/DEPLOYMENT.md)
