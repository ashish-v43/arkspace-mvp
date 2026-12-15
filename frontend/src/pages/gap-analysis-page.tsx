import { useEffect, useMemo, useState } from 'react'
import { AlertCircle, Bot, ClipboardPlus, FileSearch, LoaderCircle, Search } from 'lucide-react'
import {
  analyzeControlGap, createFinding, getGapAnalysis,
  type FindingSeverity, type GapAiAnalysis, type GapControl, type GapAnalysisResult,
} from '@/lib/api'

type Filter = 'All signals' | 'Assessment gaps' | 'No linked evidence' | 'No indexed evidence' | 'Unindexed linked evidence' | 'Existing remediation'
const field = 'mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800'

export function GapAnalysisPage() {
  const [result, setResult] = useState<GapAnalysisResult | null>(null)
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('All categories')
  const [filter, setFilter] = useState<Filter>('All signals')
  const [loading, setLoading] = useState(true)
  const [analysisBusy, setAnalysisBusy] = useState('')
  const [analyses, setAnalyses] = useState<Record<string, GapAiAnalysis>>({})
  const [findingControl, setFindingControl] = useState<GapControl | null>(null)
  const [savingFinding, setSavingFinding] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh() {
    setResult(await getGapAnalysis())
  }

  useEffect(() => {
    refresh().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load gap analysis.'))
      .finally(() => setLoading(false))
  }, [])

  const categories = useMemo(() => [...new Set(result?.items.map((item) => item.category) ?? [])].sort(), [result])
  const filtered = useMemo(() => (result?.items ?? []).filter((item) => {
    const matchesSearch = `${item.id} ${item.title} ${item.rationale} ${item.existing_findings.map((f) => f.title).join(' ')}`.toLowerCase().includes(search.toLowerCase())
    const matchesCategory = category === 'All categories' || item.category === category
    const matchesFilter = filter === 'All signals' ||
      (filter === 'Assessment gaps' && item.assessment_gap) ||
      (filter === 'No linked evidence' && item.missing_evidence) ||
      (filter === 'No indexed evidence' && item.missing_indexed_evidence) ||
      (filter === 'Unindexed linked evidence' && item.unindexed_evidence_count > 0) ||
      (filter === 'Existing remediation' && item.existing_findings.length > 0)
    return matchesSearch && matchesCategory && matchesFilter
  }), [result, search, category, filter])

  async function runAnalysis(controlId: string) {
    setAnalysisBusy(controlId); setError(''); setNotice('')
    try {
      const analysis = await analyzeControlGap(controlId)
      setAnalyses((current) => ({ ...current, [controlId]: analysis }))
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not analyze this control.') }
    finally { setAnalysisBusy('') }
  }

  async function submitFinding(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!findingControl) return
    const form = new FormData(event.currentTarget)
    setSavingFinding(true); setError(''); setNotice('')
    try {
      await createFinding({
        title: String(form.get('title') ?? ''),
        description: String(form.get('description') ?? ''),
        control_id: findingControl.id,
        severity: form.get('severity') as FindingSeverity,
        assigned_owner: '', due_date: null,
        remediation_plan: String(form.get('remediation_plan') ?? ''),
        evidence_ids: findingControl.evidence.map((item) => item.id),
        ...(findingControl.assessment_gap ? { assessment_status: findingControl.status } : {}),
      })
      setFindingControl(null)
      await refresh()
      setNotice(`Finding created for ${findingControl.id}. It is now listed under Existing remediation.`)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not create finding.') }
    finally { setSavingFinding(false) }
  }

  if (loading) return <p className="py-12 text-center text-sm text-slate-500">Loading compliance gap analysis…</p>
  if (!result && error) return <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{error}</div>
  const summary = result?.summary

  return <div className="space-y-6">
    <header>
      <h1 className="text-2xl font-semibold text-slate-900">Compliance Gap Analysis</h1>
      <p className="mt-1 text-sm text-slate-600">A live view of assessment gaps, control evidence links, and unresolved remediation for the ISO/IEC 27001:2022 demonstration.</p>
      <p className="mt-1 text-xs text-slate-500">AI analysis is evidence-based decision support for human review. It is not an audit conclusion or certification.</p>
    </header>

    {summary && <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Gap analysis summary">
      {([
        ['Controls needing attention', summary.controls_with_gaps],
        ['Assessment gaps', summary.assessment_gaps],
        ['Without linked evidence', summary.missing_evidence],
        ['Without indexed evidence', summary.missing_indexed_evidence],
        ['With unindexed linked files', summary.unindexed_evidence],
        ['With unresolved findings', summary.unresolved_findings],
      ] as const).map(([label, value]) => <div key={label} className="rounded-lg border border-slate-200 bg-white p-4"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-2xl font-semibold text-slate-900">{value}</p></div>)}
    </section>}

    {(error || notice) && <p role={error ? 'alert' : 'status'} className={`rounded-md px-3 py-2 text-sm ${error ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'}`}>{error || notice}</p>}

    <section className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <div className="grid gap-3 border-b border-slate-100 p-4 md:grid-cols-[minmax(220px,1fr)_200px_220px]">
        <label className="relative block"><span className="sr-only">Search controls and findings</span><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"/><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search controls and findings…" className="w-full rounded-md border border-slate-300 py-2 pl-9 pr-3 text-sm"/></label>
        <select aria-label="Filter category" value={category} onChange={(event) => setCategory(event.target.value)} className="rounded-md border border-slate-300 px-3 py-2 text-sm"><option>All categories</option>{categories.map((item) => <option key={item}>{item}</option>)}</select>
        <select aria-label="Filter gap signal" value={filter} onChange={(event) => setFilter(event.target.value as Filter)} className="rounded-md border border-slate-300 px-3 py-2 text-sm">{(['All signals', 'Assessment gaps', 'No linked evidence', 'No indexed evidence', 'Unindexed linked evidence', 'Existing remediation'] as Filter[]).map((item) => <option key={item}>{item}</option>)}</select>
      </div>
      <div className="divide-y divide-slate-100">
        {filtered.map((control) => <article key={control.id} className="space-y-4 p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><p className="text-xs font-medium uppercase tracking-wide text-blue-700">{control.id} · {control.category}</p><h2 className="mt-1 text-lg font-semibold text-slate-900">{control.title}</h2><p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">{control.description}</p></div>
            <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${control.status === 'Gap Identified' ? 'bg-rose-50 text-rose-700' : control.status === 'Partially Supported' ? 'bg-amber-50 text-amber-800' : 'bg-slate-100 text-slate-700'}`}>{control.status}</span>
          </div>

          <div className="grid gap-3 lg:grid-cols-3">
            <Signal title="Assessment gap" active={control.assessment_gap} detail={control.assessment_gap ? `${control.status}${control.rationale ? ` · ${control.rationale}` : ' · No assessment rationale recorded.'}` : `Assessment status: ${control.status}.`}/>
            <Signal title="Evidence availability" active={control.missing_indexed_evidence || control.unindexed_evidence_count > 0} detail={control.missing_evidence ? 'No documents are linked to this control.' : control.missing_indexed_evidence ? `${control.linked_evidence_count} linked document${control.linked_evidence_count === 1 ? '' : 's'}, but none are indexed and usable for retrieval.` : control.unindexed_evidence_count ? `${control.indexed_evidence_count} of ${control.linked_evidence_count} linked documents are indexed; others are not currently usable for retrieval.` : `${control.linked_evidence_count} linked documents; all are indexed and available for retrieval.`}>
              {control.evidence.length > 0 && <ul className="mt-2 space-y-1">{control.evidence.map((doc) => <li key={doc.id} className="truncate text-xs text-slate-600"><FileSearch className="mr-1 inline h-3.5 w-3.5"/>{doc.filename} · {doc.processing_status}</li>)}</ul>}
            </Signal>
            <Signal title="Existing remediation" active={control.existing_findings.length > 0} detail={control.existing_findings.length ? `${control.existing_findings.length} unresolved finding${control.existing_findings.length === 1 ? '' : 's'}.` : 'No unresolved finding is linked to this control.'}>
              {control.existing_findings.length > 0 && <ul className="mt-2 space-y-1">{control.existing_findings.map((finding) => <li key={finding.finding_id} className="text-xs text-slate-700"><span className="font-medium">{finding.finding_id}</span> · {finding.title} · {finding.status} ({finding.severity})</li>)}</ul>}
            </Signal>
          </div>

          <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-3">
            <button type="button" disabled={analysisBusy === control.id} onClick={() => void runAnalysis(control.id)} className="inline-flex items-center gap-2 rounded-md bg-blue-700 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">{analysisBusy === control.id ? <LoaderCircle className="h-4 w-4 animate-spin"/> : <Bot className="h-4 w-4"/>}{analysisBusy === control.id ? 'Analyzing…' : 'Analyze with AI'}</button>
            <button type="button" disabled={control.existing_findings.length > 0} onClick={() => setFindingControl(control)} title={control.existing_findings.length ? 'An unresolved finding already exists for this control.' : undefined} className="inline-flex items-center gap-2 rounded-md border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"><ClipboardPlus className="h-4 w-4"/>{control.existing_findings.length ? 'Finding already exists' : 'Create finding'}</button>
          </div>
          {analyses[control.id] && <div className={`rounded-md border p-4 ${analyses[control.id].abstained ? 'border-amber-200 bg-amber-50' : 'border-blue-100 bg-blue-50/60'}`}>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Bot className="h-4 w-4"/>AI analysis · human review required</h3>
            <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-700">{analyses[control.id].analysis}</p>
            {analyses[control.id].citations.length > 0 && <div className="mt-3 border-t border-blue-100 pt-2"><p className="text-xs font-medium text-slate-600">Retrieved source citations</p><ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">{analyses[control.id].citations.map((citation) => <li key={`${citation.chunk_id}:${citation.page}`} className="text-xs text-blue-800">{citation.filename} · page {citation.page}</li>)}</ul></div>}
            {analyses[control.id].abstained && <p className="mt-2 flex items-center gap-1 text-xs font-medium text-amber-800"><AlertCircle className="h-3.5 w-3.5"/>Add and index relevant evidence before relying on an analysis.</p>}
          </div>}
        </article>)}
        {filtered.length === 0 && <div className="p-10 text-center"><FileSearch className="mx-auto h-8 w-8 text-slate-300"/><p className="mt-2 text-sm font-medium text-slate-700">No controls match these filters</p><p className="mt-1 text-xs text-slate-500">Adjust the search or signal filters to review the current persisted gap data.</p></div>}
      </div>
    </section>

    {findingControl && <div role="presentation" className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget && !savingFinding) setFindingControl(null) }}>
      <section role="dialog" aria-modal="true" aria-labelledby="new-finding-title" className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-lg bg-white p-5 shadow-xl">
        <h2 id="new-finding-title" className="text-lg font-semibold text-slate-900">Create finding · {findingControl.id}</h2>
        <p className="mt-1 text-sm text-slate-500">This creates one persisted item through Findings &amp; Remediation. Review the wording before saving.</p>
        <form onSubmit={(event) => void submitFinding(event)} className="mt-4 space-y-3">
          <label className="block text-sm font-medium">Title<input name="title" required maxLength={200} defaultValue={`Evidence or assessment gap for ${findingControl.id}`} className={field}/></label>
          <label className="block text-sm font-medium">Description<textarea name="description" required maxLength={4000} rows={3} defaultValue={findingControl.assessment_gap ? `${findingControl.status} assessment for ${findingControl.id}: ${findingControl.rationale || 'No assessment rationale is recorded.'}` : `No evidence documents are linked to control ${findingControl.id}. Confirm applicable evidence and link it to this control.`} className={field}/></label>
          <label className="block text-sm font-medium">Severity<select name="severity" defaultValue="Medium" className={field}>{(['Critical', 'High', 'Medium', 'Low'] as FindingSeverity[]).map((value) => <option key={value}>{value}</option>)}</select></label>
          <label className="block text-sm font-medium">Remediation plan<textarea name="remediation_plan" maxLength={4000} rows={3} defaultValue="Review the control evidence, document the required actions, and update the assessment after human review." className={field}/></label>
          <p className="text-xs text-slate-500">{findingControl.evidence.length ? `${findingControl.evidence.length} currently linked document(s) will be attached to the finding.` : 'No evidence documents will be attached.'}</p>
          <div className="flex gap-2"><button disabled={savingFinding} className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{savingFinding ? 'Saving…' : 'Create finding'}</button><button type="button" disabled={savingFinding} onClick={() => setFindingControl(null)} className="rounded-md border px-4 py-2 text-sm">Cancel</button></div>
        </form>
      </section>
    </div>}
  </div>
}

function Signal({ title, active, detail, children }: { title: string; active: boolean; detail: string; children?: React.ReactNode }) {
  return <section className={`rounded-md border p-3 ${active ? 'border-amber-200 bg-amber-50/60' : 'border-slate-200 bg-slate-50/70'}`}><h3 className="text-xs font-semibold uppercase tracking-wide text-slate-700">{title}</h3><p className="mt-1 text-sm leading-5 text-slate-700">{detail}</p>{children}</section>
}
