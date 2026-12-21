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

Set `DATABASE_URL` to the PostgreSQL connection URI supplied by Supabase. Standard `postgresql://` (or legacy `postgres://`) URIs are configured to use the installed psycopg 3 driver. Each SQLAlchemy PostgreSQL transaction sets its session timezone to UTC, including transactions using pooled connections; this uses transaction-local SQL and works with the Supabase Session Pooler. SQLite configuration and behavior are unchanged. Keep the URI in the backend environment only and use the SSL options provided by Supabase. Leaving `DATABASE_URL` unset retains the local SQLite database.

For SQLite local development, startup creates missing model tables and applies an idempotent additive migration for legacy `documents` columns. For PostgreSQL, `AUTO_INIT_DATABASE` defaults to `false`; cloud startup therefore does not run `create_all()` or the legacy document migration. Schema creation and changes must be applied through the reviewed, separate migration procedures documented below. `AUTO_SEED_CONTROLS` defaults to `true` for SQLite and `false` for PostgreSQL. `READ_ONLY_MODE` defaults to `true` for PostgreSQL and `false` for local SQLite; explicitly set it to `false` only for a trusted writable deployment. Compliance GET routes do not seed in read-only mode.

For Qdrant Cloud, set `QDRANT_MODE=server`, `QDRANT_URL` to the cluster URL, and `QDRANT_API_KEY` to the cluster key in the backend environment. The API key is passed only to the backend Qdrant client. Keep `QDRANT_API_KEY` unset for the local unauthenticated Docker Qdrant service. The embedding model, collection, vector dimensions, point IDs, and payload fields remain the same across modes.

## Vector store modes

`VECTOR_STORE=qdrant` is the default and preserves embedded local Qdrant and Qdrant server modes. For Supabase PostgreSQL, set `VECTOR_STORE=pgvector` alongside the PostgreSQL `DATABASE_URL`. The backend requires the Supabase `vector` extension and the additive `backend/migrations/001_add_document_chunks_pgvector.sql` migration to be applied before startup; application startup validates the schema but does not create or migrate it. The migration enables RLS without adding policies for `anon` or `authenticated`. The backend database role must own the chunk table without `FORCE ROW LEVEL SECURITY`, or have `BYPASSRLS`, and must already have `SELECT`, `INSERT`, and `DELETE` privileges. The migration does not create roles or change grants, so verify this assumption for the configured connection role before applying it. The table stores existing chunk IDs, document IDs, page metadata, text, and 384-dimensional embeddings. Similarity uses cosine distance converted to the existing cosine similarity threshold; exact search is used for now to preserve ranking behavior on the current small corpus.

Switching to pgvector does not copy Qdrant data. Vector migration is a separate controlled operation: pause indexing/deletion, export IDs/vectors/payloads from Qdrant, insert into the pgvector table transactionally, compare IDs, per-document counts, payloads and vector values, then verify retrieval parity before switching cloud traffic. Keep the Qdrant source unchanged until cutover and rollback checks are complete.

## Phase 1 PostgreSQL schema initialization

`app.schema_init` is a one-time, guarded initializer for the eight SQLAlchemy relational tables. It imports model metadata directly and does not start FastAPI, seed controls, import records, or initialize vectors. It requires explicit expected host, URL username, and database name; checks those values against `DATABASE_URL`/the connected server; requires the current schema to be `public`; and refuses to proceed if `public` contains non-extension relations. Creation and post-create verification run in one PostgreSQL transaction. Do not run this against a database with application tables already present.

Execution order, from the backend directory:

1. Confirm the backend `DATABASE_URL` is set to the intended Supabase target, and confirm the expected host, URL username, and database name from the trusted project configuration without printing the URL.
2. Initialize and verify the relational schema:

   ```powershell
   python -m app.schema_init --expected-host <expected-host> --expected-url-user <expected-url-user> --expected-database <expected-database>
   ```

3. Apply `migrations/enable_relational_tables_rls.sql` using the same database role the backend will use. It enables RLS on the eight relational tables and adds no policies or grants.
4. Apply `migrations/001_add_document_chunks_pgvector.sql`. It is separate and must run after `public.documents` exists. It creates only the pgvector table/index and enables that table’s RLS.
5. Apply `migrations/002_widen_finding_id.sql`. It verifies that `public.findings.finding_id` is a bounded `VARCHAR`, widens it to `VARCHAR(40)` if its current limit is below 40, and leaves an already wider column unchanged. It does not change IDs or constraints and is safe to rerun.
6. Validate the table/constraint/index definitions and backend role access before importing any records. PostgreSQL startup defaults to no schema initialization and no control seeding; keep `AUTO_INIT_DATABASE=false` and `AUTO_SEED_CONTROLS=false` during import and public read-only deployment.

