# DPR Sentinel

**A local evidence review workbench for highway Detailed Project Reports.**

DPR Sentinel helps project teams inspect submitted reports and drawings, follow source citations, compare supported engineering records, and record officer decisions. Documents stay in the local installation. Review status and source provenance remain visible as users work through findings.

## Features

- **Evidence-linked PDF review.** Upload PDFs into project revisions, optionally select physical pages, and open cited pages with highlighted source regions.
- **Project roles.** Owners manage project access. Analysts submit revisions and run checks. Reviewers adjudicate findings. Regulatory Curators manage project rules.
- **Officer review queue.** Reviewers can confirm, amend, or dismiss pending findings with a reason. Decision history records the reviewer and timestamp.
- **Engineering workspaces.** Inspect observations and impact, a source-linked knowledge graph, chainage markers, and revision differences.
- **Local regulatory and commercial checks.** Curators manage approved rule sources. Supported checks report evidence and coverage, while ambiguous or unreadable material remains reviewable.
- **Local-first processing.** The worker uses the configured local PDF and OCR processing stack. Original files and generated records remain in local storage.

## Screenshots

No screenshots are included in this release.

## Architecture

Docker Compose runs a React and TypeScript web app, a FastAPI service, a PostgreSQL database, a background worker, Neo4j, and Qdrant. PostgreSQL stores project, revision, evidence, and review records. Uploaded originals live in a dedicated Docker volume. Neo4j and Qdrant provide local graph and search projections.

The API and worker share the backend image and database schema. The worker runs on an internal Compose network. The browser accesses the frontend through Caddy, which serves the built application and proxies API requests.

## Technology

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, PDF.js, and Cytoscape
- **API and worker:** Python, FastAPI, Uvicorn, and Psycopg
- **Data services:** PostgreSQL, Neo4j, and Qdrant
- **Document processing:** Docling, PyMuPDF, OpenCV, and English Tesseract OCR
- **Local deployment:** Docker Compose, Caddy, and a Windows batch/PowerShell launcher

## Prerequisites

- Windows with Docker Desktop configured for Linux containers and Docker Compose.
- Network access during the first image build to retrieve pinned container images, packages, and local processing models.
- Available loopback ports 5173, 8000, 5433, 6333, 6334, 7474, and 7687.

The default backend build downloads and verifies local Docling models. The first build can take several minutes and requires additional disk space for container images and models.

## Windows quick start

1. Download or clone this release and install Docker Desktop.
2. Double-click the start-dpr-sentinel.bat file in the project root.
3. When the workbench opens at [http://127.0.0.1:5173](http://127.0.0.1:5173), create the first local account with a new username and a passphrase of at least 12 characters.
4. Create a project or select one you can access. Project owners can invite named accounts and assign roles through **Project access**.

The launcher creates a local .env file with random secrets when one is absent. It leaves an existing .env intact, starts Docker Desktop when needed, and opens the workbench after services report ready.

## Docker Compose

From the release directory, prepare local secrets from the template and replace every example value with a unique secret:

~~~powershell
Copy-Item .env.example .env
notepad .env
docker compose --env-file .env config --quiet
docker compose --env-file .env up --build -d --wait
docker compose ps
~~~

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Compose runs database migrations before the API and worker start. When upgrading an existing installation, check pending work and parser versions first. The worker may claim queued jobs after startup.

Stop services while retaining local volumes with:

~~~powershell
docker compose stop
~~~

## Environment configuration

.env.example lists the required local service credentials:

| Variable | Used by |
| --- | --- |
| POSTGRES_PASSWORD | PostgreSQL and backend database connection |
| NEO4J_PASSWORD | Neo4j authentication |
| QDRANT_API_KEY | Qdrant service authentication |

Keep .env on the local machine. Do not commit credentials, PDFs, database exports, generated reports, or extracted project data. The default backend target is docling. Compose also supports the baseline target through SENTINEL_BACKEND_TARGET.

## Security and data handling

- Compose publishes application and data-service ports on loopback addresses.
- Browser passwords use salted scrypt hashes. Browser sessions use expiring, revocable HttpOnly cookies, with same-origin checks on cookie-authenticated mutations.
- The API enforces project membership and role permissions. Review decisions and membership changes have audit history.
- The worker runs on an internal network, and uploaded source files use a dedicated persistent volume.
- Treat PDFs, extracted evidence, reports, .env, and database backups as sensitive local data. Use synthetic fixtures for shared development.
- This setup is intended for local use. Do not expose Compose services directly to the public internet.

## Project documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API contract](docs/API_CONTRACT.md)
- [Data schema](docs/DATA_SCHEMA.md)
