import type { DerivedQuestionnaireStatus } from '@/lib/metrics'
import type {
  ActivityOutcome,
  ControlStatus,
  DocumentStatus,
  FindingStatus,
  ReviewState,
  Severity,
} from '@/types'

export type Tone = 'neutral' | 'good' | 'warn' | 'bad' | 'info'

export const documentStatuses: DocumentStatus[] = ['approved', 'in_review', 'draft', 'expired']
export const controlStatuses: ControlStatus[] = ['implemented', 'partial', 'not_started']
export const findingStatuses: FindingStatus[] = ['open', 'in_progress', 'remediated', 'accepted']
export const severities: Severity[] = ['critical', 'high', 'medium', 'low']
export const outcomes: ActivityOutcome[] = ['Success', 'Denied', 'Pending']

export const documentStatusMeta: Record<DocumentStatus, { label: string; tone: Tone }> = {
  approved: { label: 'Approved', tone: 'good' },
  in_review: { label: 'In review', tone: 'warn' },
  draft: { label: 'Draft', tone: 'neutral' },
  expired: { label: 'Expired', tone: 'bad' },
}

export const controlStatusMeta: Record<ControlStatus, { label: string; tone: Tone }> = {
  implemented: { label: 'Implemented', tone: 'good' },
  partial: { label: 'Partial', tone: 'warn' },
  not_started: { label: 'Not started', tone: 'neutral' },
}

export const findingStatusMeta: Record<FindingStatus, { label: string; tone: Tone }> = {
  open: { label: 'Open', tone: 'bad' },
  in_progress: { label: 'In progress', tone: 'info' },
  remediated: { label: 'Remediated', tone: 'good' },
  accepted: { label: 'Risk accepted', tone: 'warn' },
}

export const severityMeta: Record<Severity, { label: string; tone: Tone }> = {
  critical: { label: 'Critical', tone: 'bad' },
  high: { label: 'High', tone: 'warn' },
  medium: { label: 'Medium', tone: 'info' },
  low: { label: 'Low', tone: 'neutral' },
}

export const questionnaireStatusMeta: Record<DerivedQuestionnaireStatus, { label: string; tone: Tone }> = {
  not_started: { label: 'Not started', tone: 'neutral' },
  in_progress: { label: 'In progress', tone: 'info' },
  in_review: { label: 'In review', tone: 'warn' },
  approved: { label: 'Approved', tone: 'good' },
}

export const reviewMeta: Record<ReviewState, { label: string; tone: Tone }> = {
  unreviewed: { label: 'Unreviewed', tone: 'neutral' },
  approved: { label: 'Approved', tone: 'good' },
  changes_requested: { label: 'Changes requested', tone: 'warn' },
}

export const outcomeMeta: Record<ActivityOutcome, { label: string; tone: Tone }> = {
  Success: { label: 'Success', tone: 'good' },
  Denied: { label: 'Denied', tone: 'bad' },
  Pending: { label: 'Pending', tone: 'warn' },
}
