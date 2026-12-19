from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)
from sqlalchemy.orm import Session

from app.config import (
    EMBEDDING_MODEL,
    QDRANT_API_KEY,
    QDRANT_COLLECTION,
    QDRANT_MODE,
    QDRANT_PATH,
    QDRANT_URL,
    UPLOAD_DIR,
)
from app.database.models import Document, DocumentSummary

CHUNK_SIZE_TOKENS = 500
CHUNK_OVERLAP_TOKENS = 75
_QDRANT_CLIENT: QdrantClient | None = None
_QDRANT_CLIENT_LOCK = Lock()


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class TextChunk:
    document_id: str
    filename: str
    page_number: int
    chunk_id: str
    text: str


def extract_pdf_pages(pdf_path: Path) -> list[ExtractedPage]:
    """Extract text per source PDF page; page numbers remain one-based."""
    try:
        reader = PdfReader(pdf_path)
        pages = [
            ExtractedPage(page_number=index, text=(page.extract_text() or "").strip())
            for index, page in enumerate(reader.pages, start=1)
        ]
    except (PdfReadError, ValueError, OSError) as error:
        raise ValueError("The stored PDF could not be read.") from error

    if not pages or not any(page.text for page in pages):
        raise ValueError("No extractable text was found in this PDF.")
    return pages


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE_TOKENS, overlap: int = CHUNK_OVERLAP_TOKENS) -> list[str]:
    """Split whitespace-delimited tokens; this is a documented token approximation."""
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Chunk overlap must be non-negative and smaller than the chunk size.")

    words = text.split()
    step = chunk_size - overlap
    return [" ".join(words[start : start + chunk_size]) for start in range(0, len(words), step) if words[start : start + chunk_size]]


def build_chunks(document: Document, pages: list[ExtractedPage]) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for page in pages:
        for position, text in enumerate(chunk_text(page.text), start=1):
            chunks.append(
                TextChunk(
                    document_id=document.id,
                    filename=document.filename,
                    page_number=page.page_number,
                    chunk_id=f"page-{page.page_number}-chunk-{position}",
                    text=text,
                )
            )
    if not chunks:
        raise ValueError("No text chunks could be created from this PDF.")
    return chunks


@lru_cache(maxsize=1)
def get_embedding_model():
    try:
        from fastembed import TextEmbedding

        return TextEmbedding(model_name=EMBEDDING_MODEL)
    except ImportError as error:
        raise RuntimeError("FastEmbed is not installed. Install backend requirements first.") from error
    except Exception as error:
        raise RuntimeError(
            "The local embedding model could not be loaded. Ensure the model download can access the network on first use."
        ) from error


def get_qdrant_client() -> QdrantClient:
    global _QDRANT_CLIENT
    with _QDRANT_CLIENT_LOCK:
        if _QDRANT_CLIENT is None:
            if QDRANT_MODE == "embedded":
                QDRANT_PATH.mkdir(parents=True, exist_ok=True)
                _QDRANT_CLIENT = QdrantClient(path=str(QDRANT_PATH))
            elif QDRANT_MODE == "server":
                if not QDRANT_URL:
                    raise RuntimeError("QDRANT_URL must be set when QDRANT_MODE=server.")
                client_options = {"url": QDRANT_URL}
                if QDRANT_API_KEY:
                    client_options["api_key"] = QDRANT_API_KEY
                _QDRANT_CLIENT = QdrantClient(**client_options)
            else:
                raise RuntimeError("QDRANT_MODE must be either 'embedded' or 'server'.")
        return _QDRANT_CLIENT


def close_qdrant_client() -> None:
    """Close the process-wide client when the application shuts down."""
    global _QDRANT_CLIENT
    with _QDRANT_CLIENT_LOCK:
        if _QDRANT_CLIENT is not None:
            _QDRANT_CLIENT.close()
            _QDRANT_CLIENT = None


def _embed_texts(texts: list[str]) -> list[list[float]]:
    vectors = list(get_embedding_model().embed(texts))
    if not vectors:
        raise ValueError("The embedding model did not return vectors.")
    return [vector.tolist() for vector in vectors]


def _ensure_collection(client: QdrantClient, vector_size: int) -> None:
    if not client.collection_exists(QDRANT_COLLECTION):
        client.create_collection(
            collection_name=QDRANT_COLLECTION,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )
        return

    collection = client.get_collection(QDRANT_COLLECTION)
    existing_size = collection.config.params.vectors.size
    if existing_size != vector_size:
        raise ValueError(
            f"Qdrant collection vector size ({existing_size}) does not match embedding size ({vector_size})."
        )


def _point_id(chunk: TextChunk) -> str:
    return str(uuid5(NAMESPACE_URL, f"arkspace:{chunk.document_id}:{chunk.chunk_id}"))


def delete_document_vectors(document_id: str) -> None:
    client = get_qdrant_client()
    if not client.collection_exists(QDRANT_COLLECTION):
        return
    document_filter = Filter(
        must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]
    )
    client.delete(collection_name=QDRANT_COLLECTION, points_selector=document_filter, wait=True)


def index_document(db: Session, document: Document) -> tuple[int, int]:
    pdf_path = UPLOAD_DIR / document.stored_filename
    if not pdf_path.is_file():
        raise FileNotFoundError("The stored PDF file could not be found.")

    pages = extract_pdf_pages(pdf_path)
    current_hash = sha256(pdf_path.read_bytes()).hexdigest()
    chunks = build_chunks(document, pages)
    vectors = _embed_texts([chunk.text for chunk in chunks])
    if len(vectors) != len(chunks):
        raise ValueError("The embedding model returned an unexpected number of vectors.")

    client = get_qdrant_client()
    _ensure_collection(client, len(vectors[0]))
    delete_document_vectors(document.id)
    client.upsert(
        collection_name=QDRANT_COLLECTION,
        points=[
            PointStruct(
                id=_point_id(chunk),
                vector=vector,
                payload={
                    "document_id": chunk.document_id,
                    "filename": chunk.filename,
                    "page_number": chunk.page_number,
                    "chunk_id": chunk.chunk_id,
                    "text": chunk.text,
                },
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ],
        wait=True,
    )
    document.processing_status = "indexed"
    if document.content_hash != current_hash:
        db.query(DocumentSummary).filter_by(document_id=document.id).delete()
    document.content_hash = current_hash
    db.commit()
    return len(pages), len(chunks)


def mark_indexing_failed(db: Session, document: Document) -> None:
    document.processing_status = "failed"
    db.commit()
