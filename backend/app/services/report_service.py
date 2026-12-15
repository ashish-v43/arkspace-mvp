from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import textwrap
from typing import Any

from sqlalchemy.orm import Session, selectinload

from app.config import GROQ_API_KEY, GROQ_MODEL
from app.database.models import ComplianceControl, Finding
from app.services.gap_analysis_service import build_gap_items, gap_summary

_SUMMARY_CACHE: tuple[str, str] | None = None
REPORT_SUMMARY_MAX_COMPLETION_TOKENS = 1024
logger = logging.getLogger(__name__)


def _summary_log(level: int, checkpoint: str, **metadata: Any) -> None:
    """Write diagnostics to stderr at WARNING or above so Uvicorn shows them by default."""
    details = " ".join(f"{key}={value}" for key, value in metadata.items())
    logger.log(level, "report_summary checkpoint=%s%s", checkpoint, f" {details}" if details else "")


def _exception_metadata(error: Exception) -> dict[str, Any]:
    status_code = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    provider_error = body.get("error", body) if isinstance(body, dict) else None
    code = provider_error.get("code") if isinstance(provider_error, dict) else None
    message = provider_error.get("message") if isinstance(provider_error, dict) else None
    safe_message = str(message or getattr(error, "message", "") or type(error).__name__)
    if GROQ_API_KEY:
        safe_message = safe_message.replace(GROQ_API_KEY, "[redacted]")
    return {"exception_type": type(error).__name__, "http_status": status_code,
            "provider_code": code, "message": safe_message[:300]}


def _control_sort(control: ComplianceControl) -> tuple:
    return (control.id.split(".")[0], *(int(part) for part in control.id.split(".")[1:]))


def build_report_data(db: Session) -> dict[str, Any]:
    controls = db.query(ComplianceControl).options(
        selectinload(ComplianceControl.assessment),
        selectinload(ComplianceControl.evidence_documents),
    ).all()
    controls.sort(key=_control_sort)
    findings = db.query(Finding).options(
        selectinload(Finding.control), selectinload(Finding.progress_updates),
    ).order_by(Finding.created_at.desc()).all()
    control_rows = [{
        "id": control.id,
        "title": control.title,
        "category": control.category,
        "status": control.assessment.status if control.assessment else "Not Assessed",
        "linked_evidence_count": len(control.evidence_documents),
        "indexed_evidence_count": sum(document.processing_status == "indexed" for document in control.evidence_documents),
        "evidence": [{
            "id": document.id,
            "filename": document.filename,
            "processing_status": document.processing_status,
        } for document in control.evidence_documents],
        # Keep the prior field as a linked-document count for existing report consumers.
        "evidence_count": len(control.evidence_documents),
    } for control in controls]
    statuses = ("Supported", "Partially Supported", "Gap Identified", "Not Assessed")
    counts = {status: sum(row["status"] == status for row in control_rows) for status in statuses}
    total = len(control_rows)
    missing = [row for row in control_rows if row["linked_evidence_count"] == 0]
    without_indexed = [row for row in control_rows if row["indexed_evidence_count"] == 0]
    finding_rows = [{
        "finding_id": item.finding_id,
        "title": item.title,
        "control_id": item.control_id,
        "severity": item.severity,
        "status": item.status,
        "assigned_owner": item.assigned_owner,
        "remediation_plan": item.remediation_plan,
        "progress": [update.note for update in item.progress_updates],
    } for item in findings]
    finding_counts = {status: sum(item["status"] == status for item in finding_rows)
                      for status in ("Open", "In Progress", "Resolved")}
    gaps = build_gap_items(controls, findings)
    for gap in gaps:
        assessed_at = gap.get("last_assessed_at")
        if assessed_at is not None:
            gap["last_assessed_at"] = assessed_at.isoformat()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "framework": "ISO/IEC 27001:2022",
        "overview": {
            "total_controls": total,
            "supported": counts["Supported"],
            "partially_supported": counts["Partially Supported"],
            "gap_identified": counts["Gap Identified"],
            "not_assessed": counts["Not Assessed"],
        },
        "evidence_coverage": {
            "controls_with_evidence": total - len(missing),
            "controls_without_evidence": len(missing),
            "linked_coverage_percent": round((total - len(missing)) / total * 100, 1) if total else 0,
            "controls_with_indexed_evidence": total - len(without_indexed),
            "controls_without_indexed_evidence": len(without_indexed),
            "coverage_percent": round((total - len(without_indexed)) / total * 100, 1) if total else 0,
            "missing_controls": missing,
            "controls_without_indexed_evidence_list": without_indexed,
        },
        "controls": control_rows,
        "gaps_summary": gap_summary(gaps),
        "gaps": gaps,
        "findings_summary": {
            **finding_counts,
            "open_total": finding_counts["Open"] + finding_counts["In Progress"],
            "total": len(finding_rows),
        },
        "findings": finding_rows,
        "recommendations": _recommendations(missing, without_indexed, counts, finding_rows),
    }


