from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import DATABASE_URL, QDRANT_COLLECTION, VECTOR_STORE
from app.database.database import engine

VECTOR_DIMENSION = 384


@dataclass(frozen=True)
class VectorPoint:
    point_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_id: str
    text: str
    vector: list[float]

    def payload(self) -> dict:
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "page_number": self.page_number,
            "chunk_id": self.chunk_id,
            "text": self.text,
        }


@dataclass(frozen=True)
class VectorMatch:
    point_id: str
    payload: dict
    score: float


class VectorStore(Protocol):
    def initialize(self) -> None: ...
    def upsert_document(self, db: Session, document_id: str, points: list[VectorPoint]) -> None: ...
    def search(
        self, db: Session, vector: list[float], *, limit: int, score_threshold: float,
        document_ids: set[str] | None = None,
    ) -> list[VectorMatch]: ...
    def delete_document_vectors(self, db: Session | None, document_id: str) -> None: ...


class QdrantVectorStore:
    def initialize(self) -> None:
        from app.services.indexing_service import get_qdrant_client

        get_qdrant_client()

    def upsert_document(self, db: Session, document_id: str, points: list[VectorPoint]) -> None:
        from qdrant_client.models import PointStruct

        from app.services.indexing_service import _ensure_collection, get_qdrant_client

        client = get_qdrant_client()
        if not points:
            self.delete_document_vectors(db, document_id)
            return
        _ensure_collection(client, len(points[0].vector))
        self.delete_document_vectors(db, document_id)
        client.upsert(
            collection_name=QDRANT_COLLECTION,
            points=[PointStruct(id=point.point_id, vector=point.vector, payload=point.payload()) for point in points],
            wait=True,
        )

    def search(
        self, db: Session, vector: list[float], *, limit: int, score_threshold: float,
        document_ids: set[str] | None = None,
    ) -> list[VectorMatch]:
        from qdrant_client.models import FieldCondition, Filter, MatchAny

        from app.services.indexing_service import get_qdrant_client

        client = get_qdrant_client()
        if not client.collection_exists(QDRANT_COLLECTION):
            return []
        query_filter = None
        if document_ids is not None:
            query_filter = Filter(must=[FieldCondition(key="document_id", match=MatchAny(any=sorted(document_ids)))])
        points = client.query_points(
            collection_name=QDRANT_COLLECTION,
            query=vector,
            limit=limit,
            with_payload=True,
            score_threshold=score_threshold,
            query_filter=query_filter,
        ).points
        return [VectorMatch(str(point.id), point.payload or {}, float(point.score)) for point in points]

    def delete_document_vectors(self, db: Session | None, document_id: str) -> None:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        from app.services.indexing_service import get_qdrant_client

        client = get_qdrant_client()
        if client.collection_exists(QDRANT_COLLECTION):
            selector = Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))])
            client.delete(collection_name=QDRANT_COLLECTION, points_selector=selector, wait=True)


