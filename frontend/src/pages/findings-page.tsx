import { useEffect, useMemo, useState } from 'react'
import { addFindingProgress, createFinding, deleteFinding, getFindingSummary, linkFindingEvidence, listControls, listDocuments, listFindings, unlinkFindingEvidence, updateFinding, updateFindingStatus, type ApiDocument, type ComplianceControl, type FindingRecord, type FindingSeverity, type FindingStatus, type FindingSummary } from '@/lib/api'
import { PageHeader, Card, EmptyState } from '@/components/shared/page'
import { AlertTriangle, ClipboardList, Plus, Trash2 } from 'lucide-react'

const severities: FindingSeverity[] = ['Critical', 'High', 'Medium', 'Low']
const statuses: FindingStatus[] = ['Open', 'In Progress', 'Resolved']
const field = 'mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm'
const label = 'block text-sm font-medium text-slate-700'

export function FindingsPage() {
  const [items, setItems] = useState<FindingRecord[]>([])
  const [summary, setSummary] = useState<FindingSummary | null>(null)
  const [controls, setControls] = useState<ComplianceControl[]>([])
  const [documents, setDocuments] = useState<ApiDocument[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [selected, setSelected] = useState<FindingRecord | null>(null)
  const [severity, setSeverity] = useState<FindingSeverity | ''>('')
  const [status, setStatus] = useState<FindingStatus | ''>('')
  const [search, setSearch] = useState('')
  const [mode, setMode] = useState<'create' | 'edit' | ''>('')
  const [linkId, setLinkId] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh(select = selectedId) {
    const [rows, totals, catalog, docs] = await Promise.all([listFindings({ severity, status, search }), getFindingSummary(), listControls(), listDocuments()])
    setItems(rows); setSummary(totals); setControls(catalog); setDocuments(docs)
    const id = select || rows[0]?.finding_id || ''
    setSelectedId(id)
    setSelected(id ? rows.find((row) => row.finding_id === id) ?? null : null)
  }

  useEffect(() => { refresh('').catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not load findings.')).finally(() => setLoading(false)) }, [])
  useEffect(() => {
    if (!loading) refresh(selectedId).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not refresh findings.'))
  }, [severity, status])
  useEffect(() => {
    if (loading) return
    const timer = window.setTimeout(() => refresh(selectedId).catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not search findings.')), 250)
    return () => window.clearTimeout(timer)
  }, [search])

  async function act(action: () => Promise<unknown>, success: string, select = selectedId) {
    setBusy(true); setError(''); setNotice('')
    try { await action(); await refresh(select); setNotice(success); setMode('') }
    catch (e) { setError(e instanceof Error ? e.message : 'The request could not be completed.') }
    finally { setBusy(false) }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = new FormData(event.currentTarget)
    const payload = { title: String(form.get('title') ?? ''), description: String(form.get('description') ?? ''), control_id: String(form.get('control_id') ?? ''), severity: form.get('severity') as FindingSeverity, assigned_owner: String(form.get('assigned_owner') ?? ''), due_date: String(form.get('due_date') ?? '') || null, remediation_plan: String(form.get('remediation_plan') ?? ''), evidence_ids: Array.from(form.getAll('evidence_ids')).map(String) }
    if (mode === 'edit' && selected) await act(() => updateFinding(selected.finding_id, payload), 'Finding updated.')
    else await act(() => createFinding({ ...payload, ...(form.get('assessment_status') ? { assessment_status: String(form.get('assessment_status')) as 'Gap Identified' | 'Partially Supported' } : {}) }), 'Finding created.', '')
  }

  const assessable = useMemo(() => controls.filter((item) => item.status === 'Gap Identified' || item.status === 'Partially Supported'), [controls])
  const stats: [string, number][] = summary ? [['Total findings', summary.total], ['Open', summary.open], ['In progress', summary.in_progress], ['Resolved', summary.resolved], ['Overdue', summary.overdue]] : []

  if (loading) return <p className="py-12 text-center text-sm text-slate-500">Loading findings…</p>
  return <div className="space-y-5">
    <PageHeader title="Findings & Remediation" description="Persisted findings linked to the ISO/IEC 27001:2022 demonstration control catalogue. Human managed decision support, not an audit conclusion." actions={<button onClick={() => { setMode('create'); setError('') }} className="inline-flex items-center gap-2 rounded-md bg-blue-700 px-3 py-2 text-sm font-medium text-white"><Plus className="h-4 w-4"/>New finding</button>} />
    {error && <p role="alert" className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}{notice && <p role="status" className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p>}
    <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">{stats.map(([name, value]) => <Card key={name} className="p-4"><p className="text-xs text-slate-500">{name}</p><p className="mt-1 text-2xl font-semibold text-slate-900">{value}</p></Card>)}</section>
    <div className="grid gap-5 xl:grid-cols-[minmax(330px,0.9fr)_minmax(0,1.4fr)]">
      <Card className="overflow-hidden"><div className="space-y-3 border-b border-slate-100 p-4"><h2 className="font-semibold">Findings list</h2><input aria-label="Search findings" placeholder="Search ID, title, owner, control…" value={search} onChange={(e) => setSearch(e.target.value)} className={field}/><div className="grid grid-cols-2 gap-2"><select aria-label="Filter severity" value={severity} onChange={(e) => setSeverity(e.target.value as FindingSeverity | '')} className={field}><option value="">All severities</option>{severities.map((s) => <option key={s}>{s}</option>)}</select><select aria-label="Filter status" value={status} onChange={(e) => setStatus(e.target.value as FindingStatus | '')} className={field}><option value="">All statuses</option>{statuses.map((s) => <option key={s}>{s}</option>)}</select></div></div>
        <div className="max-h-[680px] divide-y divide-slate-100 overflow-y-auto">{items.map((item) => <button key={item.finding_id} onClick={() => { setSelectedId(item.finding_id); setSelected(item); setMode('') }} className={`block w-full p-4 text-left hover:bg-slate-50 ${selectedId === item.finding_id ? 'bg-blue-50/70' : ''}`}><div className="flex items-start justify-between gap-2"><span className="text-xs font-semibold text-blue-700">{item.finding_id}</span><span className={`rounded-full px-2 py-0.5 text-xs ${item.severity === 'Critical' || item.severity === 'High' ? 'bg-rose-50 text-rose-700' : 'bg-amber-50 text-amber-800'}`}>{item.severity}</span></div><p className="mt-1 text-sm font-semibold text-slate-900">{item.title}</p><p className="mt-1 text-xs text-slate-500">{item.control.id} · {item.control.title}</p><p className="mt-2 text-xs text-slate-600">{item.assigned_owner || 'Unassigned'} · Due {item.due_date || 'Not set'} · {item.status}</p></button>)}{items.length === 0 && <EmptyState icon={ClipboardList} title="No findings match" description="Create a finding or adjust the selected filters."/>}</div>
      </Card>
      {mode ? <Card className="p-5"><h2 className="mb-4 text-lg font-semibold">{mode === 'create' ? 'Create finding' : `Edit ${selected?.finding_id}`}</h2><form onSubmit={submit} className="space-y-3"><label className={label}>Title<input name="title" required maxLength={200} defaultValue={mode === 'edit' ? selected?.title : ''} className={field}/></label><label className={label}>Description<textarea name="description" required maxLength={4000} rows={3} defaultValue={mode === 'edit' ? selected?.description : ''} className={field}/></label>{mode === 'create' && <><label className={label}>ISO control<select required name="control_id" className={field}><option value="">Choose a control…</option>{controls.map((c) => <option key={c.id} value={c.id}>{c.id} · {c.title}</option>)}</select></label><label className={label}>Create from existing assessment (optional)<select name="assessment_status" className={field}><option value="">Manual finding</option>{assessable.map((c) => <option value={c.status} key={c.id}>{c.id} · {c.status}</option>)}</select><span className="mt-1 block text-xs text-slate-500">Selecting this verifies the control’s current assessment; it does not auto-create findings.</span></label><label className={label}>Link evidence documents<select name="evidence_ids" multiple className={`${field} min-h-24`}>{documents.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}</select></label></>}{mode === 'edit' && <p className="text-xs text-slate-500">Control: {selected?.control.id} · {selected?.control.title}</p>}<div className="grid gap-3 sm:grid-cols-2"><label className={label}>Severity<select name="severity" defaultValue={mode === 'edit' ? selected?.severity : 'Medium'} className={field}>{severities.map((s) => <option key={s}>{s}</option>)}</select></label><label className={label}>Assigned owner<input name="assigned_owner" maxLength={200} defaultValue={mode === 'edit' ? selected?.assigned_owner : ''} className={field}/></label></div><label className={label}>Due date<input name="due_date" type="date" defaultValue={mode === 'edit' ? selected?.due_date ?? '' : ''} className={field}/></label><label className={label}>Remediation plan<textarea name="remediation_plan" maxLength={4000} rows={3} defaultValue={mode === 'edit' ? selected?.remediation_plan : ''} className={field}/></label><div className="flex gap-2"><button disabled={busy} className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{busy ? 'Saving…' : 'Save finding'}</button><button type="button" onClick={() => setMode('')} className="rounded-md border px-4 py-2 text-sm">Cancel</button></div></form></Card> : selected ? <Card className="space-y-5 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs font-semibold text-blue-700">{selected.finding_id} · {selected.control.id}</p><h2 className="mt-1 text-xl font-semibold">{selected.title}</h2><p className="mt-1 text-sm text-slate-500">{selected.control.title} · {selected.control.category}</p></div><div className="flex gap-2"><button onClick={() => setMode('edit')} className="rounded-md border px-3 py-2 text-sm">Edit</button><button disabled={busy} onClick={() => { if (window.confirm(`Delete ${selected.finding_id}?`)) void act(() => deleteFinding(selected.finding_id), 'Finding deleted.', '') }} aria-label="Delete finding" className="rounded-md border border-rose-200 p-2 text-rose-700"><Trash2 className="h-4 w-4"/></button></div></div>
        <p className="whitespace-pre-wrap text-sm leading-6 text-slate-700">{selected.description}</p><div className="grid gap-3 rounded-md bg-slate-50 p-3 text-sm sm:grid-cols-3"><div><span className="text-xs text-slate-500">Severity</span><p className="font-medium">{selected.severity}</p></div><div><span className="text-xs text-slate-500">Owner</span><p className="font-medium">{selected.assigned_owner || 'Unassigned'}</p></div><div><span className="text-xs text-slate-500">Due date</span><p className="font-medium">{selected.due_date || 'Not set'}</p></div></div>
        <div><h3 className="text-sm font-semibold">Remediation plan</h3><p className="mt-1 whitespace-pre-wrap text-sm text-slate-600">{selected.remediation_plan || 'No remediation plan recorded.'}</p></div>
        <section className="space-y-2 border-t pt-4"><h3 className="text-sm font-semibold">Progress history</h3>{selected.progress.length ? <ol className="space-y-2">{selected.progress.map((p) => <li key={p.id} className="rounded-md bg-slate-50 p-3"><p className="text-sm">{p.note}</p><time className="text-xs text-slate-500">{new Date(p.created_at).toLocaleString()}</time></li>)}</ol> : <p className="text-sm text-slate-500">No progress updates yet.</p>}{selected.status !== 'Resolved' && <form onSubmit={(e) => { e.preventDefault(); const form = e.currentTarget; const note = String(new FormData(form).get('note') ?? ''); void act(() => addFindingProgress(selected.finding_id, note), 'Progress update added.'); form.reset() }} className="flex gap-2"><input name="note" required maxLength={2000} placeholder="Add a progress update…" className={`${field} mt-0 flex-1`}/><button disabled={busy} className="rounded-md border px-3 text-sm">Add update</button></form>}</section>
        <section className="space-y-2 border-t pt-4"><div className="flex items-center justify-between"><h3 className="text-sm font-semibold">Linked evidence</h3>{documents.length > selected.evidence.length && <div className="flex gap-2"><select aria-label="Select evidence to link" value={linkId} onChange={(e) => setLinkId(e.target.value)} className="rounded-md border px-2 py-1 text-sm"><option value="">Select document…</option>{documents.filter((d) => !selected.evidence.some((x) => x.id === d.id)).map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}</select><button disabled={!linkId || busy} onClick={() => void act(() => linkFindingEvidence(selected.finding_id, linkId), 'Evidence linked.')} className="rounded-md border px-2 text-sm">Link</button></div>}</div>{selected.evidence.length ? selected.evidence.map((doc) => <div key={doc.id} className="flex items-center justify-between rounded-md border p-3"><span className="text-sm">{doc.filename} <span className="text-xs text-slate-500">· {doc.processing_status}</span></span><button disabled={busy} onClick={() => void act(() => unlinkFindingEvidence(selected.finding_id, doc.id), 'Evidence link removed.')} className="text-xs text-rose-700">Remove link</button></div>) : <p className="text-sm text-slate-500">No evidence documents linked.</p>}</section>
        <section className="space-y-2 border-t pt-4"><h3 className="text-sm font-semibold">Status and resolution</h3><div className="flex flex-wrap items-center gap-2"><select aria-label="Finding status" value={selected.status} disabled={selected.status === 'Resolved'} onChange={(e) => { const next = e.target.value as FindingStatus; if (next === 'Resolved') { const notes = window.prompt('Resolution notes are required:'); if (notes?.trim()) void act(() => updateFindingStatus(selected.finding_id, next, notes), 'Finding resolved.') } else void act(() => updateFindingStatus(selected.finding_id, next), 'Finding status updated.') }} className="rounded-md border px-3 py-2 text-sm">{statuses.map((s) => <option key={s}>{s}</option>)}</select><span className="text-xs text-slate-500">{selected.status === 'Resolved' ? `Resolved ${selected.resolved_at ? new Date(selected.resolved_at).toLocaleString() : ''}` : 'Status changes are recorded on this finding.'}</span></div>{selected.resolution_notes && <p className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-900"><AlertTriangle className="mr-1 inline h-4 w-4"/>Resolution: {selected.resolution_notes}</p>}</section>
        <p className="text-xs text-slate-400">Created {new Date(selected.created_at).toLocaleString()} · Updated {new Date(selected.updated_at).toLocaleString()}</p>
      </Card> : <Card><EmptyState icon={ClipboardList} title="Select a finding" description="Choose a finding to review its remediation details, or create one to get started." action={<button onClick={() => setMode('create')} className="rounded-md bg-blue-700 px-3 py-2 text-sm text-white">Create finding</button>}/></Card>}
    </div>
  </div>
}

