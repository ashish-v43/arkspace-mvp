-- Additive security migration for the eight SQLAlchemy relational tables.
-- Run only after the guarded relational schema initializer succeeds.
-- No policies, grants, role changes, or FORCE ROW LEVEL SECURITY are used.
-- Apply using the same PostgreSQL role the backend uses, which must own these
-- tables (so it bypasses RLS) or have BYPASSRLS plus existing table privileges.
BEGIN;

ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.compliance_controls ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.control_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.control_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.finding_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.finding_progress ENABLE ROW LEVEL SECURITY;

COMMIT;
