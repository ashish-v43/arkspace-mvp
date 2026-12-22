import { Card, EmptyState, PageHeader, StatusNotice } from '@/components/shared/page'
import { ProcessingStatusBadge } from '@/components/shared/status-badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { Input, Select, Textarea } from '@/components/ui/inputs'
import {
  ApiError,
  deleteDocument,
  documentCategories,
  indexDocument,
  listDocuments,
  updateDocument,
  uploadDocument,
  validatePdfFile,
  getDocumentSummary,
  generateDocumentSummary,
  type DocumentSummary,
  type ApiDocument,
} from '@/lib/api'
import { formatDate, formatDateTime } from '@/lib/format'
import { Eye, FileUp, LoaderCircle, Pencil, RotateCw, Search, Trash2, Upload } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

export const documentStatusFilters = [
  { value: 'all', label: 'All statuses' },
  { value: 'uploaded', label: 'Uploaded' },
  { value: 'indexed', label: 'Indexed' },
  { value: 'failed', label: 'Failed' },
  { value: 'deleting', label: 'Deletion pending' },
] as const
type StatusFilter = (typeof documentStatusFilters)[number]['value']

export function filterDocumentsByStatus(
  documents: ApiDocument[],
  status: StatusFilter,
  query = '',
): ApiDocument[] {
  const needle = query.trim().toLowerCase()
  return documents.filter((item) => {
    const matchesQuery = item.filename.toLowerCase().includes(needle)
    return matchesQuery && (status === 'all' || item.processing_status === status)
  })
}

