from __future__ import annotations

from datetime import datetime, timezone
from typing import Generator, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.database.database import SessionLocal
from app.config import AUTO_SEED_CONTROLS, READ_ONLY_MODE
from app.database.models import ComplianceControl, ControlAssessment, Document, Finding
from app.services.assistant_service import (
    AssistantConfigurationError, GroqProviderError, INSUFFICIENT_EVIDENCE_MESSAGE,
    generate_gap_analysis, retrieve_control_evidence,
)
from app.services.gap_analysis_service import build_gap_items, gap_summary

router = APIRouter(prefix="/api/compliance", tags=["compliance assessment"])
AssessmentStatus = Literal["Not Assessed", "Supported", "Partially Supported", "Gap Identified"]
FRAMEWORK = "ISO/IEC 27001"
VERSION = "2022"

# Original ArkSpace summaries for demonstration; these are not official standard wording.
CONTROLS = [
    ("A.5.1", "Policies for information security", "Organizational", "Establish and maintain information security policies that are approved, communicated, and reviewed."),
    ("A.5.2", "Information security roles and responsibilities", "Organizational", "Assign and communicate responsibilities for protecting information and overseeing security activities."),
    ("A.5.9", "Inventory of information and other associated assets", "Organizational", "Maintain an inventory of important information assets and identify who is responsible for them."),
    ("A.6.3", "Information security awareness, education and training", "People", "Provide role appropriate security awareness and training, and refresh it as needed."),
    ("A.6.6", "Confidentiality or non-disclosure agreements", "People", "Use suitable confidentiality commitments for people who can access sensitive information."),
    ("A.7.1", "Physical security perimeters", "Physical", "Define physical boundaries and entry protections for areas that contain sensitive information or assets."),
    ("A.7.4", "Physical security monitoring", "Physical", "Monitor relevant premises to help detect unauthorized physical access or security events."),
    ("A.8.2", "Privileged access rights", "Technological", "Limit elevated access to authorized people, grant it deliberately, and review it periodically."),
    ("A.8.5", "Secure authentication", "Technological", "Use authentication protections suited to the risk and sensitivity of systems and information."),
    ("A.8.15", "Logging", "Technological", "Record and protect relevant system and user activity logs to support monitoring and investigation."),
]


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def seed_controls(db: Session) -> None:
    for control_id, title, category, description in CONTROLS:
        if db.get(ComplianceControl, control_id) is None:
            db.add(ComplianceControl(id=control_id, title=title, category=category,
                                     description=description, framework=FRAMEWORK,
                                     framework_version=VERSION))
    db.commit()


class AssessmentInput(BaseModel):
    status: AssessmentStatus
    rationale: str = Field(default="", max_length=2000)
    reviewer_notes: str = Field(default="", max_length=2000)


class EvidenceInput(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)


def assessment_data(control: ComplianceControl) -> dict:
    assessment = control.assessment
    return {
        "status": assessment.status if assessment else "Not Assessed",
        "rationale": assessment.rationale if assessment else "",
        "reviewer_notes": assessment.reviewer_notes if assessment else "",
        "last_assessed_at": assessment.last_assessed_at if assessment else None,
    }


def control_data(control: ComplianceControl) -> dict:
    return {"id": control.id, "title": control.title, "category": control.category,
            "description": control.description, "framework": control.framework,
            "framework_version": control.framework_version, **assessment_data(control)}


def load_control(db: Session, control_id: str) -> ComplianceControl:
    control = db.query(ComplianceControl).options(selectinload(ComplianceControl.assessment)).filter_by(id=control_id).first()
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    return control


@router.get("/controls")
def list_controls(db: Session = Depends(get_db)) -> list[dict]:
    if AUTO_SEED_CONTROLS and not READ_ONLY_MODE:
        seed_controls(db)
    controls = db.query(ComplianceControl).options(selectinload(ComplianceControl.assessment)).all()
    controls.sort(key=lambda item: (item.id.split(".")[0], *(int(part) for part in item.id.split(".")[1:])))
    return [control_data(control) for control in controls]


@router.get("/controls/{control_id}")
def get_control(control_id: str, db: Session = Depends(get_db)) -> dict:
    control = load_control(db, control_id)
    return {**control_data(control), "evidence": [
        {"id": doc.id, "filename": doc.filename, "processing_status": doc.processing_status}
        for doc in control.evidence_documents
    ]}


@router.get("/gaps")
def list_gap_analysis(db: Session = Depends(get_db)) -> dict:
    if AUTO_SEED_CONTROLS and not READ_ONLY_MODE:
        seed_controls(db)
    controls = db.query(ComplianceControl).options(
        selectinload(ComplianceControl.assessment),
        selectinload(ComplianceControl.evidence_documents),
    ).all()
    findings = db.query(Finding).all()
    items = build_gap_items(controls, findings)
    return {"summary": gap_summary(items), "items": items}


