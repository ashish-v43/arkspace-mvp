from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Generator, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.database.database import SessionLocal
from app.database.models import ComplianceControl, ControlAssessment, Document, Finding, FindingProgress

router = APIRouter(prefix="/api/findings", tags=["findings and remediation"])
Severity = Literal["Critical", "High", "Medium", "Low"]
FindingStatus = Literal["Open", "In Progress", "Resolved"]


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def trimmed(value: str) -> str:
    return value.strip()


class FindingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    control_id: str = Field(min_length=1, max_length=20)
    severity: Severity
    assigned_owner: str = Field(default="", max_length=200)
    due_date: date | None = None
    remediation_plan: str = Field(default="", max_length=4000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    assessment_status: str | None = None

    @field_validator("title", "description", "control_id", "assigned_owner", "remediation_plan")
    @classmethod
    def trim_fields(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value


class FindingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=4000)
    severity: Severity | None = None
    remediation_plan: str | None = Field(default=None, max_length=4000)
    assigned_owner: str | None = Field(default=None, max_length=200)
    due_date: date | None = None
    resolution_notes: str | None = Field(default=None, max_length=4000)

    @field_validator("title", "description", "remediation_plan", "assigned_owner", "resolution_notes")
    @classmethod
    def trim_optional(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class StatusInput(BaseModel):
    status: FindingStatus
    resolution_notes: str = Field(default="", max_length=4000)


class ProgressInput(BaseModel):
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def trim_note(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Progress note cannot be blank.")
        return value


class EvidenceInput(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)


def load_finding(db: Session, finding_id: str) -> Finding:
    item = db.query(Finding).options(selectinload(Finding.control), selectinload(Finding.evidence_documents), selectinload(Finding.progress_updates)).filter_by(finding_id=finding_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Finding not found.")
    return item


def data(item: Finding) -> dict:
    return {
        "finding_id": item.finding_id, "title": item.title, "description": item.description,
        "control": {"id": item.control.id, "title": item.control.title, "category": item.control.category,
                    "description": item.control.description, "framework": item.control.framework,
                    "framework_version": item.control.framework_version},
        "severity": item.severity, "status": item.status, "remediation_plan": item.remediation_plan,
        "assigned_owner": item.assigned_owner, "due_date": item.due_date.date().isoformat() if item.due_date else None,
        "created_at": item.created_at, "updated_at": item.updated_at,
        "resolution_notes": item.resolution_notes, "resolved_at": item.resolved_at,
        "evidence": [{"id": doc.id, "filename": doc.filename, "processing_status": doc.processing_status} for doc in item.evidence_documents],
        "progress": [{"id": update.id, "note": update.note, "created_at": update.created_at} for update in item.progress_updates],
    }


@router.get("")
def list_findings(severity: Severity | None = None, finding_status: FindingStatus | None = None, search: str = "", db: Session = Depends(get_db)) -> list[dict]:
    query = db.query(Finding).options(selectinload(Finding.control), selectinload(Finding.evidence_documents), selectinload(Finding.progress_updates))
    if severity:
        query = query.filter(Finding.severity == severity)
    if finding_status:
        query = query.filter(Finding.status == finding_status)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.join(ComplianceControl).filter((Finding.finding_id.ilike(term)) | (Finding.title.ilike(term)) | (Finding.assigned_owner.ilike(term)) | (ComplianceControl.title.ilike(term)) | (ComplianceControl.id.ilike(term)))
    return [data(item) for item in query.order_by(Finding.created_at.desc()).all()]


@router.get("/summary")
def summary(db: Session = Depends(get_db)) -> dict[str, int]:
    rows = db.query(Finding.status, func.count(Finding.id)).group_by(Finding.status).all()
    counts = dict(rows)
    today = date.today()
    overdue = db.query(func.count(Finding.id)).filter(Finding.status != "Resolved", Finding.due_date < datetime.combine(today, time.min)).scalar() or 0
    return {"total": sum(counts.values()), "open": counts.get("Open", 0), "in_progress": counts.get("In Progress", 0), "resolved": counts.get("Resolved", 0), "overdue": overdue}


@router.get("/{finding_id}")
def get_finding(finding_id: str, db: Session = Depends(get_db)) -> dict:
    return data(load_finding(db, finding_id))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_finding(request: FindingCreate, db: Session = Depends(get_db)) -> dict:
    control = db.get(ComplianceControl, request.control_id)
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    if request.assessment_status is not None:
        assessment = db.get(ControlAssessment, control.id)
        if assessment is None or assessment.status != request.assessment_status or assessment.status not in {"Gap Identified", "Partially Supported"}:
            raise HTTPException(status_code=409, detail="The selected control does not have the specified gap assessment.")
    docs = db.query(Document).filter(Document.id.in_(set(request.evidence_ids))).all() if request.evidence_ids else []
    if len(docs) != len(set(request.evidence_ids)):
        raise HTTPException(status_code=404, detail="One or more evidence documents were not found.")
    item = Finding(finding_id=f"ARK-FND-{uuid4().hex.upper()}", title=request.title, description=request.description,
                   control_id=control.id, severity=request.severity, remediation_plan=request.remediation_plan,
                   assigned_owner=request.assigned_owner, due_date=datetime.combine(request.due_date, time.min) if request.due_date else None,
                   evidence_documents=docs)
    db.add(item)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Finding could not be created. Please submit again.")
    return data(load_finding(db, item.finding_id))


@router.patch("/{finding_id}")
def update_finding(finding_id: str, request: FindingUpdate, db: Session = Depends(get_db)) -> dict:
    item = load_finding(db, finding_id)
    for key, value in request.model_dump(exclude_unset=True).items():
        if key == "due_date":
            item.due_date = datetime.combine(value, time.min) if value else None
        elif key != "resolution_notes" or item.status == "Resolved":
            setattr(item, key, value)
    item.updated_at = datetime.now(timezone.utc)
    db.commit()
    return data(load_finding(db, finding_id))


@router.put("/{finding_id}/status")
def set_status(finding_id: str, request: StatusInput, db: Session = Depends(get_db)) -> dict:
    item = load_finding(db, finding_id)
    if item.status == "Resolved" and request.status != "Resolved":
        raise HTTPException(status_code=409, detail="Resolved findings cannot be reopened in this demonstration.")
    if request.status == "Resolved" and not (request.resolution_notes.strip() or item.resolution_notes.strip()):
        raise HTTPException(status_code=422, detail="Resolution notes are required when resolving a finding.")
    now = datetime.now(timezone.utc)
    item.status = request.status
    item.updated_at = now
    if request.status == "Resolved":
        item.resolution_notes = request.resolution_notes.strip() or item.resolution_notes
        item.resolved_at = now
    db.commit()
    return data(load_finding(db, finding_id))


@router.post("/{finding_id}/progress", status_code=status.HTTP_201_CREATED)
def add_progress(finding_id: str, request: ProgressInput, db: Session = Depends(get_db)) -> dict:
    item = load_finding(db, finding_id)
    if item.status == "Resolved":
        raise HTTPException(status_code=409, detail="Progress cannot be added to a resolved finding.")
    item.progress_updates.append(FindingProgress(note=request.note.strip()))
    item.updated_at = datetime.now(timezone.utc)
    db.commit()
    return data(load_finding(db, finding_id))


@router.get("/{finding_id}/progress")
def list_progress(finding_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return data(load_finding(db, finding_id))["progress"]


@router.post("/{finding_id}/evidence", status_code=status.HTTP_201_CREATED)
def link_evidence(finding_id: str, request: EvidenceInput, db: Session = Depends(get_db)) -> dict:
    item = load_finding(db, finding_id)
    document = db.get(Document, request.document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if all(doc.id != document.id for doc in item.evidence_documents):
        item.evidence_documents.append(document)
        item.updated_at = datetime.now(timezone.utc)
        db.commit()
    return data(load_finding(db, finding_id))


@router.delete("/{finding_id}/evidence/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def unlink_evidence(finding_id: str, document_id: str, db: Session = Depends(get_db)) -> None:
    item = load_finding(db, finding_id)
    document = next((doc for doc in item.evidence_documents if doc.id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Evidence link not found.")
    item.evidence_documents.remove(document)
    db.commit()


@router.delete("/{finding_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_finding(finding_id: str, db: Session = Depends(get_db)) -> None:
    item = load_finding(db, finding_id)
    db.delete(item)
    db.commit()