def _recommendations(missing: list[dict], without_indexed: list[dict], counts: dict[str, int], findings: list[dict]) -> list[str]:
    recommendations = []
    if missing:
        recommendations.append(f"Attach evidence to the {len(missing)} control(s) currently without linked evidence.")
    linked_but_unindexed = sum(row["linked_evidence_count"] > 0 for row in without_indexed)
    if linked_but_unindexed:
        recommendations.append(f"Index or replace linked evidence for the {linked_but_unindexed} control(s) without usable indexed evidence.")
    assessment_gaps = counts["Partially Supported"] + counts["Gap Identified"]
    if assessment_gaps:
        recommendations.append(f"Review the {assessment_gaps} partially supported or gap identified assessment(s) and assign follow-up actions.")
    without_plan = sum(not item["remediation_plan"].strip() for item in findings if item["status"] != "Resolved")
    if without_plan:
        recommendations.append(f"Add remediation plans to the {without_plan} unresolved finding(s) that do not yet have one.")
    if not recommendations:
        recommendations.append("No evidence, assessment, or remediation follow-up items were identified in the current persisted records.")
    return recommendations


def generate_executive_summary(report_data: dict[str, Any]) -> str:
    global _SUMMARY_CACHE
    _summary_log(logging.WARNING, "generation_started")
    try:
        persisted = {
        "framework": report_data["framework"],
        "overview": report_data["overview"],
        "evidence_coverage": {key: value for key, value in report_data["evidence_coverage"].items()
                              if key not in {"missing_controls", "controls_without_indexed_evidence_list"}},
        "gaps_summary": report_data["gaps_summary"],
        "findings_summary": report_data["findings_summary"],
        "gaps": [{"id": gap["id"], "status": gap["status"],
                  "missing_evidence": gap["missing_evidence"],
                  "missing_indexed_evidence": gap["missing_indexed_evidence"],
                  "unindexed_evidence_count": gap["unindexed_evidence_count"],
                  "assessment_gap": gap["assessment_gap"]}
                 for gap in report_data["gaps"]],
        }
        cache_key = json.dumps(persisted, sort_keys=True, ensure_ascii=False)
        if _SUMMARY_CACHE and _SUMMARY_CACHE[0] == cache_key:
            _summary_log(logging.WARNING, "cache_hit")
            return _SUMMARY_CACHE[1]
        _summary_log(logging.WARNING, "cache_miss")
        _summary_log(logging.WARNING, "configuration", api_key_present=bool(GROQ_API_KEY), model=GROQ_MODEL)
        if not GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is not configured.")
        _summary_log(logging.WARNING, "sdk_initialization_started")
        from groq import Groq
        client = Groq(api_key=GROQ_API_KEY)
        _summary_log(logging.WARNING, "sdk_initialized")
        _summary_log(logging.WARNING, "groq_request_started", model=GROQ_MODEL)
        response = client.chat.completions.create(
            model=GROQ_MODEL, temperature=0,
            max_completion_tokens=REPORT_SUMMARY_MAX_COMPLETION_TOKENS,
            include_reasoning=False,
            messages=[
                {"role": "system", "content": (
                    "Write a concise executive summary using only the supplied persisted ArkSpace data. Do not invent "
                    "values, controls, evidence, trends, or causes. State this is an AI-generated observation for "
                    "human review, not an audit conclusion or certification. If a section has no records, say so plainly."
                )},
                {"role": "user", "content": json.dumps(persisted, ensure_ascii=False)},
            ],
        )
        choice = response.choices[0] if response.choices else None
        message = choice.message if choice else None
        content = getattr(message, "content", None)
        usage = getattr(response, "usage", None)
        _summary_log(logging.WARNING, "groq_response_received",
            finish_reason=getattr(choice, "finish_reason", None),
            content_present=bool(content and content.strip()),
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
        )
        if getattr(choice, "finish_reason", None) == "length":
            raise RuntimeError("Groq truncated the executive summary at the completion-token limit.")
        summary = (content or "").strip()
        if not summary:
            raise RuntimeError("Groq returned an empty executive summary.")
        _SUMMARY_CACHE = (cache_key, summary)
        _summary_log(logging.WARNING, "parsing_completed")
        return summary
    except Exception as error:
        _summary_log(logging.ERROR, "generation_failed", **_exception_metadata(error))
        raise RuntimeError("Groq could not generate the executive summary.") from error


