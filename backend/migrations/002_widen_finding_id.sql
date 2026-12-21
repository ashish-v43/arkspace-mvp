-- Widen the finding identifier to fit ARK-FND- plus a 32-character UUID.
-- This migration changes only the declared VARCHAR capacity and preserves all values.
BEGIN;

DO $migration$
DECLARE
    current_type text;
    current_length integer;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_class table_row
        JOIN pg_namespace schema_row ON schema_row.oid = table_row.relnamespace
        WHERE schema_row.nspname = 'public'
          AND table_row.relname = 'findings'
          AND table_row.relkind IN ('r', 'p')
    ) THEN
        RAISE EXCEPTION 'Expected public.findings table was not found.';
    END IF;

    SELECT data_type, character_maximum_length
    INTO current_type, current_length
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'findings'
      AND column_name = 'finding_id';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Expected public.findings.finding_id column was not found.';
    END IF;

    IF current_type <> 'character varying' OR current_length IS NULL THEN
        RAISE EXCEPTION 'public.findings.finding_id must be a bounded VARCHAR column; found type %, length %.',
            current_type, current_length;
    END IF;

    IF current_length < 40 THEN
        ALTER TABLE public.findings
            ALTER COLUMN finding_id TYPE VARCHAR(40);
    END IF;
END
$migration$;

COMMIT;
