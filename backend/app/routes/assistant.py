from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.routes.documents import get_db
from app.services.assistant_service import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    AssistantConfigurationError,
    GroqProviderError,
    RetrievedEvidence,
    generate_grounded_answer,
    retrieve_evidence,
)

router = APIRouter(prefix="/api/assistant", tags=["assistant"])
logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)

    @field_validator("question")
    @classmethod
    def question_must_contain_text(cls, value: str) -> str:
        question = value.strip()
        if not question:
            raise ValueError("Question cannot be empty.")
        return question


class Citation(BaseModel):
    document_id: str
    filename: str
    page: int
    chunk_id: str


class AskResponse(BaseModel):
    answer: str
    abstained: bool
    citations: list[Citation]


def _citations(evidence: list[RetrievedEvidence]) -> list[Citation]:
    return [
        Citation(
            document_id=item.document_id,
            filename=item.filename,
            page=item.page_number,
            chunk_id=item.chunk_id,
        )
        for item in evidence
    ]


@router.post("/ask", response_model=AskResponse)
def ask_question(request: AskRequest, db: Session = Depends(get_db)) -> AskResponse:
    try:
        evidence = retrieve_evidence(db, request.question)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Evidence retrieval is currently unavailable. Please try again.",
        ) from error

    logger.info("Assistant evidence retrieval complete: retrieved_chunks=%d", len(evidence))
    if not evidence:
        return AskResponse(answer=INSUFFICIENT_EVIDENCE_MESSAGE, abstained=True, citations=[])

    try:
        answer = generate_grounded_answer(request.question, evidence)
    except AssistantConfigurationError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    except GroqProviderError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    abstained = answer == INSUFFICIENT_EVIDENCE_MESSAGE
    return AskResponse(answer=answer, abstained=abstained, citations=_citations(evidence) if not abstained else [])
