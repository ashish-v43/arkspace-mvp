from __future__ import annotations

import logging
from typing import Any, Generator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.database import SessionLocal
from app.services.report_service import build_report_data, generate_executive_summary, render_report_pdf

router = APIRouter(prefix="/api/reports", tags=["reports"])
logger = logging.getLogger(__name__)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ReportPdfRequest(BaseModel):
    report_data: dict[str, Any]
    executive_summary: str | None = Field(default=None, max_length=10000)


@router.get("")
def get_report(db: Session = Depends(get_db)) -> dict[str, Any]:
    logger.warning("report_endpoint checkpoint=entered")
    data = build_report_data(db)
    try:
        summary = generate_executive_summary(data)
        return {**data, "executive_summary": summary, "summary_status": "ready", "summary_error": None}
    except Exception as error:
        logger.error("report_endpoint checkpoint=summary_unavailable exception_type=%s", type(error).__name__)
        return {
            **data,
            "executive_summary": None,
            "summary_status": "unavailable",
            "summary_error": "AI summary is unavailable right now. The persisted report data is still available.",
        }


@router.post("/pdf")
def export_report_pdf(request: ReportPdfRequest, db: Session = Depends(get_db)) -> Response:
    current = build_report_data(db)
    submitted = dict(request.report_data)
    submitted.pop("generated_at", None)
    persisted = dict(current)
    persisted.pop("generated_at", None)
    if submitted != persisted:
        raise HTTPException(status_code=409, detail="Report data changed. Refresh the report before exporting.")
    try:
        contents = render_report_pdf(request.report_data, request.executive_summary)
    except Exception as error:
        raise HTTPException(status_code=500, detail="The compliance report PDF could not be generated.") from error
    date_part = str(request.report_data.get("generated_at", "report"))[:10]
    return Response(
        content=contents,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="arkspace-compliance-report-{date_part}.pdf"'},
    )
