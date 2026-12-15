from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.database import Base
from app.database.models import ComplianceControl, Document
from app.routes.findings import FindingCreate, create_finding
from app.routes.compliance import analyze_control_gap
from app.services.assistant_service import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    generate_gap_analysis,
    retrieve_control_evidence,
)
from app.services.gap_analysis_service import build_gap_items, gap_summary


def control(control_id, status=None, evidence=()):
    assessment = SimpleNamespace(
        status=status,
        rationale="review note",
        reviewer_notes="",
        last_assessed_at=datetime.now(timezone.utc),
    ) if status is not None else None
    return SimpleNamespace(
        id=control_id,
        title=f"Control {control_id}",
        category="Organizational",
        description="Example control description",
        framework="ISO/IEC 27001",
        framework_version="2022",
        assessment=assessment,
        evidence_documents=list(evidence),
    )


class GapAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def add_control_and_documents(self, documents):
        control_row = ComplianceControl(
            id="A.5.1", title="Policies", category="Organizational",
            description="Maintain policies.", framework="ISO/IEC 27001", framework_version="2022",
        )
        control_row.evidence_documents.extend(documents)
        self.db.add(control_row)
        self.db.add_all(documents)
        self.db.commit()
        return control_row

    @staticmethod
    def qdrant_point(document_id, *, page=1, score=0.9):
        return SimpleNamespace(
            payload={
                "document_id": document_id,
                "filename": f"{document_id}.pdf",
                "page_number": page,
                "chunk_id": f"page-{page}-chunk-1",
                "text": f"Evidence from {document_id}",
            },
            score=score,
        )

    def mock_qdrant(self, points):
        client = Mock()
        client.collection_exists.return_value = True
        client.query_points.return_value = SimpleNamespace(points=points)
        return patch("app.services.assistant_service.get_qdrant_client", return_value=client), client

    def test_control_retrieval_returns_linked_document_evidence_and_qdrant_filter(self):
        linked = Document(id="linked-1", filename="linked-1.pdf", stored_filename="linked-1.pdf",
                          processing_status="indexed", extracted_text_length=50)
        self.add_control_and_documents([linked])
        context, client = self.mock_qdrant([self.qdrant_point("linked-1", page=3)])
        with context, patch("app.services.assistant_service._embed_texts", return_value=[[0.1, 0.2]]):
            evidence = retrieve_control_evidence(self.db, "policy question", [linked.id])

        self.assertEqual([(item.document_id, item.page_number) for item in evidence], [("linked-1", 3)])
        query_filter = client.query_points.call_args.kwargs["query_filter"]
        self.assertEqual(query_filter.must[0].key, "document_id")
        self.assertEqual(query_filter.must[0].match.any, ["linked-1"])
        self.assertEqual(client.query_points.call_args.kwargs["score_threshold"], 0.35)

    def test_unlinked_high_score_evidence_is_excluded_from_analysis_and_citations(self):
        linked = Document(id="linked-1", filename="linked-1.pdf", stored_filename="linked-1.pdf",
                          processing_status="indexed", extracted_text_length=50)
        unlinked = Document(id="unlinked-1", filename="unlinked-1.pdf", stored_filename="unlinked-1.pdf",
                            processing_status="indexed", extracted_text_length=50)
        self.add_control_and_documents([linked])
        context, _ = self.mock_qdrant([
            self.qdrant_point("unlinked-1", page=9, score=0.99),
            self.qdrant_point("linked-1", page=2, score=0.8),
        ])
        with context, \
             patch("app.services.assistant_service._embed_texts", return_value=[[0.1, 0.2]]), \
             patch("app.routes.compliance.generate_gap_analysis", return_value="Analysis grounded in linked evidence.") as generate:
            result = analyze_control_gap("A.5.1", self.db)

        self.assertFalse(result["abstained"])
        self.assertEqual([citation["document_id"] for citation in result["citations"]], ["linked-1"])
        self.assertEqual([item.document_id for item in generate.call_args.args[1]], ["linked-1"])

    def test_multiple_linked_documents_are_retrieved(self):
        documents = [
            Document(id=f"linked-{index}", filename=f"linked-{index}.pdf", stored_filename=f"linked-{index}.pdf",
                     processing_status="indexed", extracted_text_length=50)
            for index in (1, 2)
        ]
        self.add_control_and_documents(documents)
        context, client = self.mock_qdrant([
            self.qdrant_point("linked-1", page=1),
            self.qdrant_point("linked-2", page=4),
        ])
        with context, patch("app.services.assistant_service._embed_texts", return_value=[[0.1, 0.2]]):
            evidence = retrieve_control_evidence(self.db, "policy question", [item.id for item in documents])

        self.assertEqual({item.document_id for item in evidence}, {"linked-1", "linked-2"})
        self.assertEqual(client.query_points.call_args.kwargs["query_filter"].must[0].match.any,
                         ["linked-1", "linked-2"])

    def test_no_linked_documents_returns_safe_abstention_without_vector_query(self):
        self.add_control_and_documents([])
        context, client = self.mock_qdrant([self.qdrant_point("unrelated")])
        with context:
            result = analyze_control_gap("A.5.1", self.db)

        self.assertTrue(result["abstained"])
        self.assertEqual(result["citations"], [])
        self.assertIn("No relevant indexed evidence", result["analysis"])
        client.query_points.assert_not_called()

    def test_linked_but_unindexed_documents_return_safe_abstention(self):
        linked = Document(id="uploaded-1", filename="uploaded-1.pdf", stored_filename="uploaded-1.pdf",
                          processing_status="uploaded", extracted_text_length=50)
        self.add_control_and_documents([linked])
        context, client = self.mock_qdrant([self.qdrant_point("uploaded-1")])
        with context:
            result = analyze_control_gap("A.5.1", self.db)

        self.assertTrue(result["abstained"])
        self.assertEqual(result["citations"], [])
        self.assertIn("Link and index supporting documents", result["analysis"])
        client.query_points.assert_not_called()

    def test_identifies_assessment_gap_missing_evidence_and_unresolved_finding(self):
        linked_doc = SimpleNamespace(id="doc-1", filename="policy.pdf", processing_status="indexed")
        controls = [
            control("A.5.1", "Partially Supported", [linked_doc]),
            control("A.5.2", "Supported", []),
            control("A.5.3", None, [linked_doc]),
            control("A.5.4", "Supported", [linked_doc]),
        ]
        findings = [
            SimpleNamespace(control_id="A.5.1", finding_id="F-1", title="Review", severity="High", status="In Progress", assigned_owner="Owner", due_date=None),
            SimpleNamespace(control_id="A.5.4", finding_id="F-2", title="Resolved item", severity="Low", status="Resolved", assigned_owner="", due_date=None),
        ]

        items = build_gap_items(controls, findings)
        by_id = {item["id"]: item for item in items}
        self.assertEqual(set(by_id), {"A.5.1", "A.5.2"})
        self.assertTrue(by_id["A.5.1"]["assessment_gap"])
        self.assertFalse(by_id["A.5.1"]["missing_evidence"])
        self.assertEqual(by_id["A.5.1"]["existing_findings"][0]["finding_id"], "F-1")
        self.assertFalse(by_id["A.5.2"]["assessment_gap"])
        self.assertTrue(by_id["A.5.2"]["missing_evidence"])
        self.assertEqual(gap_summary(items), {
            "controls_with_gaps": 2,
            "assessment_gaps": 1,
            "missing_evidence": 1,
            "missing_indexed_evidence": 1,
            "unindexed_evidence": 0,
            "unresolved_findings": 1,
        })

    def test_evidence_links_are_reported_and_resolved_findings_ignored(self):
        doc = SimpleNamespace(id="doc-2", filename="access-review.pdf", processing_status="indexed")
        item = control("A.8.2", "Gap Identified", [doc])
        finding = SimpleNamespace(control_id="A.8.2", finding_id="F-3", title="Closed", severity="Medium", status="Resolved", assigned_owner="", due_date=None)

        result = build_gap_items([item], [finding])[0]
        self.assertEqual(result["evidence"], [{"id": "doc-2", "filename": "access-review.pdf", "processing_status": "indexed"}])
        self.assertEqual(result["existing_findings"], [])

    def test_gap_evidence_status_distinguishes_indexed_uploaded_failed_mixed_and_absent(self):
        indexed = SimpleNamespace(id="doc-indexed", filename="indexed.pdf", processing_status="indexed")
        uploaded = SimpleNamespace(id="doc-uploaded", filename="uploaded.pdf", processing_status="uploaded")
        failed = SimpleNamespace(id="doc-failed", filename="failed.pdf", processing_status="failed")
        mixed_indexed = SimpleNamespace(id="doc-mixed-indexed", filename="current.pdf", processing_status="indexed")
        mixed_failed = SimpleNamespace(id="doc-mixed-failed", filename="stale.pdf", processing_status="failed")
        controls = [
            control("A.5.1", "Supported", [indexed]),
            control("A.5.2", "Supported", [uploaded]),
            control("A.5.3", "Supported", [failed]),
            control("A.5.4", "Supported", [mixed_indexed, mixed_failed]),
            control("A.5.5", "Supported", []),
        ]

        items = build_gap_items(controls, [])
        by_id = {item["id"]: item for item in items}

        self.assertNotIn("A.5.1", by_id)
        self.assertEqual(by_id["A.5.2"]["status"], "Supported")
        self.assertFalse(by_id["A.5.2"]["missing_evidence"])
        self.assertTrue(by_id["A.5.2"]["missing_indexed_evidence"])
        self.assertEqual(by_id["A.5.2"]["evidence"][0]["processing_status"], "uploaded")
        self.assertEqual(by_id["A.5.3"]["evidence"][0]["processing_status"], "failed")
        self.assertFalse(by_id["A.5.4"]["missing_indexed_evidence"])
        self.assertEqual(by_id["A.5.4"]["indexed_evidence_count"], 1)
        self.assertEqual(by_id["A.5.4"]["unindexed_evidence_count"], 1)
        self.assertTrue(by_id["A.5.5"]["missing_evidence"])
        self.assertTrue(by_id["A.5.5"]["missing_indexed_evidence"])
        self.assertEqual(gap_summary(items), {
            "controls_with_gaps": 4,
            "assessment_gaps": 0,
            "missing_evidence": 1,
            "missing_indexed_evidence": 3,
            "unindexed_evidence": 3,
            "unresolved_findings": 0,
        })

    def test_ai_analysis_abstains_without_evidence(self):
        answer = generate_gap_analysis({"id": "A.5.1", "title": "Policy", "description": "Summary", "status": "Gap Identified", "rationale": ""}, [])
        self.assertEqual(answer, INSUFFICIENT_EVIDENCE_MESSAGE)
        self.assertIn("sufficient evidence", answer.lower())

    def test_gap_finding_uses_existing_findings_api_and_links_control_evidence(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                control_row = ComplianceControl(
                    id="A.5.1", title="Policies", category="Organizational",
                    description="Maintain policies.", framework="ISO/IEC 27001", framework_version="2022",
                )
                evidence = Document(
                    id="doc-1", filename="policy.pdf", stored_filename="policy-stored.pdf",
                    processing_status="indexed", extracted_text_length=100,
                )
                db.add_all([control_row, evidence])
                db.commit()

                created = create_finding(FindingCreate(
                    title="Evidence gap follow-up", description="Review the linked evidence.",
                    control_id="A.5.1", severity="Medium", evidence_ids=["doc-1"],
                ), db)

                self.assertEqual(created["control"]["id"], "A.5.1")
                self.assertEqual([item["id"] for item in created["evidence"]], ["doc-1"])
                self.assertEqual(created["status"], "Open")
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
