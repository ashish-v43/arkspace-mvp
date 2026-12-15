import { useEffect, useMemo, useState } from 'react'
import {
  addControlEvidence, getComplianceSummary, getControl, listControls, listDocuments,
  removeControlEvidence, saveControlAssessment, type ApiDocument, type ComplianceControl,
  type ComplianceEvidence, type ComplianceStatus, type ComplianceSummary,
} from '@/lib/api'

const statuses: ComplianceStatus[] = ['Not Assessed', 'Supported', 'Partially Supported', 'Gap Identified']
const statusStyle: Record<ComplianceStatus, string> = {
  'Not Assessed': 'bg-slate-100 text-slate-600', Supported: 'bg-emerald-50 text-emerald-700',
  'Partially Supported': 'bg-amber-50 text-amber-700', 'Gap Identified': 'bg-rose-50 text-rose-700',
}

export function CompliancePage() {
  const [controls, setControls] = useState<ComplianceControl[]>([])
  const [summary, setSummary] = useState<ComplianceSummary | null>(null)
  const [documents, setDocuments] = useState<ApiDocument[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState<(ComplianceControl & { evidence: ComplianceEvidence[] }) | null>(null)
  const [filter, setFilter] = useState('All categories')
  const [search, setSearch] = useState('')
  const [linkId, setLinkId] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh(selected = selectedId) {
    const [items, totals, docs] = await Promise.all([listControls(), getComplianceSummary(), listDocuments()])
    setControls(items); setSummary(totals); setDocuments(docs)
    const id = selected || items[0]?.id || ''
    setSelectedId(id)
    if (id) setDetail(await getControl(id))
    else setDetail(null)
  }

  useEffect(() => {
    refresh().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load compliance assessment.'))
      .finally(() => setLoading(false))
  }, [])

  const filtered = useMemo(() => controls.filter((control) =>
    (filter === 'All categories' || control.category === filter) &&
    `${control.id} ${control.title}`.toLowerCase().includes(search.toLowerCase())), [controls, filter, search])

  async function selectControl(id: string) {
    setSelectedId(id); setError(''); setNotice('')
    try { setDetail(await getControl(id)) } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not load control.') }
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!detail) return
    const data = new FormData(event.currentTarget)
    setBusy(true); setError(''); setNotice('')
    try {
      await saveControlAssessment(detail.id, { status: data.get('status') as ComplianceStatus, rationale: String(data.get('rationale') ?? ''), reviewer_notes: String(data.get('reviewer_notes') ?? '') })
      await refresh(detail.id); setNotice('Assessment saved.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not save assessment.') }
    finally { setBusy(false) }
  }

  async function addEvidence() {
    if (!detail || !linkId) return
    setBusy(true); setError(''); setNotice('')
    try { await addControlEvidence(detail.id, linkId); setLinkId(''); await refresh(detail.id); setNotice('Evidence linked.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not link evidence.') }
    finally { setBusy(false) }
  }

  async function unlink(documentId: string) {
    if (!detail) return
    setBusy(true); setError(''); setNotice('')
    try { await removeControlEvidence(detail.id, documentId); await refresh(detail.id); setNotice('Evidence link removed.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not remove evidence link.') }
    finally { setBusy(false) }
  }

  if (loading) return <p className="py-12 text-center text-sm text-slate-500">Loading compliance assessment…</p>
  if (error && !controls.length) return <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{error}</div>

  const stats = summary ? [
    ['Total controls', summary.total], ['Not assessed', summary.not_assessed], ['Supported', summary.supported],
    ['Partially supported', summary.partially_supported], ['Gaps identified', summary.gaps_identified],
  ] as const : []

  return <div className="space-y-6">
    <div>
      <h1 className="text-2xl font-semibold text-slate-900">Compliance Assessment</h1>
      <p className="mt-1 text-sm text-slate-500">ISO/IEC 27001:2022 demonstration framework · human reviewed decision support, not certification.</p>
      <p className="mt-1 text-xs text-slate-400">Control descriptions are original ArkSpace summaries, not official standard wording.</p>
    </div>
    {summary && <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" aria-label="Assessment summary">
      {stats.map(([label, value]) => <div key={label} className="rounded-lg border border-slate-200 bg-white p-4"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-2xl font-semibold text-slate-900">{value}</p></div>)}
    </section>}
    {(error || notice) && <p role={error ? 'alert' : 'status'} className={`rounded-md px-3 py-2 text-sm ${error ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'}`}>{error || notice}</p>}
    <div className="grid gap-5 xl:grid-cols-[minmax(300px,0.9fr)_minmax(0,1.5fr)]">
      <section className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="space-y-3 border-b border-slate-100 p-4">
          <h2 className="font-semibold text-slate-900">Control catalogue <span className="font-normal text-slate-400">({controls.length})</span></h2>
          <input aria-label="Search controls" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search controls…" className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm" />
          <select aria-label="Filter category" value={filter} onChange={(event) => setFilter(event.target.value)} className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm">
            {['All categories', 'Organizational', 'People', 'Physical', 'Technological'].map((item) => <option key={item}>{item}</option>)}
          </select>
        </div>
        <div className="max-h-[620px] divide-y divide-slate-100 overflow-y-auto">
          {filtered.map((control) => <button key={control.id} onClick={() => selectControl(control.id)} className={`block w-full p-4 text-left hover:bg-slate-50 ${selectedId === control.id ? 'bg-blue-50/70' : ''}`}>
            <div className="flex items-start justify-between gap-2"><span className="text-sm font-semibold text-slate-900">{control.id} · {control.title}</span><span className={`shrink-0 rounded-full px-2 py-1 text-[11px] ${statusStyle[control.status]}`}>{control.status}</span></div>
            <span className="mt-1 block text-xs text-slate-500">{control.category}</span>
          </button>)}
          {filtered.length === 0 && <p className="p-5 text-sm text-slate-500">No controls match these filters.</p>}
        </div>
      </section>

      {detail ? <section className="space-y-5 rounded-lg border border-slate-200 bg-white p-5">
        <div><p className="text-xs font-medium uppercase tracking-wide text-blue-700">{detail.id} · {detail.category}</p><h2 className="mt-1 text-xl font-semibold text-slate-900">{detail.title}</h2><p className="mt-3 text-sm leading-6 text-slate-600">{detail.description}</p></div>
        <form onSubmit={save} className="space-y-3 border-t border-slate-100 pt-4">
          <h3 className="font-semibold text-slate-900">Human assessment</h3>
          <label className="block text-sm font-medium text-slate-700">Status<select name="status" key={`${detail.id}:${detail.status}`} defaultValue={detail.status} className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2">
            {statuses.map((value) => <option key={value}>{value}</option>)}
          </select></label>
          <label className="block text-sm font-medium text-slate-700">Assessment rationale<textarea name="rationale" key={`${detail.id}:rationale:${detail.rationale}`} defaultValue={detail.rationale} rows={3} maxLength={2000} placeholder="Explain the evidence supporting this assessment." className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm" /></label>
          <label className="block text-sm font-medium text-slate-700">Reviewer notes<textarea name="reviewer_notes" key={`${detail.id}:notes:${detail.reviewer_notes}`} defaultValue={detail.reviewer_notes} rows={2} maxLength={2000} className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm" /></label>
          {detail.last_assessed_at && <p className="text-xs text-slate-400">Last assessed {new Date(detail.last_assessed_at).toLocaleString()}</p>}
          <button disabled={busy} className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">Save assessment</button>
        </form>
        <div className="space-y-3 border-t border-slate-100 pt-4">
          <div><h3 className="font-semibold text-slate-900">Linked evidence</h3><p className="mt-1 text-xs text-slate-500">Linking evidence does not determine the assessment status.</p></div>
          <div className="flex flex-col gap-2 sm:flex-row"><select aria-label="Select document to link" value={linkId} onChange={(event) => setLinkId(event.target.value)} className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm"><option value="">Choose an existing document…</option>{documents.filter((doc) => !detail.evidence.some((linked) => linked.id === doc.id)).map((doc) => <option value={doc.id} key={doc.id}>{doc.filename}</option>)}</select><button disabled={!linkId || busy} onClick={addEvidence} className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 disabled:opacity-50">Link evidence</button></div>
          {detail.evidence.length ? <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">{detail.evidence.map((item) => <li key={item.id} className="flex items-center justify-between gap-3 p-3"><span className="min-w-0"><span className="block truncate text-sm font-medium text-slate-800">{item.filename}</span><span className="text-xs text-slate-500">Indexing status: {item.processing_status}</span></span><button disabled={busy} onClick={() => unlink(item.id)} className="shrink-0 text-sm text-rose-700 hover:underline disabled:opacity-50">Remove link</button></li>)}</ul> : <p className="rounded-md bg-slate-50 p-3 text-sm text-slate-500">No evidence linked to this control yet.</p>}
        </div>
      </section> : <section className="grid min-h-64 place-items-center rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">Select a control to review its assessment.</section>}
    </div>
  </div>
}
