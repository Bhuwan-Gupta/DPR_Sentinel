# Deployment guide

This guide covers Docker Compose configuration and service operations for a local DPR Sentinel installation. For first-time installation, see the [README](../README.md).

## Environment configuration

Compose reads the service credentials from a local .env file. Start from the supplied template and replace the placeholder values:

~~~powershell
Copy-Item .env.example .env
notepad .env
docker compose --env-file .env config --quiet
~~~

| Variable | Purpose |
| --- | --- |
| POSTGRES_PASSWORD | PostgreSQL database credential |
| NEO4J_PASSWORD | Neo4j service credential |
| QDRANT_API_KEY | Qdrant service credential |
| SENTINEL_BACKEND_TARGET | Optional backend build target. Defaults to docling. |

Keep .env in the installation directory. The repository ignore rules exclude local credentials and runtime data.

## Services and ports

Compose starts PostgreSQL, a one-shot migration service, the API, the extraction and analysis worker, the frontend, Neo4j, and Qdrant. The API and worker share the backend image. The worker runs on the internal extraction network.

| Service | Host port |
| --- | ---: |
| Frontend | 5173 |
| API | 8000 |
| PostgreSQL | 5433 |
| Qdrant HTTP and gRPC | 6333, 6334 |
| Neo4j HTTP and Bolt | 7474, 7687 |

Published ports bind to 127.0.0.1. The database is published on host port 5433 and listens on 5432 inside its container.

## Build profiles

The default backend target, docling, installs the local Docling processing stack and verifies its models during the image build. For the baseline extraction profile, set SENTINEL_BACKEND_TARGET to baseline in the shell environment before building:

~~~powershell
$env:SENTINEL_BACKEND_TARGET = 'baseline'
docker compose --env-file .env build
~~~

Clear the variable to return to the default target:

~~~powershell
Remove-Item Env:SENTINEL_BACKEND_TARGET -ErrorAction SilentlyContinue
~~~

The frontend Docker build runs its TypeScript check and production build.

## Start, inspect, and stop

Validate Compose configuration and start or rebuild the stack:

~~~powershell
docker compose --env-file .env config --quiet
docker compose --env-file .env up --build -d --wait
docker compose ps
~~~

Follow service logs:

~~~powershell
docker compose logs --follow api worker frontend
~~~

Stop containers while retaining database, source, graph, and search volumes:

~~~powershell
docker compose stop
~~~

Start already-created containers:

~~~powershell
docker compose start
~~~

## Upgrades

The migration service applies pending database migrations before the API and worker start. The worker can claim queued jobs when it starts. Before changing backend images or parser profiles on an existing installation, review queued work and its sealed parser versions. Complete or otherwise account for pending work before changing parser profiles.

For a planned upgrade, validate the environment and image build first, then start the updated stack:

~~~powershell
docker compose --env-file .env config --quiet
docker compose --env-file .env build
docker compose --env-file .env up -d --wait
~~~

Local volumes preserve PostgreSQL records, source files, and service projections across container recreation. Back up important local data using the operator's established backup procedure before upgrading.
