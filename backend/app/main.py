from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import BASE_DIR, CORS_ORIGINS, QDRANT_MODE, QDRANT_PATH, UPLOAD_DIR
from app.routes.assistant import router as assistant_router
from app.database.database import create_tables
from app.routes.documents import router as documents_router
from app.routes.health import router as health_router
from app.routes.compliance import router as compliance_router, seed_controls
from app.routes.findings import router as findings_router
from app.routes.reports import router as reports_router
from app.database.database import SessionLocal
from app.services.indexing_service import close_qdrant_client, get_qdrant_client


@asynccontextmanager
async def lifespan(_: FastAPI):
    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if QDRANT_MODE == "embedded":
        QDRANT_PATH.mkdir(parents=True, exist_ok=True)
    create_tables()
    with SessionLocal() as db:
        seed_controls(db)
    get_qdrant_client()
    try:
        yield
    finally:
        close_qdrant_client()


app = FastAPI(title="ArkSpace API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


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
