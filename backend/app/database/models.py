from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Table, Column, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.database import Base


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    processing_status: Mapped[str] = mapped_column(String(30), nullable=False, default="uploaded")
    extracted_text_length: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="Other", server_default="Other")
    description: Mapped[str] = mapped_column(String(2000), nullable=False, default="", server_default="")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summaries: Mapped[list["DocumentSummary"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    controls: Mapped[list["ComplianceControl"]] = relationship(
        secondary="control_evidence", back_populates="evidence_documents"
    )


class DocumentSummary(Base):
    __tablename__ = "document_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    model_identifier: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ready")
    document: Mapped[Document] = relationship(back_populates="summaries")


control_evidence = Table(
    "control_evidence",
    Base.metadata,
    Column("control_id", String(20), ForeignKey("compliance_controls.id", ondelete="CASCADE"), primary_key=True),
    Column("document_id", String(36), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
)


class ComplianceControl(Base):
    __tablename__ = "compliance_controls"

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    framework: Mapped[str] = mapped_column(String(100), nullable=False)
    framework_version: Mapped[str] = mapped_column(String(20), nullable=False)
    assessment: Mapped["ControlAssessment | None"] = relationship(
        back_populates="control", cascade="all, delete-orphan", uselist=False
    )
    evidence_documents: Mapped[list[Document]] = relationship(
        secondary=control_evidence, back_populates="controls"
    )


class ControlAssessment(Base):
    __tablename__ = "control_assessments"

    control_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("compliance_controls.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Not Assessed")
    rationale: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    reviewer_notes: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    last_assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    control: Mapped[ComplianceControl] = relationship(back_populates="assessment")


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(4000), nullable=False)
    control_id: Mapped[str] = mapped_column(String(20), ForeignKey("compliance_controls.id", ondelete="RESTRICT"), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Open")
    remediation_plan: Mapped[str] = mapped_column(String(4000), nullable=False, default="")
    assigned_owner: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    resolution_notes: Mapped[str] = mapped_column(String(4000), nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    control: Mapped[ComplianceControl] = relationship()
    evidence_documents: Mapped[list[Document]] = relationship(secondary="finding_evidence")
    progress_updates: Mapped[list["FindingProgress"]] = relationship(cascade="all, delete-orphan", order_by="FindingProgress.created_at")


finding_evidence = Table(
    "finding_evidence", Base.metadata,
    Column("finding_pk", Integer, ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True),
    Column("document_id", String(36), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
)


class FindingProgress(Base):
    __tablename__ = "finding_progress"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_pk: Mapped[int] = mapped_column(Integer, ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True)
    note: Mapped[str] = mapped_column(String(2000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