The backend role must own the tables without `FORCE ROW LEVEL SECURITY`, or have `BYPASSRLS`, and must already possess the privileges required by the application. The initializer and RLS scripts do not create roles or change grants. PostgreSQL transactional DDL means a failed initializer or RLS script rolls back as a unit. The initializer intentionally refuses a non-empty schema rather than attempting a repair; if it has already committed, stop and inspect the schema instead of dropping tables. No data or vector rollback is part of this phase.

## One-time relational data import

`app.migrate_sqlite_to_postgres` reads the verified SQLite backup in `mode=ro`; the default source is `C:\Users\ashva\Desktop\projects\arkspaceBackups\arkspace.db`. It checks SQLite integrity and foreign keys, expected source row counts, document metadata, matching backed-up PDFs and content hashes. It refuses any non-empty destination application table. It never reads or writes `arkspace_document_chunks` and does not upload PDFs.

Run from `backend/` after relational schema initialization, RLS setup, the pgvector table migration, and `002_widen_finding_id.sql`. The `DATABASE_URL` must already be configured for the intended PostgreSQL destination. The host, URL-decoded URL username, and database name are manual confirmations; the utility does not print the URL or password. The default is read-only preflight:

```powershell
python -m app.migrate_sqlite_to_postgres --expected-host "<pooler-host>" --expected-url-user "<decoded-database-user>" --expected-database "<database-name>"
```

Only after reviewing a successful preflight and confirming the application-generated event timestamps use UTC, explicitly execute:

```powershell
python -m app.migrate_sqlite_to_postgres --expected-host "<pooler-host>" --expected-url-user "<decoded-database-user>" --expected-database "<database-name>" --execute --confirm-event-timestamps-utc
```

The import locks the eight relational tables, rechecks that all are empty, inserts records in foreign-key order in one transaction, verifies counts, document metadata, and foreign-key integrity, then resets integer sequences. Nine event timestamp fields are explicitly converted from SQLite-naïve values to UTC-aware values: document upload/update, summary generation, control assessment, finding creation/update/resolution, and progress creation. `--confirm-event-timestamps-utc` confirms only those event fields. `findings.due_date` is handled separately as a calendar date: the migration requires a naïve midnight value, preserves its date, and encodes it as UTC midnight in the existing timezone-aware PostgreSQL column. It refuses a PostgreSQL session that is not UTC so the existing API’s `.date()` behavior cannot shift the day. A failed transaction rolls inserted rows back. Sequence `setval` may advance sequence state even if a later commit failure occurs, but it does not modify imported rows; rerun remains blocked if destination rows exist. Do not delete/reset tables to recover from a partial or completed import—stop and inspect the target securely.

## One-time PDF migration to Supabase Storage

After the relational import has completed, run the dedicated utility from `backend/` to copy the two backup PDFs from `C:\Users\ashva\Desktop\projects\arkspaceBackups\uploads` into the configured private `arkspace-documents` bucket. It reads `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_STORAGE_BUCKET` from `backend/.env.cloud`; it reads the two PostgreSQL document IDs, stored filenames, and SHA-256 hashes, validates every source PDF before any Storage operation, and then checks existing objects before uploading. Existing matching objects are accepted; an existing object with different content blocks uploads and is never overwritten. Each new upload is downloaded and hash-verified. The utility does not modify document records, delete source PDFs, or touch vector data. It requires explicit `--execute` and prints only per-file statuses and safe identifiers, never hashes or file contents.

Review the implementation and `.env.cloud` target selection, then execute:

```powershell
python -m app.migrate_pdfs_to_supabase --execute
```

The command is intentionally write-capable: it may create the two expected objects in Supabase Storage. Rerunning is safe because each existing object is downloaded and compared before any upload is attempted.

## One-time Qdrant-to-pgvector migration

`app.migrate_qdrant_to_pgvector` uses the reviewed read-only JSON export at `migration-safety/qdrant-export.json`, pinned to its reviewed SHA-256; it never connects to Qdrant. The utility validates 31 UUID points, finite 384-dimensional vectors, exact payload fields, unique IDs and document/chunk pairs, and correspondence to the two PostgreSQL document records. It checks the pgvector schema and backend permissions using the existing adapter, verifies any existing point IDs, metadata and float32 vector values, and refuses conflicts. Point inserts run together in one PostgreSQL transaction; the utility does not update or delete rows, change relational records, or touch PDF Storage.

From `backend/`, after relational records and the pgvector schema are in place, first run the read-only preflight:

