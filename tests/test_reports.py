from datetime import datetime, timezone
from io import BytesIO
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.database import Base
from app.database.models import ComplianceControl, ControlAssessment, Document, Finding, FindingProgress
from app.routes.reports import ReportPdfRequest, export_report_pdf, get_report
from app.services import report_service
from app.services.report_service import (
    REPORT_SUMMARY_MAX_COMPLETION_TOKENS,
    build_report_data,
    generate_executive_summary,
)


class ReportExecutiveSummaryTests(unittest.TestCase):
    def setUp(self):
        report_service._SUMMARY_CACHE = None
        self.report = {
            "framework": "ISO/IEC 27001:2022",
            "overview": {"total_controls": 1, "supported": 1},
            "evidence_coverage": {"coverage_percent": 100, "missing_controls": []},
            "gaps_summary": {"total": 0},
            "findings_summary": {"total": 0},
            "gaps": [],
        }

    @staticmethod
    def fake_groq(create):
        return SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        ))

    def test_provider_failure_logs_safe_diagnostics_and_preserves_generic_error(self):
        error = RuntimeError("provider rejected request")
        error.status_code = 503
        error.body = {"error": {"message": "provider unavailable", "code": "service_unavailable", "type": "server_error"}}
        fake = self.fake_groq(Mock(side_effect=error))

        with patch.object(report_service, "GROQ_API_KEY", "test-secret"), \
             patch.dict(sys.modules, {"groq": fake}), \
             self.assertLogs("app.services.report_service", level="ERROR") as captured:
            with self.assertRaisesRegex(RuntimeError, "could not generate"):
                generate_executive_summary(self.report)

        logs = "\n".join(captured.output)
        self.assertIn("exception_type=RuntimeError", logs)
        self.assertIn("http_status=503", logs)
        self.assertIn("provider_code=service_unavailable", logs)
        self.assertIn("checkpoint=generation_failed", logs)
        self.assertNotIn("test-secret", logs)
        self.assertNotIn("ISO/IEC 27001:2022", logs)
        self.assertNotIn("provider unavailable", logs)

    def test_length_terminated_response_is_failed_and_not_cached(self):
        completion = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="length", message=SimpleNamespace(content=None),
        )], usage=SimpleNamespace(prompt_tokens=100, completion_tokens=REPORT_SUMMARY_MAX_COMPLETION_TOKENS,
                                  total_tokens=100 + REPORT_SUMMARY_MAX_COMPLETION_TOKENS))
        create = Mock(return_value=completion)
        fake = self.fake_groq(create)

        with patch.object(report_service, "GROQ_API_KEY", "test-secret"), \
             patch.dict(sys.modules, {"groq": fake}), \
             self.assertLogs("app.services.report_service", level="WARNING") as captured:
            with self.assertRaisesRegex(RuntimeError, "could not generate"):
                generate_executive_summary(self.report)

        request = create.call_args.kwargs
        self.assertEqual(request["max_completion_tokens"], REPORT_SUMMARY_MAX_COMPLETION_TOKENS)
        self.assertFalse(request["include_reasoning"])
        self.assertIsNone(report_service._SUMMARY_CACHE)
        logs = "\n".join(captured.output)
        self.assertIn("finish_reason=length", logs)
        self.assertIn("content_present=False", logs)
        self.assertIn("checkpoint=generation_failed", logs)

    def test_successful_response_is_extracted_and_logs_only_response_metadata(self):
        completion = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(content="  AI summary for human review.  "),
        )], usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120))
        create = Mock(return_value=completion)
        fake = self.fake_groq(create)

        with patch.object(report_service, "GROQ_API_KEY", "test-secret"), \
             patch.dict(sys.modules, {"groq": fake}), \
             self.assertLogs("app.services.report_service", level="INFO") as captured:
            summary = generate_executive_summary(self.report)

        self.assertEqual(summary, "AI summary for human review.")
        log = "\n".join(captured.output)
        self.assertIn("finish_reason=stop", log)
        self.assertIn("content_present=True", log)
        self.assertIn("prompt_tokens=100", log)
        self.assertIn("completion_tokens=20", log)
        self.assertIn("total_tokens=120", log)
        request = create.call_args.kwargs
        self.assertEqual(request["max_completion_tokens"], REPORT_SUMMARY_MAX_COMPLETION_TOKENS)
        self.assertFalse(request["include_reasoning"])


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def add_control(self, control_id: str, *, status: str | None = None, evidence: bool = False,
                    evidence_statuses: tuple[str, ...] = ()) -> ComplianceControl:
        item = ComplianceControl(id=control_id, title=f"Control {control_id}", category="Organizational",
                                 description="Persisted control description", framework="ISO/IEC 27001",
                                 framework_version="2022")
        if status:
            item.assessment = ControlAssessment(control_id=control_id, status=status, rationale="reviewed",
                                                reviewer_notes="", last_assessed_at=datetime.now(timezone.utc))
        statuses = evidence_statuses or (("indexed",) if evidence else ())
        for index, processing_status in enumerate(statuses):
            item.evidence_documents.append(Document(id=f"doc-{control_id}-{index}", filename=f"policy-{index}.pdf",
                stored_filename=f"stored-{control_id}-{index}.pdf", processing_status=processing_status,
                extracted_text_length=40))
        self.db.add(item)
        self.db.commit()
        return item

    def test_metrics_match_persisted_controls_evidence_findings_and_gap_analysis(self):
        gap_control = self.add_control("A.5.1", status="Gap Identified")
        self.add_control("A.5.2", evidence=True)
        finding = Finding(finding_id="ARK-FND-REPORT-1", title="Review policy", description="Stored description",
                          control_id=gap_control.id, severity="High", status="Open",
                          remediation_plan="Update policy", assigned_owner="Reviewer")
        finding.progress_updates.append(FindingProgress(note="Owner assigned"))
        self.db.add(finding)
        self.db.commit()

        report = build_report_data(self.db)
        self.assertEqual(report["overview"], {
            "total_controls": 2, "supported": 0, "partially_supported": 0,
            "gap_identified": 1, "not_assessed": 1,
        })
        self.assertEqual(report["evidence_coverage"]["controls_with_evidence"], 1)
        self.assertEqual(report["evidence_coverage"]["coverage_percent"], 50)
        self.assertEqual(report["evidence_coverage"]["linked_coverage_percent"], 50)
        self.assertEqual(report["evidence_coverage"]["controls_with_indexed_evidence"], 1)
        self.assertEqual([row["id"] for row in report["evidence_coverage"]["missing_controls"]], ["A.5.1"])
        self.assertEqual(report["findings_summary"]["open_total"], 1)
        self.assertEqual(report["findings"][0]["progress"], ["Owner assigned"])
        self.assertEqual(report["gaps_summary"]["assessment_gaps"], 1)
        self.assertEqual(report["gaps_summary"]["missing_evidence"], 1)
        response = export_report_pdf(ReportPdfRequest(report_data=report, executive_summary="AI observation for review."), self.db)
        text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(response.body)).pages)
        for value in ("2", "1", "50.0%", "A.5.1", "Gap Identified", "Review policy", "Owner assigned"):
            self.assertIn(value, text)

    def test_report_distinguishes_linked_indexed_and_unavailable_evidence(self):
        self.add_control("A.5.1", status="Supported", evidence_statuses=("indexed",))
        self.add_control("A.5.2", status="Supported", evidence_statuses=("uploaded",))
        self.add_control("A.5.3", status="Supported", evidence_statuses=("failed",))
        self.add_control("A.5.4", status="Supported", evidence_statuses=("indexed", "failed"))
        self.add_control("A.5.5", status="Supported")

        report = build_report_data(self.db)
        controls = {item["id"]: item for item in report["controls"]}
        gaps = {item["id"]: item for item in report["gaps"]}
        coverage = report["evidence_coverage"]

        self.assertEqual(coverage["controls_with_evidence"], 4)
        self.assertEqual(coverage["controls_without_evidence"], 1)
        self.assertEqual(coverage["linked_coverage_percent"], 80)
        self.assertEqual(coverage["controls_with_indexed_evidence"], 2)
        self.assertEqual(coverage["controls_without_indexed_evidence"], 3)
        self.assertEqual(coverage["coverage_percent"], 40)
        self.assertEqual(controls["A.5.2"]["status"], "Supported")
        self.assertEqual(controls["A.5.2"]["evidence"][0]["processing_status"], "uploaded")
        self.assertEqual(controls["A.5.3"]["evidence"][0]["processing_status"], "failed")
        self.assertEqual(controls["A.5.4"]["linked_evidence_count"], 2)
        self.assertEqual(controls["A.5.4"]["indexed_evidence_count"], 1)
        self.assertTrue(gaps["A.5.2"]["missing_indexed_evidence"])
        self.assertFalse(gaps["A.5.4"]["missing_indexed_evidence"])
        self.assertEqual(gaps["A.5.4"]["unindexed_evidence_count"], 1)
        self.assertTrue(gaps["A.5.5"]["missing_evidence"])

    def test_empty_sections_and_pdf_generation_are_readable_and_consistent(self):
        self.add_control("A.5.1", status="Supported", evidence=True)
        report = build_report_data(self.db)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["gaps"], [])
        self.assertEqual(report["evidence_coverage"]["missing_controls"], [])

        response = export_report_pdf(ReportPdfRequest(report_data=report, executive_summary=None), self.db)
        self.assertEqual(response.media_type, "application/pdf")
        pdf = PdfReader(BytesIO(response.body))
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        for expected in ("ArkSpace Compliance Report", "Compliance overview", "Control-wise assessment",
                         "Evidence coverage", "Identified gaps", "Findings and remediation", "Recommendations",
                         "No findings recorded"):
            self.assertIn(expected, text)
        self.assertIn(f"{report['overview']['total_controls']}", text)
        self.assertIn(f"{report['evidence_coverage']['coverage_percent']:.1f}%", text)

    def test_pdf_rejects_a_stale_or_modified_snapshot(self):
        self.add_control("A.5.1")
        report = build_report_data(self.db)
        report["overview"]["supported"] = 99
        with self.assertRaises(Exception) as caught:
            export_report_pdf(ReportPdfRequest(report_data=report), self.db)
        self.assertEqual(getattr(caught.exception, "status_code", None), 409)

    def test_groq_failure_keeps_persisted_report_available(self):
        self.add_control("A.5.1")
        with patch("app.routes.reports.generate_executive_summary", side_effect=RuntimeError("provider down")):
            result = get_report(self.db)
        self.assertEqual(result["summary_status"], "unavailable")
        self.assertIsNone(result["executive_summary"])
        self.assertEqual(result["overview"]["total_controls"], 1)
        self.assertIn("unavailable", result["summary_error"].lower())

    def test_successful_executive_summary_is_returned_with_ready_status(self):
        self.add_control("A.5.1")
        with patch("app.routes.reports.generate_executive_summary", return_value="AI summary for human review."):
            result = get_report(self.db)

        self.assertEqual(result["executive_summary"], "AI summary for human review.")
        self.assertEqual(result["summary_status"], "ready")
        self.assertIsNone(result["summary_error"])
        self.assertEqual(result["overview"]["total_controls"], 1)


if __name__ == "__main__":
    unittest.main()
