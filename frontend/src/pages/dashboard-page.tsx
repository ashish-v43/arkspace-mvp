import { Card, PageHeader, StatusNotice } from '@/components/shared/page'
import { OutcomeBadge, ProcessingStatusBadge } from '@/components/shared/status-badge'
import { Badge } from '@/components/ui/badge'
import { useWorkspace } from '@/context/workspace-context'
import { ApiError, getFindingSummary, listDocuments, type ApiDocument, type FindingSummary } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { Activity, FileCheck2, FileText, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'

export function DashboardPage() {
  const { bundle } = useWorkspace()
  const [documents, setDocuments] = useState<ApiDocument[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [findingSummary, setFindingSummary] = useState<FindingSummary | null>(null)

  useEffect(() => {
    let active = true
    listDocuments()
      .then((items) => {
        if (active) setDocuments(items)
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof ApiError ? cause.message : 'Document counts could not be loaded.')
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    let active = true
    getFindingSummary().then((totals) => { if (active) setFindingSummary(totals) }).catch(() => undefined)
    return () => { active = false }
  }, [])

  const indexed = documents?.filter((item) => item.processing_status === 'indexed').length
  const openFindings = findingSummary ? findingSummary.open + findingSummary.in_progress : null

  return (
    <>
      <PageHeader
        title="Compliance dashboard"
        description="Uploaded evidence for ArkSpace Demo Workspace. Recent activity is sample data."
      />
      {error ? <StatusNotice tone="error">{error}</StatusNotice> : null}
      <section className="grid gap-4 sm:grid-cols-3" aria-label="Compliance metrics">
        <Card className="p-4">
          <div className="flex items-start justify-between">
            <p className="text-sm text-slate-600">Evidence documents</p>
            <FileText className="h-4 w-4 text-slate-500" />
          </div>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">{documents ? documents.length : '—'}</p>
          <p className="mt-1 text-xs text-slate-500">Live count from the document API</p>
        </Card>
        <Card className="p-4">
          <div className="flex items-start justify-between">
            <p className="text-sm text-slate-600">Indexed documents</p>
            <FileCheck2 className="h-4 w-4 text-slate-500" />
          </div>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">{indexed === undefined ? '—' : indexed}</p>
          <p className="mt-1 text-xs text-slate-500">Ready for grounded questions</p>
        </Card>
        <Card className="p-4">
          <div className="flex items-start justify-between">
            <p className="text-sm text-slate-600">Open findings</p>
            <TriangleAlert className="h-4 w-4 text-slate-500" />
          </div>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">{openFindings ?? '—'}</p>
          <p className="mt-1 text-xs text-slate-500">{findingSummary ? 'Live count from persisted findings' : 'Finding count unavailable'}</p>
        </Card>
      </section>
      <section className="mt-6 grid gap-6 lg:grid-cols-[1.45fr_1fr]">
        <Card>
          <div className="flex items-center gap-2 border-b border-slate-200 px-5 py-4">
            <Activity className="h-4 w-4 text-slate-500" />
            <h2 className="text-sm font-semibold text-slate-900">Recent activity</h2>
            <Badge className="ml-auto">Demonstration data</Badge>
          </div>
          <div className="divide-y divide-slate-100">
            {bundle.activity.slice(0, 5).map((event) => (
              <div key={event.id} className="flex items-start justify-between gap-4 px-5 py-3.5">
                <div>
                  <p className="text-sm font-medium text-slate-800">{event.action}</p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {event.user} · {event.resource} · {formatDateTime(event.timestamp)}
                  </p>
                </div>
                <OutcomeBadge outcome={event.outcome} />
              </div>
            ))}
          </div>
        </Card>
        <Card>
          <div className="border-b border-slate-200 px-5 py-4">
            <h2 className="text-sm font-semibold text-slate-900">Uploaded evidence</h2>
          </div>
          {documents === null ? (
            <p className="px-5 py-6 text-sm text-slate-500">{error ? 'Document list unavailable.' : 'Loading documents…'}</p>
          ) : documents.length === 0 ? (
            <p className="px-5 py-6 text-sm text-slate-500">No documents have been uploaded yet.</p>
          ) : (
            <div className="divide-y divide-slate-100">
              {documents.slice(0, 6).map((document) => (
                <div key={document.id} className="flex items-center justify-between gap-3 px-5 py-3.5">
                  <p className="min-w-0 truncate text-sm font-medium text-slate-800">{document.filename}</p>
                  <ProcessingStatusBadge status={document.processing_status} />
                </div>
              ))}
            </div>
          )}
        </Card>
      </section>
    </>
  )
}