```powershell
python -m app.migrate_qdrant_to_pgvector
```

Review that the export count, document match, existing destination rows, and reported retrieval parity status are expected. If the destination is empty or only partially populated, parity is deferred until the missing points are inserted. Then explicitly execute:

```powershell
python -m app.migrate_qdrant_to_pgvector --execute
```

Pause document indexing and deletion while executing so no concurrent workflow can change the destination corpus during cutover. Execution inserts only missing points after exact checks of existing rows, verifies all 31 IDs, payload fields, document foreign keys, and float32 vector values, then compares representative global and document-scoped cosine retrieval against the export using the configured similarity threshold and 12-candidate limit. Any mismatch rolls back the transaction. Existing matching rows are skipped; an existing conflicting row stops the migration without overwriting it. The source export and Qdrant collection are never changed.

## PDF storage modes

Local file storage remains the default (`STORAGE_MODE=local`) and continues to use `UPLOAD_DIR`, including the existing Docker volume setup. To use a private Supabase Storage bucket, set `STORAGE_MODE=supabase`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_STORAGE_BUCKET` in the backend environment. The secret key is used only by the backend Storage API requests. Uploads retain the current document ID and UUID-based stored filename; indexing and summaries retrieve object bytes server-side, and document deletion removes the corresponding bucket object. Switching modes does not copy existing local PDFs: existing files must be moved in a separately planned operation before switching a workspace that references them.

## Render Free cloud backend

Deploy only after the relational schema, records, PDFs, and pgvector corpus have been migrated and verified. Render Free has an ephemeral filesystem and spins down after 15 minutes without inbound traffic; the next request can take about a minute to wake the service. Do not use local SQLite, local uploads, or embedded Qdrant as cloud persistence. FastEmbed downloads its model lazily on the first assistant query; a cold instance can spend additional time downloading/loading the model, and the 512 MB Free memory allowance is a constraint to watch during a controlled deployment smoke test. No local model cache persists across a Render restart or spin-down.

Create a Render **Web Service** using the **Docker** runtime, repository root as the Docker context, `backend/Dockerfile` as the Dockerfile path, and the **Free** instance plan. The Docker command binds to `0.0.0.0` and uses Render's `PORT` (falling back to 8000 for local Docker). Uvicorn access logs are disabled so query strings, which may contain user-entered search text, are not copied to platform logs. Set the HTTP health check path to `/api/health`. Deploy the backend in a region close to Supabase. Render terminates public TLS; browser calls use the Render HTTPS URL.

Set these Render environment variables. Enter secret values only in Render's secret environment UI, never in Git or a frontend variable:

| Variable | Render value |
| --- | --- |
| `DATABASE_URL` | Supabase **Session Pooler** PostgreSQL URI using port 5432 and the supplied SSL parameters; backend config selects psycopg 3. |
| `STORAGE_MODE` | `supabase` |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SECRET_KEY` | Backend-only Supabase secret/service key for private Storage requests. PostgreSQL access is configured separately through `DATABASE_URL`. Never add this to Vercel. |
| `SUPABASE_STORAGE_BUCKET` | `arkspace-documents` |
| `VECTOR_STORE` | `pgvector` |
| `READ_ONLY_MODE` | `true` |
| `AUTO_INIT_DATABASE` | `false` |
| `AUTO_SEED_CONTROLS` | `false` |
| `GROQ_API_KEY` | Backend-only Groq API key. |
| `GROQ_MODEL` | `openai/gpt-oss-20b` (or the reviewed compatible model). |
| `CORS_ORIGINS` | Exact deployed Vercel origin, for example `https://<your-project>.vercel.app`; add a custom frontend origin explicitly if used. |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` |
| `FASTEMBED_CACHE_PATH` | `/app/cache/fastembed` (writable cache path inside the image; contents are ephemeral on Free). |
| `RETRIEVAL_SCORE_THRESHOLD` | `0.35` |

`READ_ONLY_MODE=true` is enforced by backend middleware: document upload/edit/index/summary/delete and compliance/finding/evidence mutations return 403. Query-only assistant, gap-analysis generation, and PDF report download remain available. Keep Supabase client-facing `anon`/`authenticated` policies absent; the browser must call this backend and never receive backend credentials. Cloud startup validates required mode combinations and initializes/validates the selected vector store, but it does not create relational tables or seed controls. `/api/health` is a liveness endpoint; successful startup is the readiness gate, including pgvector schema/role checks. The first Groq request may use provider quota. Since the demo endpoints are public and unauthenticated, consider an external request quota/rate limit or a paid deployment before exposing it broadly.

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
