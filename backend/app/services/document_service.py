from __future__ import annotations

from io import BytesIO
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

from fastapi import HTTPException, UploadFile, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import MAX_UPLOAD_SIZE_BYTES, UPLOAD_DIR
from app.database.models import Document


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


async def read_and_validate_pdf(file: UploadFile) -> bytes:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise _bad_request("Only PDF files are accepted.")

    contents = await file.read(MAX_UPLOAD_SIZE_BYTES + 1)
    if not contents:
        raise _bad_request("The uploaded file is empty.")
    if len(contents) > MAX_UPLOAD_SIZE_BYTES:
        limit_mb = MAX_UPLOAD_SIZE_BYTES / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"The uploaded file exceeds the {limit_mb:g} MB size limit.",
        )
    if not contents.startswith(b"%PDF-"):
        raise _bad_request("The uploaded file is not a valid PDF.")
    return contents


def extract_pdf_text(contents: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(contents))
        text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except (PdfReadError, ValueError, OSError) as error:
        raise _bad_request("The PDF could not be read. Please upload a valid, unencrypted PDF.") from error

    if not text:
        raise _bad_request("No extractable text was found in this PDF.")
    return text


def save_document(db: Session, filename: str, contents: bytes, extracted_text: str) -> Document:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    document_id = str(uuid4())
    stored_filename = f"{document_id}.pdf"
    target = UPLOAD_DIR / stored_filename

    try:
        target.write_bytes(contents)
        document = Document(
            id=document_id,
            filename=Path(filename).name,
            stored_filename=stored_filename,
            processing_status="uploaded",
            extracted_text_length=len(extracted_text),
            category="Other",
            description="",
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        return document
    except Exception:
        db.rollback()
        if target.exists():
            target.unlink()
        raise


def list_documents(db: Session) -> list[Document]:
    return list(db.scalars(select(Document).order_by(Document.uploaded_at.desc())))


def delete_document(db: Session, document: Document) -> None:
    """Remove vectors first, then the DB row, and finally the local PDF if present."""
    from app.services.indexing_service import delete_document_vectors

    delete_document_vectors(document.id)
    stored_path = UPLOAD_DIR / document.stored_filename
    db.delete(document)
    db.commit()
    try:
        stored_path.unlink(missing_ok=True)
    except OSError:
        # The source record and vectors are gone; a stale local file is safe to clean up later.
        pass


def update_document_metadata(db: Session, document: Document, category: str, description: str) -> Document:
    document.category = category
    document.description = description
    document.last_updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(document)
    return document
