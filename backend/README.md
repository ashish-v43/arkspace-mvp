# ArkSpace backend

Minimal FastAPI backend for the Phase 1 document-ingestion milestone. It accepts text-based PDFs, stores the original PDF locally, and saves document metadata in SQLite.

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

## Endpoints

- `GET /api/health`
- `POST /api/documents/upload` (`multipart/form-data`, field name `file`)
- `GET /api/documents`

Example upload:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/documents/upload -F "file=@C:\path\to\document.pdf"
```

The default maximum PDF size is 10 MB. PDFs that are invalid, encrypted, empty, or contain no extractable text receive a clear client error. Scanned image-only PDFs are not OCRed in this milestone.
