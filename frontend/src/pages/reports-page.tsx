import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ArrowDownToLine, FileBarChart2, LoaderCircle, RefreshCw } from 'lucide-react'
import { Card, EmptyState, PageHeader, StatusNotice } from '@/components/shared/page'
import { MarkdownSummary } from '@/components/shared/markdown-summary'
import { Button } from '@/components/ui/button'
import { ApiError, downloadComplianceReport, getComplianceReport, type ComplianceReport } from '@/lib/api'
import { formatDateTime } from '@/lib/format'

const metrics = [
  { label: 'Total controls', key: 'total_controls' },
  { label: 'Supported', key: 'supported' },
  { label: 'Partially supported', key: 'partially_supported' },
  { label: 'Gap identified', key: 'gap_identified' },
  { label: 'Not assessed', key: 'not_assessed' },
] as const

export function ReportsPage() {
  const [report, setReport] = useState<ComplianceReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh() {
    setLoading(true)
    setError('')
    try {
      setReport(await getComplianceReport())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The compliance report could not be loaded.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void refresh() }, [])

  async function exportPdf() {
    if (!report) return
    setExporting(true)
    setError('')
    setNotice('')
    try {
      const blob = await downloadComplianceReport(report)
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `arkspace-compliance-report-${report.generated_at.slice(0, 10)}.pdf`
      anchor.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setNotice('PDF report downloaded.')
    } catch (reason) {
      setError(reason instanceof ApiError && reason.status === 409
        ? 'The persisted report data changed. Refresh the report and export again.'
        : reason instanceof Error ? reason.message : 'The PDF report could not be generated.')
    } finally {
      setExporting(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Reports & compliance dashboard"
        description="A live view of persisted assessments, linked evidence, identified gaps, and remediation activity."
        actions={<>
          <Button variant="secondary" onClick={() => void refresh()} disabled={loading}>
            <RefreshCw className="h-4 w-4" /> Refresh
          </Button>
          <Button onClick={() => void exportPdf()} disabled={!report || exporting}>
            {exporting ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <ArrowDownToLine className="h-4 w-4" />}
            {exporting ? 'Preparing PDF…' : 'Download PDF'}
          </Button>
        </>}
      />
      {error ? <StatusNotice tone="error">{error}</StatusNotice> : null}
      {notice ? <StatusNotice tone="success">{notice}</StatusNotice> : null}
      {report?.summary_status === 'unavailable' && report.summary_error ? <StatusNotice tone="info">{report.summary_error}</StatusNotice> : null}

      {loading && !report ? (
        <Card className="p-8 text-center text-sm text-slate-500">Loading persisted compliance data…</Card>
      ) : !report ? (
        <Card><EmptyState icon={FileBarChart2} title="Report data unavailable" description="Check the backend connection and refresh to try again." /></Card>
      ) : <>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <span>{report.framework} · Live persisted data</span>
          <span>Generated {formatDateTime(report.generated_at)}</span>
        </div>

        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" aria-label="Control assessment summary">
          {metrics.map(({ label, key }) => (
            <Metric key={key} label={label} value={report.overview[key]} />
          ))}
        </section>
        <section className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Evidence and findings summary">
          <Metric label="Indexed evidence coverage" value={`${report.evidence_coverage.coverage_percent}%`} detail={`${report.evidence_coverage.controls_with_indexed_evidence} of ${report.overview.total_controls} controls have evidence usable for retrieval`} />
          <Metric label="Linked evidence coverage" value={`${report.evidence_coverage.linked_coverage_percent}%`} detail={`${report.evidence_coverage.controls_with_evidence} of ${report.overview.total_controls} controls have linked documents`} />
          <Metric label="Open findings" value={report.findings_summary.open_total} detail={`${report.findings_summary.Open} open · ${report.findings_summary['In Progress']} in progress`} />
          <Metric label="Resolved findings" value={report.findings_summary.Resolved} detail={`${report.findings_summary.total} findings total`} />
        </section>

        <Card className="mt-5 overflow-hidden">
          <SectionHeading title="Executive summary" meta="AI-generated · for human review" />
          <div className="px-5 py-4 text-sm leading-6 text-slate-700">
            <MarkdownSummary content={report.executive_summary ?? 'AI summary unavailable. Review the persisted assessment results below.'} />
          </div>
          <p className="border-t border-slate-100 px-5 py-2.5 text-xs text-slate-500">Generated from persisted ArkSpace records. This is decision support, not an audit conclusion or certification.</p>
        </Card>

        <Card className="mt-5 overflow-hidden">
          <SectionHeading title="Control-wise assessment" meta={`${report.controls.length} controls`} />
          {report.controls.length ? <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500"><tr><Th>Control</Th><Th>Category</Th><Th>Assessment status</Th><Th className="text-right">Linked / indexed</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">{report.controls.map((control) => <tr key={control.id}>
              <td className="px-5 py-3"><span className="font-medium text-slate-900">{control.id}</span><span className="mt-0.5 block text-xs text-slate-500">{control.title}</span></td>
              <td className="px-5 py-3 text-slate-600">{control.category}</td>
              <td className="px-5 py-3"><StatusPill status={control.status} /></td>
              <td className="px-5 py-3 text-right tabular-nums text-slate-700"><span>{control.linked_evidence_count} / {control.indexed_evidence_count}</span>{control.evidence.length ? <ul className="mt-1 space-y-0.5 text-left text-xs text-slate-500">{control.evidence.map((item) => <li key={item.id}>{item.filename} · {item.processing_status}</li>)}</ul> : <span className="mt-1 block text-xs text-slate-400">No linked documents</span>}</td>
            </tr>)}</tbody>
          </table></div> : <EmptyInline text="No controls have been recorded." />}
        </Card>

        <div className="mt-5 grid gap-5 xl:grid-cols-2">
          <Card className="overflow-hidden">
            <SectionHeading title="Evidence coverage" meta={`${report.evidence_coverage.coverage_percent}% indexed`} />
            <div className="px-5 py-4">
              <div className="mb-2 flex justify-between text-sm"><span className="text-slate-600">Controls with linked documents</span><span className="font-semibold tabular-nums">{report.evidence_coverage.controls_with_evidence} / {report.overview.total_controls} · {report.evidence_coverage.linked_coverage_percent}%</span></div>
              <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-slate-400" style={{ width: `${report.evidence_coverage.linked_coverage_percent}%` }} /></div>
              <div className="mb-2 mt-4 flex justify-between text-sm"><span className="text-slate-600">Controls with indexed, usable evidence</span><span className="font-semibold tabular-nums">{report.evidence_coverage.controls_with_indexed_evidence} / {report.overview.total_controls} · {report.evidence_coverage.coverage_percent}%</span></div>
              <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-sky-700" style={{ width: `${report.evidence_coverage.coverage_percent}%` }} /></div>
              <h3 className="mt-5 text-sm font-semibold text-slate-800">Controls with no linked documents <span className="font-normal text-slate-500">({report.evidence_coverage.controls_without_evidence})</span></h3>
              {report.evidence_coverage.missing_controls.length ? <ul className="mt-2 divide-y divide-slate-100">{report.evidence_coverage.missing_controls.map((control) => <li key={control.id} className="flex justify-between gap-3 py-2 text-sm"><span className="text-slate-800">{control.id} <span className="text-slate-500">{control.title}</span></span><StatusPill status={control.status} /></li>)}</ul> : <EmptyInline text="Every control has at least one linked evidence document." />}
              <h3 className="mt-5 text-sm font-semibold text-slate-800">Controls with no indexed evidence <span className="font-normal text-slate-500">({report.evidence_coverage.controls_without_indexed_evidence})</span></h3>
              {report.evidence_coverage.controls_without_indexed_evidence_list.length ? <ul className="mt-2 divide-y divide-slate-100">{report.evidence_coverage.controls_without_indexed_evidence_list.map((control) => <li key={control.id} className="py-2 text-sm"><div className="flex justify-between gap-3"><span className="text-slate-800">{control.id} <span className="text-slate-500">{control.title}</span></span><StatusPill status={control.status} /></div><p className="mt-1 text-xs text-slate-500">{control.evidence.length ? control.evidence.map((item) => `${item.filename} · ${item.processing_status}`).join(' | ') : 'No documents linked'}</p></li>)}</ul> : <EmptyInline text="Every control has at least one indexed evidence document." />}
            </div>
          </Card>

          <Card className="overflow-hidden">
            <SectionHeading title="Identified gaps" meta={`${report.gaps_summary.controls_with_gaps} controls`} />
            <div className="px-5 py-3 text-xs text-slate-500">{report.gaps_summary.assessment_gaps} assessment gaps · {report.gaps_summary.missing_evidence} with no linked evidence · {report.gaps_summary.missing_indexed_evidence} with no indexed evidence · {report.gaps_summary.unindexed_evidence} with some unindexed linked files · {report.gaps_summary.unresolved_findings} with unresolved findings</div>
            {report.gaps.length ? <ul className="divide-y divide-slate-100">{report.gaps.map((gap) => <li key={gap.id} className="px-5 py-3">
              <div className="flex flex-wrap items-center gap-2"><span className="text-sm font-semibold text-slate-900">{gap.id}</span><StatusPill status={gap.status} />{gap.missing_evidence ? <span className="text-xs text-amber-700">No linked evidence</span> : null}{gap.missing_indexed_evidence && !gap.missing_evidence ? <span className="text-xs text-amber-700">Linked evidence not indexed</span> : null}{gap.unindexed_evidence_count > 0 && !gap.missing_indexed_evidence ? <span className="text-xs text-slate-600">Some linked evidence not indexed</span> : null}</div>
              <p className="mt-1 text-xs text-slate-600">{gap.title}</p>
              {gap.evidence.length ? <p className="mt-1 text-xs text-slate-500">{gap.evidence.map((item) => `${item.filename} · ${item.processing_status}`).join(' | ')}</p> : null}
              {gap.existing_findings.length ? <p className="mt-1 text-xs text-slate-500">{gap.existing_findings.length} unresolved finding{gap.existing_findings.length === 1 ? '' : 's'} linked</p> : null}
            </li>)}</ul> : <EmptyInline text="No assessment gaps, missing evidence, or unresolved findings are recorded." />}
          </Card>
        </div>

        <Card className="mt-5 overflow-hidden">
          <SectionHeading title="Findings & remediation" meta={`${report.findings_summary.total} total`} />
          {report.findings.length ? <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500"><tr><Th>Finding</Th><Th>Control</Th><Th>Status</Th><Th>Owner</Th><Th>Remediation progress</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">{report.findings.map((finding) => <tr key={finding.finding_id}>
              <td className="px-5 py-3"><span className="font-medium text-slate-900">{finding.finding_id}</span><span className="mt-0.5 block text-xs text-slate-500">{finding.title}</span></td>
              <td className="px-5 py-3 text-slate-600">{finding.control_id}</td><td className="px-5 py-3"><FindingStatusPill status={finding.status} /></td>
              <td className="px-5 py-3 text-slate-600">{finding.assigned_owner || 'Unassigned'}</td>
              <td className="max-w-sm px-5 py-3 text-xs leading-5 text-slate-600">{finding.remediation_plan || 'No remediation plan recorded'}{finding.progress.length ? <ul className="mt-1 space-y-0.5 text-slate-500">{finding.progress.map((note, index) => <li key={`${finding.finding_id}-${index}`}>Update: {note}</li>)}</ul> : null}</td>
            </tr>)}</tbody>
          </table></div> : <EmptyInline text="No findings or remediation records are available." />}
        </Card>

        <Card className="mt-5 overflow-hidden">
          <SectionHeading title="Recommendations" meta="Based on persisted report data" />
          <ul className="space-y-2 px-5 py-4">{report.recommendations.map((recommendation, index) => <li key={index} className="flex gap-2 text-sm leading-5 text-slate-700"><span className="text-sky-700">•</span>{recommendation}</li>)}</ul>
        </Card>
      </>}
    </>
  )
}

function Metric({ label, value, detail }: { label: string; value: string | number; detail?: string }) {
  return <Card className="p-4"><p className="text-sm text-slate-600">{label}</p><p className="mt-2 text-2xl font-semibold tabular-nums tracking-tight text-slate-950">{value}</p>{detail ? <p className="mt-1 text-xs leading-4 text-slate-500">{detail}</p> : null}</Card>
}

function SectionHeading({ title, meta }: { title: string; meta?: string }) {
  return <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5"><h2 className="text-sm font-semibold text-slate-900">{title}</h2>{meta ? <span className="text-xs text-slate-500">{meta}</span> : null}</div>
}

function Th({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <th className={`px-5 py-2.5 font-medium ${className}`}>{children}</th>
}

function EmptyInline({ text }: { text: string }) { return <p className="px-5 py-4 text-sm text-slate-500">{text}</p> }

function StatusPill({ status }: { status: string }) {
  const style = status === 'Supported' ? 'bg-emerald-50 text-emerald-700' : status === 'Partially Supported' ? 'bg-amber-50 text-amber-800' : status === 'Gap Identified' ? 'bg-rose-50 text-rose-700' : 'bg-slate-100 text-slate-600'
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${style}`}>{status}</span>
}

function FindingStatusPill({ status }: { status: string }) {
  const style = status === 'Resolved' ? 'bg-emerald-50 text-emerald-700' : status === 'In Progress' ? 'bg-sky-50 text-sky-700' : 'bg-amber-50 text-amber-800'
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${style}`}>{status}</span>
}