@router.post("/gaps/{control_id}/analysis")
def analyze_control_gap(control_id: str, db: Session = Depends(get_db)) -> dict:
    control = db.query(ComplianceControl).options(
        selectinload(ComplianceControl.assessment),
        selectinload(ComplianceControl.evidence_documents),
    ).filter_by(id=control_id).first()
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    assessment = assessment_data(control)
    question = (
        f"Compliance evidence for ISO/IEC 27001:2022 control {control.id}, {control.title}. "
        f"{control.description} Assessment: {assessment['status']}. "
        f"Rationale: {assessment['rationale']}"
    )
    try:
        linked_document_ids = (document.id for document in control.evidence_documents)
        evidence = retrieve_control_evidence(db, question, linked_document_ids)
        if not evidence:
            return {
                "analysis": "Available evidence is insufficient to analyze this control. "
                            "No relevant indexed evidence was retrieved. Link and index supporting documents, "
                            "then run the analysis again.",
                "abstained": True,
                "citations": [],
            }
        analysis = generate_gap_analysis({
            "id": control.id, "title": control.title, "description": control.description,
            "status": assessment["status"], "rationale": assessment["rationale"],
        }, evidence)
    except AssistantConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GroqProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Evidence retrieval is currently unavailable. Please try again.") from error

    normalized_analysis = analysis.strip().lower()
    abstained = (
        analysis.strip() == INSUFFICIENT_EVIDENCE_MESSAGE
        or normalized_analysis.startswith("available evidence is insufficient to analyze this control")
    )
    citations = [] if abstained else [
        {"document_id": item.document_id, "filename": item.filename,
         "page": item.page_number, "chunk_id": item.chunk_id}
        for item in evidence
    ]
    return {"analysis": analysis, "abstained": abstained, "citations": citations}


@router.put("/controls/{control_id}/assessment")
def save_assessment(control_id: str, request: AssessmentInput, db: Session = Depends(get_db)) -> dict:
    control = load_control(db, control_id)
    assessment = control.assessment
    if assessment is None:
        assessment = ControlAssessment(control_id=control.id)
        db.add(assessment)
    assessment.status = request.status
    assessment.rationale = request.rationale.strip()
    assessment.reviewer_notes = request.reviewer_notes.strip()
    assessment.last_assessed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(control)
    return control_data(load_control(db, control_id))


@router.get("/controls/{control_id}/evidence")
def list_evidence(control_id: str, db: Session = Depends(get_db)) -> list[dict]:
    control = load_control(db, control_id)
    return [{"id": doc.id, "filename": doc.filename, "processing_status": doc.processing_status}
            for doc in control.evidence_documents]


@router.post("/controls/{control_id}/evidence", status_code=status.HTTP_201_CREATED)
def add_evidence(control_id: str, request: EvidenceInput, db: Session = Depends(get_db)) -> list[dict]:
    control = db.query(ComplianceControl).options(selectinload(ComplianceControl.evidence_documents)).filter_by(id=control_id).first()
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    document = db.get(Document, request.document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if all(existing.id != document.id for existing in control.evidence_documents):
        control.evidence_documents.append(document)
        db.commit()
    return [{"id": doc.id, "filename": doc.filename, "processing_status": doc.processing_status}
            for doc in control.evidence_documents]


@router.delete("/controls/{control_id}/evidence/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_evidence(control_id: str, document_id: str, db: Session = Depends(get_db)) -> None:
    control = db.query(ComplianceControl).options(selectinload(ComplianceControl.evidence_documents)).filter_by(id=control_id).first()
    if control is None:
        raise HTTPException(status_code=404, detail="Control not found.")
    document = next((item for item in control.evidence_documents if item.id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Evidence link not found.")
    control.evidence_documents.remove(document)
    db.commit()


@router.get("/summary")
def assessment_summary(db: Session = Depends(get_db)) -> dict[str, int]:
    if AUTO_SEED_CONTROLS and not READ_ONLY_MODE:
        seed_controls(db)
    counts = {row[0]: row[1] for row in db.query(ControlAssessment.status, func.count(ControlAssessment.control_id)).group_by(ControlAssessment.status).all()}
    total = db.query(func.count(ComplianceControl.id)).scalar() or 0
    return {"total": total, "not_assessed": total - sum(
                counts.get(value, 0) for value in ("Supported", "Partially Supported", "Gap Identified")),
            "supported": counts.get("Supported", 0),
            "partially_supported": counts.get("Partially Supported", 0),
            "gaps_identified": counts.get("Gap Identified", 0)}
