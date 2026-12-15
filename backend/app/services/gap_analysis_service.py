from __future__ import annotations

from collections import defaultdict
from typing import Iterable


def build_gap_items(controls: Iterable, findings: Iterable) -> list[dict]:
    """Build a read-only gap view from persisted controls, links, and findings."""
    unresolved_by_control: dict[str, list[dict]] = defaultdict(list)
    for finding in findings:
        if finding.status != "Resolved":
            unresolved_by_control[finding.control_id].append({
                "finding_id": finding.finding_id,
                "title": finding.title,
                "severity": finding.severity,
                "status": finding.status,
                "assigned_owner": finding.assigned_owner,
                "due_date": finding.due_date.date().isoformat() if finding.due_date else None,
            })

    items = []
    for control in controls:
        assessment = control.assessment
        assessment_status = assessment.status if assessment else "Not Assessed"
        evidence = [
            {"id": document.id, "filename": document.filename,
             "processing_status": document.processing_status}
            for document in control.evidence_documents
        ]
        indexed_evidence_count = sum(item["processing_status"] == "indexed" for item in evidence)
        unindexed_evidence_count = len(evidence) - indexed_evidence_count
        existing_findings = unresolved_by_control.get(control.id, [])
        assessment_gap = assessment_status in {"Partially Supported", "Gap Identified"}
        missing_evidence = not evidence
        missing_indexed_evidence = indexed_evidence_count == 0
        if not (assessment_gap or missing_indexed_evidence or unindexed_evidence_count or existing_findings):
            continue
        items.append({
            "id": control.id,
            "title": control.title,
            "category": control.category,
            "description": control.description,
            "framework": control.framework,
            "framework_version": control.framework_version,
            "status": assessment_status,
            "rationale": assessment.rationale if assessment else "",
            "reviewer_notes": assessment.reviewer_notes if assessment else "",
            "last_assessed_at": assessment.last_assessed_at if assessment else None,
            "assessment_gap": assessment_gap,
            "missing_evidence": missing_evidence,
            "missing_indexed_evidence": missing_indexed_evidence,
            "linked_evidence_count": len(evidence),
            "indexed_evidence_count": indexed_evidence_count,
            "unindexed_evidence_count": unindexed_evidence_count,
            "evidence": evidence,
            "existing_findings": existing_findings,
        })
    items.sort(key=lambda item: (item["id"].split(".")[0], *(int(part) for part in item["id"].split(".")[1:])))
    return items


def gap_summary(items: list[dict]) -> dict[str, int]:
    return {
        "controls_with_gaps": len(items),
        "assessment_gaps": sum(item["assessment_gap"] for item in items),
        "missing_evidence": sum(item["missing_evidence"] for item in items),
        "missing_indexed_evidence": sum(item["missing_indexed_evidence"] for item in items),
        "unindexed_evidence": sum(item["unindexed_evidence_count"] > 0 for item in items),
        "unresolved_findings": sum(bool(item["existing_findings"]) for item in items),
    }