class PgVectorStore:
    TABLE = "arkspace_document_chunks"

    def __init__(self, target_engine: Engine):
        if target_engine.dialect.name != "postgresql" or not DATABASE_URL.startswith("postgresql+psycopg://"):
            raise RuntimeError("VECTOR_STORE=pgvector requires a PostgreSQL DATABASE_URL using psycopg 3.")
        self.engine = target_engine
        # Supabase commonly installs extensions in `extensions`, while local
        # PostgreSQL installations often use `public`. initialize() discovers
        # the actual schema before the app accepts requests.
        self.vector_schema = "extensions"

    def initialize(self) -> None:
        with self.engine.connect() as connection:
            extension_schema = connection.execute(text("""
                SELECT namespace.nspname
                FROM pg_extension extension
                JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
                WHERE extension.extname = 'vector'
            """)).scalar_one_or_none()
            table_exists = connection.execute(text(
                "SELECT to_regclass('public.arkspace_document_chunks') IS NOT NULL"
            )).scalar_one()
            columns = set(connection.execute(text("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'arkspace_document_chunks'
            """)).scalars()) if table_exists else set()
            embedding_type = connection.execute(text("""
                SELECT format_type(a.atttypid, a.atttypmod)
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = 'arkspace_document_chunks'
                  AND a.attname = 'embedding' AND NOT a.attisdropped
            """)).scalar_one_or_none() if table_exists else None
        if not extension_schema:
            raise RuntimeError("The PostgreSQL vector extension is not enabled; apply the approved pgvector migration first.")
        if not table_exists:
            raise RuntimeError("The pgvector chunk table is missing; apply the additive pgvector migration before startup.")
        expected_columns = {"id", "document_id", "filename", "page_number", "chunk_id", "text", "embedding"}
        formatted_embedding_type = (embedding_type or "").rsplit(".", 1)[-1].strip('"')
        if not expected_columns.issubset(columns):
            raise RuntimeError("The pgvector chunk table is incompatible: one or more required columns are missing.")
        if formatted_embedding_type != f"vector({VECTOR_DIMENSION})":
            raise RuntimeError("The pgvector chunk table is incompatible: embedding must use vector(384).")

        with self.engine.connect() as validation_connection:
            schema_checks = validation_connection.execute(text("""
            WITH chunk_table AS (
                SELECT c.oid AS table_oid, c.relrowsecurity AS rls_enabled,
                       c.relforcerowsecurity AS rls_forced,
                       max(a.attnum) FILTER (WHERE a.attname = 'id') AS id_attnum,
                       max(a.attnum) FILTER (WHERE a.attname = 'document_id') AS document_id_attnum,
                       max(a.attnum) FILTER (WHERE a.attname = 'chunk_id') AS chunk_id_attnum
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND NOT a.attisdropped
                WHERE n.nspname = 'public' AND c.relname = 'arkspace_document_chunks'
                GROUP BY c.oid, c.relrowsecurity, c.relforcerowsecurity
            ), document_table AS (
                SELECT c.oid AS table_oid,
                       max(a.attnum) FILTER (WHERE a.attname = 'id') AS id_attnum
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND NOT a.attisdropped
                WHERE n.nspname = 'public' AND c.relname = 'documents'
                GROUP BY c.oid
            )
            SELECT
                EXISTS (
                    SELECT 1 FROM chunk_table
                    JOIN pg_attribute id_column ON id_column.attrelid = chunk_table.table_oid
                    WHERE id_column.attname = 'id' AND NOT id_column.attisdropped
                      AND format_type(id_column.atttypid, id_column.atttypmod) = 'uuid'
                ) AS id_is_uuid,
                EXISTS (
                    SELECT 1 FROM pg_constraint constraint_row, chunk_table
                    WHERE constraint_row.conrelid = chunk_table.table_oid
                      AND constraint_row.contype = 'p'
                      AND constraint_row.conkey = ARRAY[chunk_table.id_attnum]::smallint[]
                ) AS has_id_primary_key,
                EXISTS (
                    SELECT 1 FROM pg_constraint constraint_row, chunk_table, document_table
                    WHERE constraint_row.conrelid = chunk_table.table_oid
                      AND constraint_row.contype = 'f'
                      AND constraint_row.conkey = ARRAY[chunk_table.document_id_attnum]::smallint[]
                      AND constraint_row.confrelid = document_table.table_oid
                      AND constraint_row.confkey = ARRAY[document_table.id_attnum]::smallint[]
                      AND constraint_row.confdeltype = 'c'
                ) AS has_document_cascade_foreign_key,
                EXISTS (
                    SELECT 1 FROM pg_constraint constraint_row, chunk_table
                    WHERE constraint_row.conrelid = chunk_table.table_oid
                      AND constraint_row.contype = 'u'
                      AND constraint_row.conkey = ARRAY[
                          chunk_table.document_id_attnum, chunk_table.chunk_id_attnum
                      ]::smallint[]
                ) AS has_document_chunk_unique_constraint,
                EXISTS (
                    SELECT 1 FROM pg_index index_row
                    JOIN pg_class index_table ON index_table.oid = index_row.indexrelid
                    JOIN pg_am access_method ON access_method.oid = index_table.relam
                    JOIN chunk_table ON chunk_table.table_oid = index_row.indrelid
                    WHERE index_table.relname = 'ix_arkspace_document_chunks_document_id'
                      AND index_row.indisvalid AND index_row.indisready
                      AND index_row.indpred IS NULL
                      AND index_row.indnkeyatts = 1
                      AND index_row.indkey[0] = chunk_table.document_id_attnum
                      AND access_method.amname = 'btree'
                ) AS has_document_id_index,
                EXISTS (SELECT 1 FROM chunk_table WHERE rls_enabled) AS has_row_level_security,
                EXISTS (
                    SELECT 1 FROM chunk_table
                    JOIN pg_class table_row ON table_row.oid = chunk_table.table_oid
                    JOIN pg_roles role_row ON role_row.rolname = current_user
                    WHERE table_row.relrowsecurity
                      AND (
                          role_row.rolsuper OR role_row.rolbypassrls
                          OR (table_row.relowner = role_row.oid AND NOT chunk_table.rls_forced)
                      )
                      AND has_table_privilege(current_user, table_row.oid, 'SELECT')
                      AND has_table_privilege(current_user, table_row.oid, 'INSERT')
                      AND has_table_privilege(current_user, table_row.oid, 'DELETE')
                ) AS backend_role_can_access_table
            """)).mappings().one()
        schema_errors = []
        if not schema_checks["id_is_uuid"] or not schema_checks["has_id_primary_key"]:
            schema_errors.append("UUID primary key")
        if not schema_checks["has_document_cascade_foreign_key"]:
            schema_errors.append("document foreign key with ON DELETE CASCADE")
        if not schema_checks["has_document_chunk_unique_constraint"]:
            schema_errors.append("unique (document_id, chunk_id) constraint")
        if not schema_checks["has_document_id_index"]:
            schema_errors.append("document ID index")
        if not schema_checks["has_row_level_security"]:
            schema_errors.append("enabled row-level security")
        if not schema_checks["backend_role_can_access_table"]:
            schema_errors.append("backend role RLS bypass and SELECT/INSERT/DELETE privileges")
        if schema_errors:
            raise RuntimeError("The pgvector chunk table is incompatible: missing or invalid " + ", ".join(schema_errors) + ".")
        self.vector_schema = str(extension_schema)

    def _qualified_vector_type(self) -> str:
        schema = self.engine.dialect.identifier_preparer.quote(self.vector_schema)
        return f"{schema}.vector({VECTOR_DIMENSION})"

    def _qualified_cosine_operator(self) -> str:
        schema = self.engine.dialect.identifier_preparer.quote(self.vector_schema)
        return f"OPERATOR({schema}.<=>)"

    @staticmethod
    def _vector_literal(vector: list[float]) -> str:
        if len(vector) != VECTOR_DIMENSION:
            raise ValueError(f"Expected {VECTOR_DIMENSION}-dimensional embeddings.")
        return json.dumps([float(value) for value in vector], separators=(",", ":"))

    def upsert_document(self, db: Session, document_id: str, points: list[VectorPoint]) -> None:
        """Replace one document's vectors within the caller's PostgreSQL transaction."""
        if any(point.document_id != document_id for point in points):
            raise ValueError("All vector points must belong to the document being indexed.")
        vector_type = self._qualified_vector_type()
        insert = text(f"""
            INSERT INTO {self.TABLE}
                (id, document_id, filename, page_number, chunk_id, text, embedding)
            VALUES
                (CAST(:point_id AS UUID), :document_id, :filename, :page_number, :chunk_id, :text,
                 CAST(:embedding AS {vector_type}))
        """)
        with db.begin_nested():
            db.execute(text(f"DELETE FROM {self.TABLE} WHERE document_id = :document_id"), {"document_id": document_id})
            if points:
                db.execute(insert, [
                    {
                        "point_id": point.point_id,
                        "document_id": point.document_id,
                        "filename": point.filename,
                        "page_number": point.page_number,
                        "chunk_id": point.chunk_id,
                        "text": point.text,
                        "embedding": self._vector_literal(point.vector),
                    }
                    for point in points
                ])

    def search(
        self, db: Session, vector: list[float], *, limit: int, score_threshold: float,
        document_ids: set[str] | None = None,
    ) -> list[VectorMatch]:
        vector_type = self._qualified_vector_type()
        cosine_operator = self._qualified_cosine_operator()
        query = f"""
            SELECT id, document_id, filename, page_number, chunk_id, text,
                   1.0 - cosine_distance AS score
            FROM (
                SELECT id, document_id, filename, page_number, chunk_id, text,
                       embedding {cosine_operator} CAST(:query_vector AS {vector_type}) AS cosine_distance
                FROM {self.TABLE}
                WHERE embedding {cosine_operator} CAST(:query_vector AS {vector_type}) <= :maximum_distance
                {{document_filter}}
                ORDER BY embedding {cosine_operator} CAST(:query_vector AS {vector_type})
                LIMIT :candidate_limit
            ) AS nearest
            ORDER BY cosine_distance
        """
        params: dict = {
            "query_vector": self._vector_literal(vector),
            "maximum_distance": 1.0 - score_threshold,
            "candidate_limit": limit,
        }
        if document_ids is None:
            query = query.replace("{document_filter}", "")
            statement = text(query)
        else:
            if not document_ids:
                return []
            query = query.replace("{document_filter}", "AND document_id IN :document_ids")
            statement = text(query).bindparams(bindparam("document_ids", expanding=True))
            params["document_ids"] = sorted(document_ids)
        rows = db.execute(statement, params).mappings()
        return [
            VectorMatch(
                point_id=str(row["id"]),
                payload={
                    "document_id": str(row["document_id"]),
                    "filename": row["filename"],
                    "page_number": row["page_number"],
                    "chunk_id": row["chunk_id"],
                    "text": row["text"],
                },
                score=float(row["score"]),
            )
            for row in rows
        ]

    def delete_document_vectors(self, db: Session | None, document_id: str) -> None:
        if db is None:
            raise RuntimeError("A database session is required to delete pgvector document chunks.")
        db.execute(text(f"DELETE FROM {self.TABLE} WHERE document_id = :document_id"), {"document_id": document_id})


@lru_cache(maxsize=1)
def get_vector_store() -> VectorStore:
    if VECTOR_STORE == "qdrant":
        return QdrantVectorStore()
    if VECTOR_STORE == "pgvector":
        return PgVectorStore(engine)
    raise RuntimeError("VECTOR_STORE must be either 'qdrant' or 'pgvector'.")
