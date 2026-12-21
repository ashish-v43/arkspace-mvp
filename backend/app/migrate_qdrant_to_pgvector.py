"""One-time, verified import of the reviewed Qdrant export into pgvector.

The default command is read-only. This utility never connects to Qdrant and
never deletes or changes source data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from dotenv import dotenv_values
from sqlalchemy import text

SOURCE_EXPORT = Path(__file__).resolve().parents[2] / "migration-safety" / "qdrant-export.json"
EXPECTED_EXPORT_SHA256 = "6eaa515ee14f1ed3cdf886fe9a2a9f7cd3e08fe08f1039f7b2452010771eb6d0"
ENV_FILE = Path(__file__).resolve().parents[1] / ".env.cloud"
EXPECTED_POINT_COUNT = 31
VECTOR_DIMENSION = 384
REQUIRED_PAYLOAD_FIELDS = frozenset({"document_id", "filename", "page_number", "chunk_id", "text"})
RETRIEVAL_CANDIDATE_LIMIT = 12
DEFAULT_SIMILARITY_THRESHOLD = 0.35
RETRIEVAL_SCORE_TOLERANCE = 1e-5


class VectorMigrationError(RuntimeError):
    """A safe source, destination, or validation failure."""


@dataclass(frozen=True)
class ExportPoint:
    point_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_id: str
    text: str
    vector: tuple[float, ...]

    def payload(self) -> dict:
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "page_number": self.page_number,
            "chunk_id": self.chunk_id,
            "text": self.text,
        }


@dataclass(frozen=True)
class PreflightResult:
    document_count: int
    source_points: int
    destination_points: int
    matching_points: int
    missing_points: int
    retrieval_parity: str


def _canonical_point_id(value: object) -> str:
    if not isinstance(value, str):
        raise VectorMigrationError("An export point has an invalid UUID identifier.")
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError):
        raise VectorMigrationError("An export point has an invalid UUID identifier.") from None


def _as_float32(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise VectorMigrationError("An export vector contains a non-numeric value.")
    try:
        numeric = float(value)
        if not math.isfinite(numeric):
            raise VectorMigrationError("An export vector contains a non-finite value.")
        normalized = struct.unpack("!f", struct.pack("!f", numeric))[0]
    except (OverflowError, ValueError, struct.error):
        raise VectorMigrationError("An export vector value cannot be represented by PostgreSQL vector(384).") from None
    if not math.isfinite(normalized):
        raise VectorMigrationError("An export vector value cannot be represented by PostgreSQL vector(384).")
    return normalized


def validate_export_data(raw_points: object) -> list[ExportPoint]:
    if not isinstance(raw_points, list) or len(raw_points) != EXPECTED_POINT_COUNT:
        raise VectorMigrationError(f"The Qdrant export must contain exactly {EXPECTED_POINT_COUNT} points.")

    points: list[ExportPoint] = []
    point_ids: set[str] = set()
    document_chunks: set[tuple[str, str]] = set()
    for raw in raw_points:
        if not isinstance(raw, dict) or set(raw) != {"id", "payload", "vector"}:
            raise VectorMigrationError("The Qdrant export point structure is incompatible.")
        point_id = _canonical_point_id(raw["id"])
        if point_id in point_ids:
            raise VectorMigrationError("The Qdrant export contains duplicate point IDs.")
        point_ids.add(point_id)

        payload = raw["payload"]
        if not isinstance(payload, dict) or set(payload) != REQUIRED_PAYLOAD_FIELDS:
            raise VectorMigrationError("An export payload is missing required fields or contains unsupported extra fields.")
        document_id = payload["document_id"]
        filename = payload["filename"]
        page_number = payload["page_number"]
        chunk_id = payload["chunk_id"]
        chunk_text = payload["text"]
        if not isinstance(document_id, str) or not document_id or len(document_id) > 36:
            raise VectorMigrationError("An export payload contains an invalid document ID.")
        if not isinstance(filename, str) or not filename or len(filename) > 255:
            raise VectorMigrationError("An export payload contains an invalid filename.")
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            raise VectorMigrationError("An export payload contains an invalid page number.")
        if not isinstance(chunk_id, str) or not chunk_id or len(chunk_id) > 128:
            raise VectorMigrationError("An export payload contains an invalid chunk ID.")
        if not isinstance(chunk_text, str):
            raise VectorMigrationError("An export payload contains an invalid text field.")
        pair = (document_id, chunk_id)
        if pair in document_chunks:
            raise VectorMigrationError("The Qdrant export contains duplicate document/chunk pairs.")
        document_chunks.add(pair)

        vector = raw["vector"]
        if not isinstance(vector, list) or len(vector) != VECTOR_DIMENSION:
            raise VectorMigrationError("Every exported vector must contain exactly 384 values.")
        points.append(ExportPoint(
            point_id=point_id,
            document_id=document_id,
            filename=filename,
            page_number=page_number,
            chunk_id=chunk_id,
            text=chunk_text,
            vector=tuple(_as_float32(value) for value in vector),
        ))
    return points


def read_export(path: Path = SOURCE_EXPORT) -> list[ExportPoint]:
    try:
        export_bytes = path.read_bytes()
        if hashlib.sha256(export_bytes).hexdigest() != EXPECTED_EXPORT_SHA256:
            raise VectorMigrationError("The reviewed Qdrant export SHA-256 does not match its pinned value.")
        raw_points = json.loads(export_bytes.decode("utf-8"))
    except VectorMigrationError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise VectorMigrationError("The reviewed Qdrant JSON export could not be read or parsed.") from None
    return validate_export_data(raw_points)


def validate_document_coverage(points: list[ExportPoint], document_ids: set[str]) -> None:
    if len(document_ids) != 2:
        raise VectorMigrationError("PostgreSQL must contain exactly the two migrated document records.")
    source_ids = {point.document_id for point in points}
    if source_ids != document_ids:
        raise VectorMigrationError("Qdrant export document IDs do not exactly match the two PostgreSQL documents.")


def _decode_pg_vector(value: object) -> tuple[float, ...]:
    if not isinstance(value, str):
        raise VectorMigrationError("A destination vector could not be decoded for verification.")
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        raise VectorMigrationError("A destination vector could not be decoded for verification.") from None
    if not isinstance(decoded, list) or len(decoded) != VECTOR_DIMENSION:
        raise VectorMigrationError("A destination vector has an incompatible dimension.")
    return tuple(_as_float32(item) for item in decoded)


def _read_document_ids(connection) -> set[str]:
    rows = connection.execute(text("SELECT id FROM public.documents")).scalars()
    return {str(document_id) for document_id in rows}


def _read_destination_points(connection) -> dict[str, ExportPoint]:
    rows = connection.execute(text("""
        SELECT id::text AS point_id, document_id, filename, page_number, chunk_id, text,
               embedding::text AS vector_text
        FROM public.arkspace_document_chunks
    """)).mappings()
    destination: dict[str, ExportPoint] = {}
    for row in rows:
        point_id = _canonical_point_id(row["point_id"])
        if point_id in destination:
            raise VectorMigrationError("The pgvector table returned duplicate point IDs.")
        destination[point_id] = ExportPoint(
            point_id=point_id,
            document_id=str(row["document_id"]),
            filename=row["filename"],
            page_number=row["page_number"],
            chunk_id=row["chunk_id"],
            text=row["text"],
            vector=_decode_pg_vector(row["vector_text"]),
        )
    return destination


def _destination_point_count(connection) -> int:
    count = int(connection.execute(text(
        "SELECT count(*) FROM public.arkspace_document_chunks"
    )).scalar_one())
    if count > EXPECTED_POINT_COUNT:
        raise VectorMigrationError("The pgvector table contains more rows than the reviewed export; refusing to inspect or alter it.")
    return count


def _points_match(source: ExportPoint, destination: ExportPoint) -> bool:
    return (
        source.point_id == destination.point_id
        and source.payload() == destination.payload()
        and len(source.vector) == len(destination.vector) == VECTOR_DIMENSION
        # Both stores use float32; exact equality after normalization detects
        # any stored float32 change while allowing JSON decimal round-trips.
        and all(a == b for a, b in zip(source.vector, destination.vector, strict=True))
    )


def _find_missing_points(
    source: list[ExportPoint], destination: dict[str, ExportPoint]
) -> tuple[list[ExportPoint], int]:
    source_by_id = {point.point_id: point for point in source}
    if not set(destination).issubset(source_by_id):
        raise VectorMigrationError("The pgvector table contains point IDs absent from the reviewed Qdrant export.")
    matching = 0
    missing: list[ExportPoint] = []
    for point_id, source_point in source_by_id.items():
        destination_point = destination.get(point_id)
        if destination_point is None:
            missing.append(source_point)
        elif not _points_match(source_point, destination_point):
            raise VectorMigrationError("An existing pgvector row conflicts with the reviewed Qdrant point; no overwrite was attempted.")
        else:
            matching += 1
    return missing, matching


def _assert_foreign_key_integrity(connection) -> None:
    orphan_count = connection.execute(text("""
        SELECT count(*)
        FROM public.arkspace_document_chunks chunk
        LEFT JOIN public.documents document ON document.id = chunk.document_id
        WHERE document.id IS NULL
    """)).scalar_one()
    if int(orphan_count) != 0:
        raise VectorMigrationError("The pgvector table contains document references with no relational record.")


def _cosine_similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    dot = math.fsum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(math.fsum(a * a for a in left))
    right_norm = math.sqrt(math.fsum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        raise VectorMigrationError("A zero-length vector cannot participate in cosine retrieval parity.")
    return dot / (left_norm * right_norm)


def _check_retrieval_parity(
    connection,
    points: list[ExportPoint],
    *,
    vector_type: str,
    cosine_operator: str,
    threshold: float,
    candidate_limit: int = RETRIEVAL_CANDIDATE_LIMIT,
) -> None:
    by_document: dict[str, ExportPoint] = {}
    for point in points:
        by_document.setdefault(point.document_id, point)
    if len(by_document) != 2:
        raise VectorMigrationError("Retrieval parity requires representative vectors from both documents.")

    # Type and operator both use PgVectorStore's discovered extension schema.
    for query_point in by_document.values():
        for scoped_document_id in (None, query_point.document_id):
            document_filter = "" if scoped_document_id is None else "AND document_id = :document_id"
            query = text(f"""
                SELECT id::text AS point_id,
                       1.0 - (embedding {cosine_operator} CAST(:query_vector AS {vector_type})) AS score
                FROM public.arkspace_document_chunks
                WHERE embedding {cosine_operator} CAST(:query_vector AS {vector_type}) <= :maximum_distance
                  {document_filter}
                ORDER BY embedding {cosine_operator} CAST(:query_vector AS {vector_type})
                LIMIT :candidate_limit
            """)
            parameters = {
                "query_vector": json.dumps(query_point.vector, separators=(",", ":"), allow_nan=False),
                "maximum_distance": 1.0 - threshold,
                "candidate_limit": candidate_limit,
            }
            eligible = [
                (point, _cosine_similarity(query_point.vector, point.vector))
                for point in points
                if scoped_document_id is None or point.document_id == scoped_document_id
            ]
            eligible = [(point, score) for point, score in eligible if score >= threshold]
            eligible.sort(key=lambda item: (-item[1], item[0].point_id))
            expected = eligible[:candidate_limit]
            if scoped_document_id is not None:
                parameters["document_id"] = scoped_document_id
            actual = connection.execute(query, parameters).mappings().all()
            actual_ids = [_canonical_point_id(row["point_id"]) for row in actual]
            expected_ids = [point.point_id for point, _ in expected]
            if set(actual_ids) != set(expected_ids) or len(actual_ids) != len(expected_ids):
                raise VectorMigrationError("pgvector retrieval IDs differ from the Qdrant cosine reference.")
            expected_scores = {point.point_id: score for point, score in eligible}
            for row, point_id in zip(actual, actual_ids, strict=True):
                score = float(row["score"])
                reference_score = expected_scores[point_id]
                if not math.isclose(score, reference_score, rel_tol=0.0, abs_tol=RETRIEVAL_SCORE_TOLERANCE):
                    raise VectorMigrationError("pgvector cosine scores differ from the Qdrant cosine reference.")
            for previous_index, previous_id in enumerate(actual_ids):
                for later_id in actual_ids[previous_index + 1:]:
                    if expected_scores[previous_id] + RETRIEVAL_SCORE_TOLERANCE < expected_scores[later_id]:
                        raise VectorMigrationError("pgvector cosine ordering differs from the Qdrant cosine reference.")


def _validate_existing_documents(connection, points: list[ExportPoint]) -> set[str]:
    document_ids = _read_document_ids(connection)
    validate_document_coverage(points, document_ids)
    return document_ids


def preflight(
    engine,
    vector_store,
    points: list[ExportPoint],
    *,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> PreflightResult:
    vector_store.initialize()
    with engine.connect() as connection:
        document_ids = _validate_existing_documents(connection, points)
        _destination_point_count(connection)
        destination = _read_destination_points(connection)
        _assert_foreign_key_integrity(connection)
        missing, matching = _find_missing_points(points, destination)
        parity = "passed" if not missing else "deferred until all source points are present"
        if not missing:
            _check_retrieval_parity(
                connection,
                points,
                vector_type=vector_store._qualified_vector_type(),
                cosine_operator=vector_store._qualified_cosine_operator(),
                threshold=threshold,
            )
    return PreflightResult(len(document_ids), len(points), len(destination), matching, len(missing), parity)


def _execute_migration_transaction(
    engine,
    vector_store,
    points: list[ExportPoint],
    *,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> PreflightResult:
    vector_store.initialize()
    vector_type = vector_store._qualified_vector_type()
    with engine.begin() as connection:
        connection.execute(text(
            "LOCK TABLE public.arkspace_document_chunks IN SHARE ROW EXCLUSIVE MODE"
        ))
        document_ids = _validate_existing_documents(connection, points)
        _destination_point_count(connection)
        destination = _read_destination_points(connection)
        _assert_foreign_key_integrity(connection)
        missing, matching = _find_missing_points(points, destination)
        if missing:
            insert = text(f"""
                INSERT INTO public.arkspace_document_chunks
                    (id, document_id, filename, page_number, chunk_id, text, embedding)
                VALUES
                    (CAST(:point_id AS UUID), :document_id, :filename, :page_number, :chunk_id, :text,
                     CAST(:embedding AS {vector_type}))
            """)
            connection.execute(insert, [
                {
                    "point_id": point.point_id,
                    "document_id": point.document_id,
                    "filename": point.filename,
                    "page_number": point.page_number,
                    "chunk_id": point.chunk_id,
                    "text": point.text,
                    "embedding": json.dumps(point.vector, separators=(",", ":"), allow_nan=False),
                }
                for point in missing
            ])

        destination_after = _read_destination_points(connection)
        still_missing, _ = _find_missing_points(points, destination_after)
        if still_missing or len(destination_after) != len(points):
            raise VectorMigrationError("Post-insert point identity or count verification failed; transaction rolled back.")
        _assert_foreign_key_integrity(connection)
        _check_retrieval_parity(
            connection,
            points,
            vector_type=vector_type,
            cosine_operator=vector_store._qualified_cosine_operator(),
            threshold=threshold,
        )
    return PreflightResult(len(document_ids), len(points), len(points), matching, len(missing), "passed")


def execute_migration(
    engine,
    vector_store,
    points: list[ExportPoint],
    *,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> PreflightResult:
    try:
        return _execute_migration_transaction(
            engine, vector_store, points, threshold=threshold
        )
    except VectorMigrationError:
        raise
    except Exception:
        raise VectorMigrationError(
            "PostgreSQL vector transaction failed and was rolled back; details suppressed."
        ) from None


def _cloud_dependencies(env_file: Path):
    values = dotenv_values(env_file)
    required = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_STORAGE_BUCKET")
    if any(not isinstance(values.get(name), str) or not values[name].strip() for name in required):
        raise VectorMigrationError("backend/.env.cloud is missing required database or Supabase settings.")
    if values["SUPABASE_STORAGE_BUCKET"].strip() != "arkspace-documents":
        raise VectorMigrationError("backend/.env.cloud does not identify the expected ArkSpace project bucket.")
    threshold_text = values.get("RETRIEVAL_SCORE_THRESHOLD") or str(DEFAULT_SIMILARITY_THRESHOLD)
    try:
        threshold = float(threshold_text)
    except (TypeError, ValueError):
        raise VectorMigrationError("backend/.env.cloud has an invalid retrieval threshold.") from None
    if not math.isfinite(threshold) or not 0.0 <= threshold <= 1.0:
        raise VectorMigrationError("backend/.env.cloud has an invalid retrieval threshold.")
    for name in required:
        os.environ[name] = values[name].strip()
    os.environ["VECTOR_STORE"] = "pgvector"
    os.environ["RETRIEVAL_SCORE_THRESHOLD"] = str(threshold)

    try:
        from app.config import DATABASE_URL
        from app.database.database import engine
        from app.services.vector_store import PgVectorStore
    except Exception as error:
        raise VectorMigrationError("Cloud migration dependencies could not be initialized; details suppressed.") from error
    if not DATABASE_URL.startswith("postgresql+psycopg://") or engine.dialect.name != "postgresql":
        raise VectorMigrationError("backend/.env.cloud DATABASE_URL must target PostgreSQL using psycopg 3.")
    return engine, PgVectorStore(engine), threshold


def _arguments(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preflight or import the reviewed Qdrant export into Supabase pgvector.")
    parser.add_argument("--execute", action="store_true", help="Insert missing verified points; omitted means read-only preflight.")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = _arguments(argv)
    engine = None
    try:
        points = read_export()
        engine, vector_store, threshold = _cloud_dependencies(ENV_FILE)
        if args.execute:
            result = execute_migration(engine, vector_store, points, threshold=threshold)
            print(
                f"Migration verified: source_points={result.source_points} destination_points={result.destination_points} "
                f"inserted={result.missing_points} matching_existing={result.matching_points} "
                f"documents={result.document_count} retrieval_parity={result.retrieval_parity}."
            )
        else:
            result = preflight(engine, vector_store, points, threshold=threshold)
            print(
                f"Read-only preflight passed: source_points={result.source_points} destination_points={result.destination_points} "
                f"matching_existing={result.matching_points} missing={result.missing_points} "
                f"documents={result.document_count} retrieval_parity={result.retrieval_parity}."
            )
        return 0
    except VectorMigrationError as error:
        print(f"Qdrant-to-pgvector migration stopped: {error}", file=sys.stderr)
        return 2
    except Exception:
        print("Qdrant-to-pgvector migration failed; database details were suppressed.", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
