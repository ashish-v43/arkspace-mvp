-- Additive schema only. The vector extension must already be enabled.
-- This migration is intentionally not executed by application startup.
-- Discover the extension schema so Supabase `extensions` and local `public`
-- installations both work without relying on the session search_path.
-- RLS is enabled without policies for anon/authenticated. The backend database
-- role must already own this table (without FORCE RLS) or have BYPASSRLS, and
-- already have SELECT/INSERT/DELETE privileges. No role or grant changes are
-- made here. Review that role assumption before applying this migration.
BEGIN;

DO $$
DECLARE
    vector_schema TEXT;
BEGIN
    SELECT namespace.nspname
      INTO vector_schema
      FROM pg_extension extension
      JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
     WHERE extension.extname = 'vector';

    IF vector_schema IS NULL THEN
        RAISE EXCEPTION 'The vector extension must be enabled before this migration';
    END IF;

    EXECUTE format($create_table$
        CREATE TABLE IF NOT EXISTS public.arkspace_document_chunks (
            id UUID PRIMARY KEY,
            document_id VARCHAR(36) NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
            filename VARCHAR(255) NOT NULL,
            page_number INTEGER NOT NULL,
            chunk_id VARCHAR(128) NOT NULL,
            text TEXT NOT NULL,
            embedding %I.vector(384) NOT NULL,
            CONSTRAINT uq_arkspace_chunk_document_chunk UNIQUE (document_id, chunk_id)
        )
    $create_table$, vector_schema);
END
$$;

CREATE INDEX IF NOT EXISTS ix_arkspace_document_chunks_document_id
    ON public.arkspace_document_chunks (document_id);

ALTER TABLE public.arkspace_document_chunks ENABLE ROW LEVEL SECURITY;

COMMIT;
