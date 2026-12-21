from __future__ import annotations

from datetime import datetime
import json
from typing import Generator

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.database.database import SessionLocal
from app.config import READ_ONLY_MODE
from app.database.models import Document
from app.services.document_service import (
    delete_document,
    extract_pdf_text,
    list_documents,
    read_and_validate_pdf,
    save_document,
    update_document_metadata,
)
from app.services.indexing_service import index_document, mark_indexing_failed
from app.database.models import DocumentSummary
from app.services.summarization_service import SummaryProviderError, generate_summary, get_current_summary

router = APIRouter(prefix="/api/documents", tags=["documents"])


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    processing_status: str
    extracted_text_length: int
    uploaded_at: datetime
    category: str = "Other"
    description: str = ""
    last_updated_at: datetime | None = None


class DocumentMetadataUpdate(BaseModel):
    category: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=2000)

    @field_validator("category")
    @classmethod
    def valid_category(cls, value: str) -> str:
        category = value.strip()
        if category not in {"Policy", "Procedure", "Audit Report", "Security Document", "Other"}:
            raise ValueError("Choose a supported document category.")
        return category

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()


class IndexingResponse(BaseModel):
    document_id: str
    filename: str
    processing_status: str
    pages_processed: int
    chunks_indexed: int


class SummaryResponse(BaseModel):
    document_id: str
    content: dict
    generated_at: datetime
    model_identifier: str
    status: str


def summary_response(row: DocumentSummary) -> SummaryResponse:
    return SummaryResponse(document_id=row.document_id, content=json.loads(row.content), generated_at=row.generated_at,
                           model_identifier=row.model_identifier, status=row.status)


@router.get("/{document_id}/summary", response_model=SummaryResponse)
def get_document_summary(document_id: str, db: Session = Depends(get_db)) -> SummaryResponse:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if document.processing_status != "indexed":
        raise HTTPException(status_code=409, detail="Only successfully indexed documents can be summarized.")
    row = get_current_summary(db, document, purge_stale=not READ_ONLY_MODE)
    if row is None:
        raise HTTPException(status_code=404, detail="No current summary exists for this document.")
    return summary_response(row)


def _generate(document_id: str, db: Session, regenerate: bool) -> SummaryResponse:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        return summary_response(generate_summary(db, document, regenerate=regenerate))
    except SummaryProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/{document_id}/summary", response_model=SummaryResponse)
def create_document_summary(document_id: str, db: Session = Depends(get_db)) -> SummaryResponse:
    return _generate(document_id, db, regenerate=False)


@router.post("/{document_id}/summary/regenerate", response_model=SummaryResponse)
def regenerate_document_summary(document_id: str, db: Session = Depends(get_db)) -> SummaryResponse:
    return _generate(document_id, db, regenerate=True)


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...), db: Session = Depends(get_db)
) -> Document:
    contents = await read_and_validate_pdf(file)
    extracted_text = extract_pdf_text(contents)
    return save_document(db, file.filename, contents, extracted_text)


@router.get("", response_model=list[DocumentResponse])
def get_documents(db: Session = Depends(get_db)) -> list[Document]:
    return list_documents(db)


@router.patch("/{document_id}", response_model=DocumentResponse)
def update_document(
    document_id: str, request: DocumentMetadataUpdate, db: Session = Depends(get_db)
) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return update_document_metadata(db, document, request.category, request.description)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(document_id: str, db: Session = Depends(get_db)) -> None:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    try:
        delete_document(db, document)
    except Exception as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document could not be fully removed. Please try again.",
        ) from error


@router.post("/{document_id}/index", response_model=IndexingResponse)
def index_uploaded_document(document_id: str, db: Session = Depends(get_db)) -> IndexingResponse:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if document.processing_status == "deleting":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Document deletion is pending; retry deletion first.")

    try:
        document.processing_status = "indexing"
        db.commit()
        pages_processed, chunks_indexed = index_document(db, document)
    except FileNotFoundError as error:
        mark_indexing_failed(db, document)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except (RuntimeError, ValueError) as error:
        mark_indexing_failed(db, document)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    except Exception as error:
        db.rollback()
        mark_indexing_failed(db, document)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document indexing failed. Please try again.",
        ) from error

    return IndexingResponse(
        document_id=document.id,
        filename=document.filename,
        processing_status=document.processing_status,
        pages_processed=pages_processed,
        chunks_indexed=chunks_indexed,
    )
