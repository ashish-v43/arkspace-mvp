const DEFAULT_API_BASE_URL = 'http://localhost:8000'

export const MAX_PDF_BYTES = 10 * 1024 * 1024

export type ApiDocument = {
  id: string
  filename: string
  processing_status: string
  extracted_text_length: number
  uploaded_at: string
  category: string
  description: string
  last_updated_at: string | null
}

export type ComplianceStatus = 'Not Assessed' | 'Supported' | 'Partially Supported' | 'Gap Identified'
export type ComplianceControl = {
  id: string; title: string; category: string; description: string; framework: string; framework_version: string
  status: ComplianceStatus; rationale: string; reviewer_notes: string; last_assessed_at: string | null
}
export type ComplianceEvidence = { id: string; filename: string; processing_status: string }
export type ComplianceSummary = { total: number; not_assessed: number; supported: number; partially_supported: number; gaps_identified: number }
export type GapFinding = { finding_id: string; title: string; severity: FindingSeverity; status: FindingStatus; assigned_owner: string; due_date: string | null }
export type GapControl = ComplianceControl & {
  assessment_gap: boolean
  missing_evidence: boolean
  missing_indexed_evidence: boolean
  linked_evidence_count: number
  indexed_evidence_count: number
  unindexed_evidence_count: number
  evidence: ComplianceEvidence[]
  existing_findings: GapFinding[]
}
export type GapAnalysisSummary = {
  controls_with_gaps: number; assessment_gaps: number; missing_evidence: number
  missing_indexed_evidence: number; unindexed_evidence: number; unresolved_findings: number
}
export type GapAnalysisResult = { summary: GapAnalysisSummary; items: GapControl[] }
export type GapAiAnalysis = { analysis: string; abstained: boolean; citations: Citation[] }

export type FindingSeverity = 'Critical' | 'High' | 'Medium' | 'Low'
export type FindingStatus = 'Open' | 'In Progress' | 'Resolved'
export type FindingRecord = {
  finding_id: string; title: string; description: string
  control: { id: string; title: string; category: string; description: string; framework: string; framework_version: string }
  severity: FindingSeverity; status: FindingStatus; remediation_plan: string; assigned_owner: string
  due_date: string | null; created_at: string; updated_at: string; resolution_notes: string; resolved_at: string | null
  evidence: ComplianceEvidence[]; progress: { id: number; note: string; created_at: string }[]
}
export type FindingSummary = { total: number; open: number; in_progress: number; resolved: number; overdue: number }

export type ReportControl = {
  id: string; title: string; category: string; status: ComplianceStatus
  evidence_count: number; linked_evidence_count: number; indexed_evidence_count: number
  evidence: ComplianceEvidence[]
}
export type ReportGap = ComplianceControl & {
  assessment_gap: boolean; missing_evidence: boolean; missing_indexed_evidence: boolean
  linked_evidence_count: number; indexed_evidence_count: number; unindexed_evidence_count: number
  evidence: ComplianceEvidence[]; existing_findings: GapFinding[]
}
export type ReportFinding = {
  finding_id: string; title: string; control_id: string; severity: FindingSeverity; status: FindingStatus
  assigned_owner: string; remediation_plan: string; progress: string[]
}
export type ReportData = {
  generated_at: string
  framework: string
  overview: { total_controls: number; supported: number; partially_supported: number; gap_identified: number; not_assessed: number }
  evidence_coverage: {
    controls_with_evidence: number; controls_without_evidence: number; linked_coverage_percent: number
    controls_with_indexed_evidence: number; controls_without_indexed_evidence: number; coverage_percent: number
    missing_controls: ReportControl[]; controls_without_indexed_evidence_list: ReportControl[]
  }
  controls: ReportControl[]
  gaps_summary: GapAnalysisSummary
  gaps: ReportGap[]
  findings_summary: { Open: number; 'In Progress': number; Resolved: number; open_total: number; total: number }
  findings: ReportFinding[]
  recommendations: string[]
}
export type ComplianceReport = ReportData & {
  executive_summary: string | null
  summary_status: 'ready' | 'unavailable'
  summary_error: string | null
}

export function getComplianceReport() { return request<ComplianceReport>('/api/reports') }

export async function downloadComplianceReport(report: ComplianceReport) {
  const { executive_summary } = report
  const report_data = Object.fromEntries(Object.entries(report).filter(([key]) =>
    !['executive_summary', 'summary_status', 'summary_error'].includes(key),
  ))
  let response: Response
  try {
    response = await fetch(`${apiBaseUrl()}/api/reports/pdf`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ report_data, executive_summary }),
    })
  } catch {
    throw new ApiError('Could not reach the ArkSpace API. Start the backend and try again.', 0)
  }
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status)
  return response.blob()
}

