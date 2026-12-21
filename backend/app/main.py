from __future__ import annotations

from contextlib import asynccontextmanager

import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import (
    AUTO_INIT_DATABASE,
    AUTO_SEED_CONTROLS,
    BASE_DIR,
    CORS_ORIGINS,
    DATABASE_URL,
    QDRANT_MODE,
    QDRANT_PATH,
    READ_ONLY_MODE,
    STORAGE_MODE,
    UPLOAD_DIR,
    VECTOR_STORE,
    validate_runtime_configuration,
)
from app.routes.assistant import router as assistant_router
from app.database.database import create_tables, engine as database_engine
from app.routes.documents import router as documents_router
from app.routes.health import router as health_router
from app.routes.compliance import router as compliance_router, seed_controls
from app.routes.findings import router as findings_router
from app.routes.reports import router as reports_router
from app.database.database import SessionLocal
from app.services.indexing_service import close_qdrant_client
from app.services.vector_store import get_vector_store


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_runtime_configuration()
    if DATABASE_URL.startswith("sqlite") or (VECTOR_STORE == "qdrant" and QDRANT_MODE == "embedded"):
        (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    if STORAGE_MODE == "local":
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if VECTOR_STORE == "qdrant" and QDRANT_MODE == "embedded":
        QDRANT_PATH.mkdir(parents=True, exist_ok=True)
    if AUTO_INIT_DATABASE:
        create_tables()
    if AUTO_SEED_CONTROLS and not READ_ONLY_MODE:
        with SessionLocal() as db:
            seed_controls(db)
    try:
        get_vector_store().initialize()
        yield
    finally:
        if VECTOR_STORE == "qdrant":
            close_qdrant_client()
        database_engine.dispose()


app = FastAPI(title="ArkSpace API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


def is_blocked_read_only_request(method: str, path: str) -> bool:
    """Block persistent write endpoints while keeping query/report operations usable."""
    if method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        return False
    normalized_path = path.rstrip("/") or "/"
    if normalized_path in {"/api/assistant/ask", "/api/reports/pdf"}:
        return False
    if re.fullmatch(r"/api/compliance/gaps/[^/]+/analysis", normalized_path):
        return False
    return True


@app.middleware("http")
async def enforce_read_only_mode(request: Request, call_next):
    if READ_ONLY_MODE and is_blocked_read_only_request(request.method, request.url.path):
        return JSONResponse(status_code=403, content={"detail": "This ArkSpace workspace is read-only."})
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for error in exc.errors():
        location = error.get("loc", ())
        error_type = str(error.get("type") or "value_error")
        message = str(error.get("msg") or "Invalid value.")
        if error_type == "value_error":
            message = next((
                safe for safe in ("This field cannot be blank.", "Progress note cannot be blank.")
                if message.endswith(safe)
            ), "Invalid value.")
        errors.append({
            "loc": [part if isinstance(part, (str, int)) else str(part) for part in location],
            "msg": message,
            "type": error_type,
        })
    return JSONResponse(status_code=422, content={"detail": "Invalid request data.", "errors": errors})


@app.exception_handler(Exception)
async def unexpected_error_handler(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred."})


app.include_router(health_router)
app.include_router(documents_router)
app.include_router(assistant_router)
app.include_router(compliance_router)
app.include_router(findings_router)
app.include_router(reports_router)