export function EvidencePage() {
  const fileInput = useRef<HTMLInputElement>(null)
  const selectedDocumentId = useRef<string | null>(null)
  const [documents, setDocuments] = useState<ApiDocument[]>([])
  const [loading, setLoading] = useState(true)
  const [phase, setPhase] = useState<'upload' | 'index' | null>(null)
  const [indexingId, setIndexingId] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<StatusFilter>('all')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [selectedDocument, setSelectedDocument] = useState<ApiDocument | null>(null)
  const [editing, setEditing] = useState(false)
  const [editCategory, setEditCategory] = useState<string>('Other')
  const [editDescription, setEditDescription] = useState('')
  const [summary, setSummary] = useState<DocumentSummary | null>(null)
  const [summaryLoading, setSummaryLoading] = useState(false)
  const [summaryError, setSummaryError] = useState<string | null>(null)

  const visibleDocuments = useMemo(() => {
    return filterDocumentsByStatus(documents, status, query)
  }, [documents, query, status])

  async function refresh() {
    const items = await listDocuments()
    setDocuments(items)
    return items
  }

  useEffect(() => {
    let active = true
    listDocuments()
      .then((items) => {
        if (active) setDocuments(items)
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof ApiError ? cause.message : 'Documents could not be loaded.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function runIndex(documentId: string, filename: string) {
    if (selectedDocument?.id === documentId) setSummary(null)
    setPhase('index')
    setIndexingId(documentId)
    setNotice(`Indexing ${filename}…`)
    const result = await indexDocument(documentId)
    setNotice(`Indexed ${result.filename}: ${result.chunks_indexed} chunks from ${result.pages_processed} ${result.pages_processed === 1 ? 'page' : 'pages'}.`)
    const updatedDocuments = await refresh()
    const updatedDocument = updatedDocuments.find((item) => item.id === documentId)
    if (updatedDocument && selectedDocument?.id === documentId) setSelectedDocument(updatedDocument)
  }

  async function selectFile(file: File | undefined) {
    if (!file || phase) return
    const validation = validatePdfFile(file)
    if (validation) {
      setNotice(null)
      setError(validation)
      if (fileInput.current) fileInput.current.value = ''
      return
    }

    setError(null)
    setNotice(null)
    setPhase('upload')
    try {
      const created = await uploadDocument(file)
      setDocuments((current) => [created, ...current.filter((item) => item.id !== created.id)])
      setNotice(`Uploaded ${created.filename}. Indexing now.`)
      await runIndex(created.id, created.filename)
    } catch (cause: unknown) {
      setNotice(null)
      setError(cause instanceof ApiError ? cause.message : 'The document could not be uploaded.')
      try {
        await refresh()
      } catch {
        // Keep the upload error visible if the refresh also fails.
      }
    } finally {
      setPhase(null)
      setIndexingId(null)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  async function retryIndex(document: ApiDocument) {
    if (phase) return
    setError(null)
    try {
      await runIndex(document.id, document.filename)
    } catch (cause: unknown) {
      setNotice(null)
      setError(cause instanceof ApiError ? cause.message : 'Indexing failed. Please try again.')
      try {
        await refresh()
      } catch {
        // The indexing error is already shown.
      }
    } finally {
      setPhase(null)
      setIndexingId(null)
    }
  }

  function inspectDocument(document: ApiDocument) {
    selectedDocumentId.current = document.id
    setSelectedDocument(document)
    setEditCategory(document.category || 'Other')
    setEditDescription(document.description || '')
    setEditing(false)
    setSummary(null)
    setSummaryError(null)
    setSummaryLoading(false)
    if (document.processing_status === 'indexed') {
      void getDocumentSummary(document.id).then((value) => {
        if (selectedDocumentId.current === document.id) setSummary(value)
      }).catch((cause: unknown) => {
        if (selectedDocumentId.current !== document.id) return
        if (!(cause instanceof ApiError && cause.status === 404)) {
          setSummaryError(cause instanceof ApiError ? cause.message : 'The summary could not be loaded.')
        }
      })
    }
  }

  async function runSummary(regenerate = false) {
    if (!selectedDocument || summaryLoading) return
    setSummaryLoading(true)
    setSummaryError(null)
    try {
      const value = await generateDocumentSummary(selectedDocument.id, regenerate)
      if (selectedDocumentId.current === selectedDocument.id) setSummary(value)
    } catch (cause: unknown) {
      if (selectedDocumentId.current === selectedDocument.id) setSummaryError(cause instanceof ApiError ? cause.message : 'The summary could not be generated.')
    } finally {
      setSummaryLoading(false)
    }
  }

  async function saveMetadata(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedDocument || phase) return
    setPhase('index')
    setError(null)
    try {
      const updated = await updateDocument(selectedDocument.id, { category: editCategory, description: editDescription })
      setDocuments((current) => current.map((item) => item.id === updated.id ? updated : item))
      setSelectedDocument(updated)
      setEditing(false)
      setNotice(`Updated metadata for ${updated.filename}.`)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : 'Document metadata could not be saved.')
    } finally {
      setPhase(null)
    }
  }

  async function removeDocument(document: ApiDocument) {
    if (phase || !window.confirm(`Delete “${document.filename}” and its indexed evidence? This cannot be undone.`)) return
    setPhase('index')
    setError(null)
    setNotice(null)
    try {
      await deleteDocument(document.id)
      setDocuments((current) => current.filter((item) => item.id !== document.id))
      setSelectedDocument(null)
      setNotice(`Deleted ${document.filename}.`)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : 'The document could not be deleted.')
      try { await refresh() } catch { /* Keep the deletion error visible. */ }
    } finally {
      setPhase(null)
    }
  }

  const busyLabel = phase === 'upload' ? 'Uploading PDF…' : phase === 'index' ? 'Indexing document…' : null

  return (
    <>
      <PageHeader
        title="Evidence repository"
        description="Upload a text-based PDF, index it, and use it as evidence for the AI assistant."
        actions={
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".pdf,application/pdf"
              className="sr-only"
              onChange={(event) => void selectFile(event.target.files?.[0])}
            />
            <Button onClick={() => fileInput.current?.click()} disabled={phase !== null}>
              {phase ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
              {phase ? 'Working…' : 'Upload PDF'}
            </Button>
          </>
        }
      />
      {error ? <StatusNotice tone="error">{error}</StatusNotice> : null}
      {notice ? <StatusNotice tone={phase === 'index' ? 'info' : 'success'}>{notice}</StatusNotice> : null}
      {busyLabel ? (
        <p className="mb-4 flex items-center gap-2 text-sm text-slate-600" role="status">
          <LoaderCircle className="h-4 w-4 animate-spin" />
          {busyLabel}
        </p>
      ) : null}
      <Card>
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row">
          <label className="relative flex-1">
            <span className="sr-only">Search documents</span>
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search documents" className="pl-9" />
          </label>
          <Select
            aria-label="Filter by status"
            value={status}
            onChange={(event) => setStatus(event.target.value as StatusFilter)}
            className="sm:w-44"
          >
            {documentStatusFilters.map(({ value, label }) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        </div>
        {loading ? (
          <EmptyState icon={LoaderCircle} title="Loading documents" description="Fetching the evidence repository from the ArkSpace API." />
        ) : documents.length === 0 ? (
          <EmptyState
            icon={FileUp}
            title="No documents yet"
            description="Upload a text-based PDF. ArkSpace will extract the text and index it for grounded answers."
            action={
              <Button variant="secondary" onClick={() => fileInput.current?.click()} disabled={phase !== null}>
                <Upload className="h-4 w-4" />
                Upload PDF
              </Button>
            }
          />
        ) : visibleDocuments.length === 0 ? (
          <EmptyState
            icon={Search}
            title="No matching documents"
            description="Try another search or status filter."
            action={
              <Button
                variant="secondary"
                onClick={() => {
                  setQuery('')
                  setStatus('all')
                }}
              >
                Clear filters
              </Button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="bg-slate-50 text-xs font-medium uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-5 py-3">Document</th>
                  <th className="px-5 py-3">Category</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Uploaded</th>
                  <th className="px-5 py-3">Extracted text</th>
                  <th className="px-5 py-3">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleDocuments.map((document) => (
                  <tr key={document.id} className="hover:bg-slate-50">
                    <td className="px-5 py-3.5">
                      <button type="button" className="text-left font-medium text-navy-800 hover:underline" onClick={() => inspectDocument(document)}>{document.filename}</button>
                      {document.description ? <p className="mt-1 max-w-xs truncate text-xs text-slate-500">{document.description}</p> : null}
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">{document.category || 'Other'}</td>
                    <td className="px-5 py-3.5">
                      <ProcessingStatusBadge status={document.processing_status} />
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">{formatDate(document.uploaded_at)}</td>
                    <td className="px-5 py-3.5 text-slate-600">{document.extracted_text_length.toLocaleString()} characters</td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-1">
                        <Button variant="ghost" size="sm" aria-label={`View ${document.filename}`} onClick={() => inspectDocument(document)}><Eye className="h-4 w-4" />Details</Button>
                        <Button variant="secondary" size="sm" disabled={phase !== null} onClick={() => void retryIndex(document)}>
                          {indexingId === document.id ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <RotateCw className="h-3.5 w-3.5" />}
                          {document.processing_status === 'indexed' ? 'Re-index' : 'Index'}
                        </Button>
                        <Button variant="danger" size="sm" disabled={phase !== null} aria-label={`Delete ${document.filename}`} onClick={() => void removeDocument(document)}><Trash2 className="h-3.5 w-3.5" />Delete</Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Dialog open={selectedDocument !== null} onOpenChange={(open) => { if (!open) { selectedDocumentId.current = null; setSelectedDocument(null); setEditing(false) } }}>
        {selectedDocument ? (
          <DialogContent title={editing ? 'Edit document metadata' : 'Document details'} description={selectedDocument.filename}>
            {editing ? (
              <form className="space-y-4" onSubmit={(event) => void saveMetadata(event)}>
                <label className="block text-sm font-medium text-slate-700">Category
                  <Select className="mt-1 w-full" value={editCategory} onChange={(event) => setEditCategory(event.target.value)}>
                    {documentCategories.map((category) => <option key={category} value={category}>{category}</option>)}
                  </Select>
                </label>
                <label className="block text-sm font-medium text-slate-700">Description
                  <Textarea className="mt-1 w-full" rows={4} maxLength={2000} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} placeholder="Add context about this evidence document" />
                </label>
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="secondary" onClick={() => setEditing(false)}>Cancel</Button>
                  <Button type="submit" disabled={phase !== null}>{phase ? <LoaderCircle className="h-4 w-4 animate-spin" /> : null}Save changes</Button>
                </div>
              </form>
            ) : (
              <div className="space-y-4">
                <dl className="grid gap-3 text-sm sm:grid-cols-2">
                  <Detail label="Filename" value={selectedDocument.filename} />
                  <Detail label="Category" value={selectedDocument.category || 'Other'} />
                  <Detail label="Upload date" value={formatDate(selectedDocument.uploaded_at)} />
                  <Detail label="Last updated" value={formatDate(selectedDocument.last_updated_at || selectedDocument.uploaded_at)} />
                  <Detail label="Indexing status" value={selectedDocument.processing_status} />
                  <Detail label="Extracted text" value={`${selectedDocument.extracted_text_length.toLocaleString()} characters`} />
                  <div className="sm:col-span-2"><Detail label="Description" value={selectedDocument.description || 'No description provided.'} /></div>
                </dl>
                <section className="space-y-3 border-t border-slate-100 pt-4" aria-label="AI document summary">
                  <div className="flex items-center justify-between gap-3">
                    <div><h3 className="text-sm font-semibold text-ink">AI document summary</h3><p className="mt-1 text-xs text-slate-500">Generated from this PDF only. Document statements and AI interpretation are labeled separately.</p></div>
                    {selectedDocument.processing_status === 'indexed' ? <Button size="sm" variant="secondary" disabled={summaryLoading} onClick={() => void runSummary(summary !== null)}>
                      {summaryLoading ? <LoaderCircle className="h-4 w-4 animate-spin" /> : summary ? <RotateCw className="h-4 w-4" /> : null}{summaryLoading ? 'Generating…' : summary ? 'Regenerate summary' : 'Generate summary'}
                    </Button> : null}
                  </div>
                  {selectedDocument.processing_status !== 'indexed' ? <p className="text-sm text-slate-500">Index this document before generating a summary.</p> : null}
                  {summaryLoading ? <p role="status" className="flex items-center gap-2 text-sm text-slate-600"><LoaderCircle className="h-4 w-4 animate-spin" />Summarizing this document…</p> : null}
                  {summaryError ? <p role="alert" className="text-sm text-rose-700">{summaryError}</p> : null}
                  {summary ? <>
                    <p className="text-xs text-slate-500">Generated {formatDateTime(summary.generated_at)} · {summary.model_identifier}</p>
                    <div className="max-h-72 space-y-3 overflow-auto rounded-md bg-slate-50 p-3">
                      {([['Executive summary', summary.content.executive_summary], ['Document purpose', summary.content.purpose]] as const).map(([title, item]) => item?.text ? <SummaryBlock key={title} title={title} item={item} /> : null)}
                      {([['Key points', summary.content.key_points], ['Policies and procedures', summary.content.policies_procedures], ['Responsibilities', summary.content.responsibilities], ['Explicit requirements or obligations', summary.content.requirements]] as const).map(([title, items]) => items?.length ? <div key={title}><h4 className="text-sm font-medium text-slate-800">{title}</h4><div className="mt-1 space-y-1">{items.map((item, index) => <SummaryBlock key={`${title}-${index}`} item={item} />)}</div></div> : null)}
                      {summary.content.interpretation ? <SummaryBlock title="AI interpretation" item={Array.isArray(summary.content.interpretation) ? summary.content.interpretation[0] : summary.content.interpretation} /> : null}
                    </div>
                  </> : !summaryLoading && !summaryError && selectedDocument.processing_status === 'indexed' ? <p className="text-sm text-slate-500">No summary has been generated yet.</p> : null}
                </section>
                <div className="flex justify-between gap-2 border-t border-slate-100 pt-4">
                  <Button variant="danger" onClick={() => void removeDocument(selectedDocument)} disabled={phase !== null}><Trash2 className="h-4 w-4" />Delete</Button>
                  <div className="flex gap-2">
                    <Button variant="secondary" onClick={() => { setEditCategory(selectedDocument.category || 'Other'); setEditDescription(selectedDocument.description || ''); setEditing(true) }}><Pencil className="h-4 w-4" />Edit metadata</Button>
                    <Button onClick={() => void retryIndex(selectedDocument)} disabled={phase !== null}><RotateCw className="h-4 w-4" />Re-index</Button>
                  </div>
                </div>
              </div>
            )}
          </DialogContent>
        ) : null}
      </Dialog>
    </>
  )
}

function Detail({ label, value }: { label: string; value: string }) {
  return <div><dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt><dd className="mt-1 break-words text-slate-800">{value}</dd></div>
}

function SummaryBlock({ title, item }: { title?: string; item: { text: string; pages: number[]; kind: string } }) {
  if (!item.text) return null
  return <div className="text-sm text-slate-700">{title ? <h4 className="font-medium text-slate-800">{title}</h4> : null}<p className={title ? 'mt-1' : ''}>{item.text}</p><p className="mt-1 text-xs text-slate-500">{item.kind === 'interpretation' ? 'AI interpretation' : 'Document statement'}{item.pages.length ? ` · Pages ${item.pages.join(', ')}` : ' · No page reference returned'}</p></div>
}