def _safe(value: Any) -> str:
    return str(value or "").replace("\u2014", "-").replace("\u2013", "-").replace("\u2022", "-")


def render_report_pdf(data: dict[str, Any], executive_summary: str | None) -> bytes:
    """Create a dependency-free, paginated PDF using the built-in Helvetica fonts."""
    page_w, page_h = 612, 792
    margin, bottom = 48, 48
    pages: list[list[str]] = [[]]
    y = page_h - 52

    def add(command: str, height: float) -> None:
        nonlocal y
        if y - height < bottom:
            pages.append([])
            y = page_h - 52
        pages[-1].append(command)
        y -= height

    def text(value: Any, size: int = 9, indent: int = 0, bold: bool = False) -> None:
        nonlocal y
        content = _safe(value).encode("latin-1", errors="replace").decode("latin-1")
        width = max(20, int((page_w - 2 * margin - indent) / (size * .52)))
        for segment in textwrap.wrap(content, width=width, break_long_words=True) or [""]:
            escaped = segment.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\r", " ").replace("\n", " ")
            font = "F2" if bold else "F1"
            add(f"BT /{font} {size} Tf 0.18 0.23 0.29 rg 1 0 0 1 {margin+indent} {y:.1f} Tm ({escaped}) Tj ET", size + 5)

    def heading(title: str) -> None:
        nonlocal y
        y -= 5
        text(title, 12, bold=True)
        add(f"0.82 0.87 0.91 RG 0.6 w {margin} {y:.1f} m {page_w-margin} {y:.1f} l S", 7)

    def row(values: list[Any], header: bool = False) -> None:
        text("  |  ".join(_safe(value) for value in values), 8, bold=header)
        if header:
            add(f"0.85 0.88 0.91 RG 0.35 w {margin} {y+3:.1f} m {page_w-margin} {y+3:.1f} l S", 3)

    overview = data["overview"]
    text("ArkSpace Compliance Report", 21, bold=True)
    text(f"{data['framework']} | Generated {data['generated_at'][:10]}", 10)
    text("Assessment results reflect persisted ArkSpace records. AI-generated observations require human review. This report is not an audit conclusion or certification.", 8)

    heading("Compliance overview")
    row(["Total controls", "Supported", "Partially supported", "Gap identified", "Not assessed"], True)
    row([overview["total_controls"], overview["supported"], overview["partially_supported"], overview["gap_identified"], overview["not_assessed"]])

    heading("Executive summary - AI-generated")
    text(executive_summary or "AI summary unavailable. No provider summary was returned for this report.")

    heading("Control-wise assessment")
    row(["Control", "Category", "Assessment status", "Linked / indexed evidence"], True)
    for control in data["controls"]:
        row([f"{control['id']} - {control['title']}", control["category"], control["status"],
             f"{control['linked_evidence_count']} / {control['indexed_evidence_count']}"])
        for document in control["evidence"]:
            text(f"Evidence: {document['filename']} | {document['processing_status']}", 8, 8)
    if not data["controls"]:
        text("No controls recorded.")

    coverage = data["evidence_coverage"]
    heading("Evidence coverage")
    text(f"Linked evidence: {coverage['controls_with_evidence']} of {overview['total_controls']} controls ({coverage['linked_coverage_percent']}%).")
    text(f"Indexed evidence: {coverage['controls_with_indexed_evidence']} of {overview['total_controls']} controls ({coverage['coverage_percent']}%). {coverage['controls_without_indexed_evidence']} controls have no usable indexed evidence.")
    text("Controls missing linked evidence:", 9, bold=True)
    if coverage["missing_controls"]:
        for control in coverage["missing_controls"]:
            text(f"{control['id']} | {control['category']} | {control['status']}", 8, 8)
    else:
        text("None. All controls have linked evidence.", 8, 8)
    text("Controls without indexed evidence and linked document statuses:", 9, bold=True)
    if coverage["controls_without_indexed_evidence_list"]:
        for control in coverage["controls_without_indexed_evidence_list"]:
            statuses = ", ".join(f"{item['filename']} ({item['processing_status']})" for item in control["evidence"])
            text(f"{control['id']} | {statuses or 'No linked documents'}", 8, 8)
    else:
        text("None. Every control has at least one indexed evidence document.", 8, 8)

    heading("Identified gaps")
    if data["gaps"]:
        for gap in data["gaps"]:
            signals = []
            if gap["assessment_gap"]:
                signals.append("Assessment gap")
            if gap["missing_evidence"]:
                signals.append("No linked evidence")
            if gap["missing_indexed_evidence"] and not gap["missing_evidence"]:
                signals.append("Linked evidence not indexed")
            elif gap["unindexed_evidence_count"]:
                signals.append(f"{gap['unindexed_evidence_count']} linked document(s) not indexed")
            if gap["existing_findings"]:
                signals.append(f"{len(gap['existing_findings'])} unresolved finding(s)")
            text(f"{gap['id']} | {gap['status']} | {', '.join(signals)}", 8)
    else:
        text("No gap signals recorded.")

    summary = data["findings_summary"]
    heading("Findings and remediation")
    text(f"Open: {summary['open_total']} (including {summary['In Progress']} in progress) | Resolved: {summary['Resolved']} | Total: {summary['total']}")
    for item in data["findings"]:
        text(f"{item['finding_id']} | {item['title']} | {item['control_id']} | {item['severity']} / {item['status']}", 8, bold=True)
        text(f"Remediation: {item['remediation_plan'] or 'No remediation plan recorded'}", 8, 8)
        for progress in item["progress"]:
            text(f"Progress update: {progress}", 8, 8)
    if not data["findings"]:
        text("No findings recorded.")

    heading("Recommendations")
    for recommendation in data["recommendations"]:
        text(f"- {recommendation}", 9, 8)

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2*i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>".encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for page_index, commands in enumerate(pages, 1):
        page_obj = 4 + (page_index - 1) * 2
        stream_obj = page_obj + 1
        footer = (f"BT /F1 7 Tf 0.38 0.44 0.52 rg 1 0 0 1 {margin} 25 Tm "
                  f"(ArkSpace | Internal compliance decision support) Tj ET\n"
                  f"BT /F1 7 Tf 0.38 0.44 0.52 rg 1 0 0 1 {page_w-margin-35} 25 Tm (Page {page_index}) Tj ET")
        stream = ("\n".join(commands) + "\n" + footer).encode("latin-1", errors="replace")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] /Resources << /Font << /F1 3 0 R /F2 3 0 R >> >> /Contents {stream_obj} 0 R >>".encode("ascii"))
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream")

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode("ascii"))
    return bytes(pdf)
