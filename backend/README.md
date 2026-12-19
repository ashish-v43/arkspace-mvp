# ArkSpace backend

FastAPI backend for ArkSpace. Local development uses SQLite and embedded Qdrant by default. The same backend can use Supabase PostgreSQL and Qdrant Cloud by setting environment variables; no cloud service is required for local development.

## Run locally (Windows PowerShell)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process Bypass` for the current terminal, then activate again. Configuration has safe defaults; `.env` is a documented template and variables can also be set in the shell.

The API is available at `http://127.0.0.1:8000`; interactive documentation is at `/docs`.

## Supabase PostgreSQL and Qdrant Cloud configuration

Set `DATABASE_URL` to the PostgreSQL connection URI supplied by Supabase. Standard `postgresql://` (or legacy `postgres://`) URIs are configured to use the installed psycopg 3 driver. Keep the URI in the backend environment only and use the SSL options provided by Supabase. Leaving `DATABASE_URL` unset retains the local SQLite database.

When the backend starts, it creates any missing current model tables and applies an idempotent additive migration for legacy `documents` columns (`content_hash`, `category`, `description`, and `last_updated_at`). Existing document metadata is preserved; missing categories and descriptions use their model defaults, and missing timestamps are copied from `uploaded_at`. This does not migrate or modify local data unless the configured `DATABASE_URL` points to that database. Review and back up the target database before pointing a deployment at it.

For Qdrant Cloud, set `QDRANT_MODE=server`, `QDRANT_URL` to the cluster URL, and `QDRANT_API_KEY` to the cluster key in the backend environment. The API key is passed only to the backend Qdrant client. Keep `QDRANT_API_KEY` unset for the local unauthenticated Docker Qdrant service. The embedding model, collection, vector dimensions, point IDs, and payload fields remain the same across modes.

## Endpoints

- `GET /api/health`
- `POST /api/documents/upload` (`multipart/form-data`, field name `file`)
- `GET /api/documents`

Example upload:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/documents/upload -F "file=@C:\path\to\document.pdf"
```

The default maximum PDF size is 10 MB. PDFs that are invalid, encrypted, empty, or contain no extractable text receive a clear client error. Scanned image-only PDFs are not OCRed in this milestone.

## Backend and Qdrant with Docker Compose

The Stage 2 setup runs the frontend, backend, and Qdrant with named Docker volumes for SQLite, uploaded PDFs, Qdrant storage, and the FastEmbed model cache. It does not mount local `backend/data`, `backend/uploads`, or embedded Qdrant files.

For AI answer generation, create the ignored local environment file and add your key:

```powershell
Copy-Item backend/.env.docker.example backend/.env.docker
notepad backend/.env.docker
```

Build and start from the repository root:

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f frontend backend qdrant
```

The frontend is available at `http://localhost:4173` and the backend API at `http://localhost:8000`; both ports are bound to localhost. Browser API requests use `http://localhost:8000`, while the frontend container waits for the backend health check before starting. Qdrant is available only inside the Compose network at `http://qdrant:6333` and has no host port mapping. Check backend health with `Invoke-RestMethod http://localhost:8000/api/health`.

To rebuild and restart only the frontend after frontend changes, run `docker compose up --build -d frontend`. Its browser API URL is set during the image build and must remain `http://localhost:8000` for local browser access.

Stop the containers while retaining their data:

```powershell
docker compose down
```

Start them again with `docker compose up -d`. Do not add `--volumes`/`-v` to `docker compose down` when you want to preserve Stage 2 data. Inspect the created volumes with `docker volume ls --filter name=arkspace_stage2_`.

The Compose volumes are `arkspace_stage2_sqlite_data`, `arkspace_stage2_uploaded_pdfs`, `arkspace_stage2_qdrant_storage`, and `arkspace_stage2_fastembed_cache`. Qdrant must pass its health check before Compose starts the backend. The first embedding request downloads the model into the persistent cache volume.

After startup, these checks confirm the API, Qdrant connection, empty-collection initialization, and upload volume access:

```powershell
Invoke-RestMethod http://localhost:8000/api/health
docker compose exec backend python -c "from pathlib import Path; assert Path('/app/data/arkspace.db').is_file(); p=Path('/app/uploads/.stage2-write-check'); p.write_text('ok'); p.unlink(); print('SQLite exists; uploads are writable')"
docker compose exec backend python -c "from app.config import QDRANT_COLLECTION; from app.services.indexing_service import _ensure_collection; from qdrant_client import QdrantClient; c=QdrantClient(url='http://qdrant:6333'); _ensure_collection(c, 384); print(c.collection_exists(QDRANT_COLLECTION)); c.close()"
```

For a persistence smoke check, write a marker to `/app/uploads`, restart Qdrant and the backend, then confirm the marker, SQLite file, and collection still exist. Remove only the marker created for that check afterward.
