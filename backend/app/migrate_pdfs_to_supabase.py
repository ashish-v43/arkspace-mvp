"""One-time, hash-verified copy of ArkSpace PDFs into Supabase Storage.

This utility only reads PostgreSQL document metadata and backup PDF bytes. It
never changes database rows, deletes storage objects, or overwrites objects.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from dotenv import dotenv_values
from sqlalchemy import select

BACKUP_UPLOADS = Path(r"C:\Users\ashva\Desktop\projects\arkspaceBackups\uploads")
ENV_FILE = Path(__file__).resolve().parents[1] / ".env.cloud"
EXPECTED_BUCKET = "arkspace-documents"
EXPECTED_DOCUMENT_COUNT = 2


class PdfStorageMigrationError(RuntimeError):
    """A safe source, target, or validation failure."""


@dataclass(frozen=True)
class DocumentObject:
    document_id: str
    stored_filename: str
    content_hash: str | None


@dataclass
class FileResult:
    document_id: str
    stored_filename: str
    source_validation: str = "not_checked"
    object_status: str = "not_checked"
    downloaded_verification: str = "not_run"
    success: bool = False
    detail: str = ""


@dataclass
class _PendingObject:
    document: DocumentObject
    result: FileResult
    contents: bytes | None = None
    existing_contents: bytes | None = None


def read_document_records(session, document_model) -> list[DocumentObject]:
    rows = session.execute(select(
        document_model.id,
        document_model.stored_filename,
        document_model.content_hash,
    )).all()
    return [DocumentObject(str(row.id), str(row.stored_filename), row.content_hash) for row in rows]


def _hash(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _validate_source(document: DocumentObject, source_dir: Path) -> tuple[bytes | None, str]:
    if not document.document_id or not document.stored_filename:
        return None, "document metadata is incomplete"
    if document.stored_filename != f"{document.document_id}.pdf":
        return None, "stored filename does not match the existing document ID convention"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", document.content_hash or ""):
        return None, "database content hash is missing or invalid"

    root = source_dir.resolve()
    if not root.is_dir():
        return None, "backup uploads directory is missing"
    candidate = root / document.stored_filename
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None, "matching backup PDF is missing or outside the backup directory"
    if not resolved.is_file():
        return None, "matching backup PDF is missing"

    try:
        contents = resolved.read_bytes()
    except OSError:
        return None, "matching backup PDF could not be read"
    if not contents.startswith(b"%PDF-"):
        return None, "matching backup file is not a PDF"
    if _hash(contents).lower() != document.content_hash.lower():
        return None, "backup PDF SHA-256 does not match the database content hash"
    return contents, "validated"


def migrate_pdf_objects(
    documents: list[DocumentObject],
    source_dir: Path,
    storage,
    *,
    expected_count: int = EXPECTED_DOCUMENT_COUNT,
) -> list[FileResult]:
    if len(documents) != expected_count:
        raise PdfStorageMigrationError(
            f"Expected exactly {expected_count} PostgreSQL document records; found {len(documents)}."
        )
    if len({document.document_id for document in documents}) != len(documents):
        raise PdfStorageMigrationError("PostgreSQL returned duplicate document IDs; no storage objects were changed.")

    pending: list[_PendingObject] = []
    for document in documents:
        result = FileResult(document.document_id, document.stored_filename)
        contents, source_status = _validate_source(document, source_dir)
        result.source_validation = "passed" if contents is not None else "failed"
        if contents is None:
            result.detail = source_status
        else:
            result.detail = "source SHA-256 matches database"
        pending.append(_PendingObject(document, result, contents))

    # Validate every source before performing any Storage operation.
    if any(item.contents is None for item in pending):
        for item in pending:
            if item.contents is not None:
                item.result.detail = "upload skipped because another source PDF failed validation"
        return [item.result for item in pending]

    # Check all pre-existing objects before uploading any missing object. This
    # prevents a detectable conflict from causing partial uploads in this run.
    check_failed = False
    for item in pending:
        try:
            item.existing_contents = storage.read_if_exists(item.document.stored_filename)
        except Exception:
            item.result.object_status = "check_failed"
            item.result.detail = "existing Storage object could not be checked"
            check_failed = True
    if check_failed:
        for item in pending:
            if item.result.object_status == "not_checked":
                item.result.detail = "upload skipped because an existing-object check failed"
        return [item.result for item in pending]

    mismatch_found = False
    for item in pending:
        if item.existing_contents is None:
            continue
        if _hash(item.existing_contents).lower() != item.document.content_hash.lower():
            item.result.object_status = "existing_mismatch"
            item.result.downloaded_verification = "failed"
            item.result.detail = "existing Storage object SHA-256 differs from the database content hash"
            mismatch_found = True
        else:
            item.result.object_status = "already_present"
            item.result.downloaded_verification = "passed"
            item.result.success = True
            item.result.detail = "existing Storage object SHA-256 matches database"
    if mismatch_found:
        for item in pending:
            if item.existing_contents is None:
                item.result.object_status = "not_uploaded_conflict"
                item.result.detail = "upload skipped because another existing object has different content"
        return [item.result for item in pending]

    for item in pending:
        if item.existing_contents is not None:
            continue
        try:
            storage.save(item.document.stored_filename, item.contents)
            item.result.object_status = "uploaded"
        except Exception:
            item.result.object_status = "upload_failed"
            item.result.detail = "Storage upload failed; no existing object was overwritten"
            continue

        try:
            downloaded = storage.read(item.document.stored_filename)
        except Exception:
            item.result.downloaded_verification = "failed"
            item.result.detail = "uploaded object could not be downloaded for verification"
            continue
        if _hash(downloaded).lower() != item.document.content_hash.lower():
            item.result.downloaded_verification = "failed"
            item.result.detail = "downloaded Storage object SHA-256 differs from the database content hash"
            continue
        item.result.downloaded_verification = "passed"
        item.result.success = True
        item.result.detail = "uploaded and downloaded SHA-256 matches database"

    return [item.result for item in pending]


def _cloud_dependencies(env_file: Path):
    values = dotenv_values(env_file)
    required = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_STORAGE_BUCKET")
    if any(not isinstance(values.get(name), str) or not values[name].strip() for name in required):
        raise PdfStorageMigrationError("backend/.env.cloud is missing required database or Supabase Storage settings.")
    if values["SUPABASE_STORAGE_BUCKET"].strip() != EXPECTED_BUCKET:
        raise PdfStorageMigrationError("backend/.env.cloud does not select the expected arkspace-documents bucket.")

    # Set only these process-local variables before importing the app's shared
    # SQLAlchemy engine and Storage factory. Nothing is written back to env files.
    for name in required:
        os.environ[name] = values[name].strip()
    os.environ["STORAGE_MODE"] = "supabase"

    try:
        from app.config import DATABASE_URL
        from app.database.database import engine
        from app.database.models import Document
        from app.services.file_storage import get_file_storage
    except Exception as error:
        raise PdfStorageMigrationError("Cloud migration dependencies could not be initialized; details suppressed.") from error
    if not DATABASE_URL.startswith("postgresql+psycopg://") or engine.dialect.name != "postgresql":
        raise PdfStorageMigrationError("backend/.env.cloud DATABASE_URL must target PostgreSQL using psycopg 3.")
    return engine, Document, get_file_storage()


def _arguments(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Hash-verified one-time PDF migration to Supabase Storage.")
    parser.add_argument(
        "--execute",
        action="store_true",
        required=True,
        help="Read cloud document metadata and explicitly upload/verify the two PDF objects.",
    )
    return parser.parse_args(argv)


def _print_results(results: list[FileResult]) -> None:
    for result in results:
        status = "PASS" if result.success else "FAIL"
        print(
            f"{status} document_id={result.document_id} stored_filename={result.stored_filename} "
            f"source={result.source_validation} object={result.object_status} "
            f"download_verification={result.downloaded_verification} detail={result.detail}"
        )


def main(argv: Iterable[str] | None = None) -> int:
    _arguments(argv)
    engine = None
    try:
        engine, document_model, storage = _cloud_dependencies(ENV_FILE)
        from sqlalchemy.orm import Session

        with Session(engine) as session:
            documents = read_document_records(session, document_model)
        results = migrate_pdf_objects(documents, BACKUP_UPLOADS, storage)
        _print_results(results)
        if not all(result.success for result in results):
            print("PDF Storage migration incomplete. No source files or database records were changed.", file=sys.stderr)
            return 2
        print("PDF Storage migration completed; source files and database records were unchanged.")
        return 0
    except PdfStorageMigrationError as error:
        print(f"PDF Storage migration stopped: {error}", file=sys.stderr)
        return 2
    except Exception:
        print("PDF Storage migration failed; database and provider details were suppressed.", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
