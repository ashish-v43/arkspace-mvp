export type WorkspaceId = 'northwind' | 'contoso'

export type DocumentType = 'pdf' | 'docx' | 'xlsx' | 'csv' | 'md' | 'other'

export type DocumentStatus = 'approved' | 'in_review' | 'draft' | 'expired'

export type DocumentItem = {
  id: string
  name: string
  type: DocumentType
  category: string
  version: string
  status: DocumentStatus
  updatedAt: string
  owner: string
  sizeLabel: string
  sessionOnly: boolean
}

export type ControlStatus = 'implemented' | 'partial' | 'not_started'

export type ControlItem = {
  id: string
  framework: 'SOC 2' | 'ISO 27001'
  domain: string
  title: string
  description: string
  status: ControlStatus
  owner: string
  evidenceIds: string[]
}

export type Severity = 'critical' | 'high' | 'medium' | 'low'

export type FindingStatus = 'open' | 'in_progress' | 'remediated' | 'accepted'

export type FindingItem = {
  id: string
  title: string
  summary: string
  severity: Severity
  owner: string
  dueDate: string
  status: FindingStatus
  progress: number
  controlId: string
}

export type ReviewState = 'unreviewed' | 'approved' | 'changes_requested'

export type QuestionItem = {
  id: string
  prompt: string
  guidance: string
  draft: string
  evidenceIds: string[]
  review: ReviewState
}

export type Questionnaire = {
  id: string
  name: string
  customer: string
  dueDate: string
  questions: QuestionItem[]
}

export type ActivityOutcome = 'Success' | 'Denied' | 'Pending'

export type ActivityEvent = {
  id: string
  timestamp: string
  user: string
  action: string
  resource: string
  outcome: ActivityOutcome
}

export type NotificationItem = {
  id: string
  title: string
  body: string
  time: string
  read: boolean
  href: string
}

export type WorkspaceBundle = {
  documents: DocumentItem[]
  controls: ControlItem[]
  findings: FindingItem[]
  questionnaires: Questionnaire[]
  activity: ActivityEvent[]
  notifications: NotificationItem[]
}

export type Profile = {
  name: string
  role: string
  email: string
}

export type Member = {
  name: string
  role: string
}

export type WorkspaceMeta = {
  id: WorkspaceId
  name: string
  environment: string
  region: string
  members: Member[]
}

export type CitationSlot = {
  id: string
  kind: 'Document' | 'Control' | 'Finding' | 'Questionnaire'
  title: string
  detail: string
}

export const documentCategories = [
  'Policy',
  'Procedure',
  'Audit report',
  'Technical evidence',
  'Vendor',
  'Training',
] as const