export function listFindings(filters: { severity?: FindingSeverity | ''; status?: FindingStatus | ''; search?: string } = {}) {
  const query = new URLSearchParams()
  if (filters.severity) query.set('severity', filters.severity)
  if (filters.status) query.set('finding_status', filters.status)
  if (filters.search) query.set('search', filters.search)
  return request<FindingRecord[]>(`/api/findings${query.size ? `?${query}` : ''}`)
}
export function getFindingSummary() { return request<FindingSummary>('/api/findings/summary') }
export function createFinding(input: { title: string; description: string; control_id: string; severity: FindingSeverity; assigned_owner: string; due_date: string | null; remediation_plan: string; evidence_ids: string[]; assessment_status?: ComplianceStatus }) {
  return request<FindingRecord>('/api/findings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) })
}
export function updateFinding(id: string, input: { title: string; description: string; severity: FindingSeverity; assigned_owner: string; due_date: string | null; remediation_plan: string }) {
  return request<FindingRecord>(`/api/findings/${encodeURIComponent(id)}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) })
}
export function updateFindingStatus(id: string, status: FindingStatus, resolution_notes = '') {
  return request<FindingRecord>(`/api/findings/${encodeURIComponent(id)}/status`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status, resolution_notes }) })
}
export function addFindingProgress(id: string, note: string) {
  return request<FindingRecord>(`/api/findings/${encodeURIComponent(id)}/progress`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note }) })
}
export function linkFindingEvidence(id: string, document_id: string) {
  return request<FindingRecord>(`/api/findings/${encodeURIComponent(id)}/evidence`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ document_id }) })
}
export function unlinkFindingEvidence(id: string, documentId: string) {
  return request<void>(`/api/findings/${encodeURIComponent(id)}/evidence/${encodeURIComponent(documentId)}`, { method: 'DELETE' })
}
export function deleteFinding(id: string) { return request<void>(`/api/findings/${encodeURIComponent(id)}`, { method: 'DELETE' }) }

export function listControls() { return request<ComplianceControl[]>('/api/compliance/controls') }
export function getComplianceSummary() { return request<ComplianceSummary>('/api/compliance/summary') }
export function getControl(controlId: string) {
  return request<ComplianceControl & { evidence: ComplianceEvidence[] }>(`/api/compliance/controls/${encodeURIComponent(controlId)}`)
}
export function saveControlAssessment(controlId: string, assessment: { status: ComplianceStatus; rationale: string; reviewer_notes: string }) {
  return request<ComplianceControl>(`/api/compliance/controls/${encodeURIComponent(controlId)}/assessment`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(assessment),
  })
}
export function addControlEvidence(controlId: string, documentId: string) {
  return request<ComplianceEvidence[]>(`/api/compliance/controls/${encodeURIComponent(controlId)}/evidence`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ document_id: documentId }),
  })
}
export function removeControlEvidence(controlId: string, documentId: string) {
  return request<void>(`/api/compliance/controls/${encodeURIComponent(controlId)}/evidence/${encodeURIComponent(documentId)}`, { method: 'DELETE' })
}
export function getGapAnalysis() { return request<GapAnalysisResult>('/api/compliance/gaps') }
export function analyzeControlGap(controlId: string) {
  return request<GapAiAnalysis>(`/api/compliance/gaps/${encodeURIComponent(controlId)}/analysis`, { method: 'POST' })
}

export const documentCategories = ['Policy', 'Procedure', 'Audit Report', 'Security Document', 'Other'] as const

export type IndexingResult = {
  document_id: string
  filename: string
  processing_status: string
  pages_processed: number
  chunks_indexed: number
}

export type SummaryItem = { text: string; pages: number[]; kind: 'statement' | 'interpretation' }
export type DocumentSummary = {
  document_id: string
  content: {
    executive_summary?: SummaryItem
    purpose?: SummaryItem
    key_points?: SummaryItem[]
    policies_procedures?: SummaryItem[]
    responsibilities?: SummaryItem[]
    requirements?: SummaryItem[]
    interpretation?: SummaryItem | SummaryItem[]
  }
  generated_at: string
  model_identifier: string
  status: string
}

export type Citation = {
  document_id: string
  filename: string
  page: number
  chunk_id: string
}

export type AskResponse = {
  answer: string
  abstained: boolean
  citations: Citation[]
}

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function apiBaseUrl() {
  const configured = import.meta.env.VITE_API_BASE_URL
  const value = typeof configured === 'string' && configured.trim() ? configured.trim() : DEFAULT_API_BASE_URL
  return value.replace(/\/$/, '')
}

export function validatePdfFile(file: File) {
  const name = file.name.trim().toLowerCase()
  if (!name.endsWith('.pdf')) return 'Only PDF files can be uploaded.'
  if (file.size === 0) return 'The selected file is empty.'
  if (file.size > MAX_PDF_BYTES) return 'The selected file exceeds the 10 MB size limit.'
  return null
}

async function errorMessage(response: Response) {
  try {
    const body: unknown = await response.json()
    if (body && typeof body === 'object' && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail
      if (typeof detail === 'string' && detail.trim()) return detail
    }
  } catch {
    // The response body is not JSON.
  }
  if (response.status === 413) return 'The selected file exceeds the 10 MB size limit.'
  return 'The ArkSpace API could not complete that request. Please try again.'
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, init)
  } catch {
    throw new ApiError('Could not reach the ArkSpace API. Start the backend and try again.', 0)
  }
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function listDocuments() {
  return request<ApiDocument[]>('/api/documents')
}

export function uploadDocument(file: File) {
  const body = new FormData()
  body.append('file', file)
  return request<ApiDocument>('/api/documents/upload', { method: 'POST', body })
}

export function indexDocument(documentId: string) {
  return request<IndexingResult>(`/api/documents/${encodeURIComponent(documentId)}/index`, { method: 'POST' })
}

export function getDocumentSummary(documentId: string) {
  return request<DocumentSummary>(`/api/documents/${encodeURIComponent(documentId)}/summary`)
}

export function generateDocumentSummary(documentId: string, regenerate = false) {
  const suffix = regenerate ? '/regenerate' : ''
  return request<DocumentSummary>(`/api/documents/${encodeURIComponent(documentId)}/summary${suffix}`, { method: 'POST' })
}

export function updateDocument(documentId: string, metadata: { category: string; description: string }) {
  return request<ApiDocument>(`/api/documents/${encodeURIComponent(documentId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(metadata),
  })
}

export function deleteDocument(documentId: string) {
  return request<void>(`/api/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' })
}

export function askQuestion(question: string) {
  return request<AskResponse>('/api/assistant/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
}
