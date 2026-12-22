import { Badge } from '@/components/ui/badge'
import {
  controlStatusMeta,
  documentStatusMeta,
  findingStatusMeta,
  outcomeMeta,
  questionnaireStatusMeta,
  reviewMeta,
  severityMeta,
} from '@/lib/labels'
import type { Tone } from '@/lib/labels'
import type { DerivedQuestionnaireStatus } from '@/lib/metrics'
import type {
  ActivityOutcome,
  ControlStatus,
  DocumentStatus,
  FindingStatus,
  ReviewState,
  Severity,
} from '@/types'

const processingStatusMeta: Record<string, { label: string; tone: Tone }> = {
  uploaded: { label: 'Uploaded', tone: 'info' },
  indexed: { label: 'Indexed', tone: 'good' },
  failed: { label: 'Failed', tone: 'bad' },
  deleting: { label: 'Deletion pending', tone: 'info' },
}

export function DocumentStatusBadge({ status }: { status: DocumentStatus }) {
  const meta = documentStatusMeta[status]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function ProcessingStatusBadge({ status }: { status: string }) {
  const meta = processingStatusMeta[status] ?? { label: status, tone: 'neutral' as const }
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function ControlStatusBadge({ status }: { status: ControlStatus }) {
  const meta = controlStatusMeta[status]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function FindingStatusBadge({ status }: { status: FindingStatus }) {
  const meta = findingStatusMeta[status]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = severityMeta[severity]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function QuestionnaireStatusBadge({ status }: { status: DerivedQuestionnaireStatus }) {
  const meta = questionnaireStatusMeta[status]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function ReviewBadge({ review }: { review: ReviewState }) {
  const meta = reviewMeta[review]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}

export function OutcomeBadge({ outcome }: { outcome: ActivityOutcome }) {
  const meta = outcomeMeta[outcome]
  return <Badge tone={meta.tone}>{meta.label}</Badge>
}
