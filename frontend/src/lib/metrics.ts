import type { ControlItem, Questionnaire, QuestionItem } from '@/types'

export type DerivedQuestionnaireStatus = 'not_started' | 'in_progress' | 'in_review' | 'approved'

export function questionnaireCompletion(questions: QuestionItem[]) {
  if (questions.length === 0) return 0
  const drafted = questions.filter((question) => question.draft.trim().length > 0).length
  return Math.round((drafted / questions.length) * 100)
}

export function questionnaireStatus(item: Questionnaire): DerivedQuestionnaireStatus {
  const questions = item.questions
  if (questions.length === 0) return 'not_started'
  if (questions.every((question) => question.review === 'approved')) return 'approved'
  if (questions.some((question) => question.review === 'changes_requested')) return 'in_review'
  if (questions.some((question) => question.draft.trim() || question.review === 'approved')) return 'in_progress'
  return 'not_started'
}

export function averageQuestionnaireCompletion(items: Questionnaire[]) {
  if (items.length === 0) return 0
  const total = items.reduce((sum, item) => sum + questionnaireCompletion(item.questions), 0)
  return Math.round(total / items.length)
}

export function controlsByDomain(controls: ControlItem[]) {
  const order: string[] = []
  const rows = new Map<string, { domain: string; implemented: number; partial: number; gap: number }>()

  for (const control of controls) {
    if (!rows.has(control.domain)) {
      order.push(control.domain)
      rows.set(control.domain, { domain: control.domain, implemented: 0, partial: 0, gap: 0 })
    }
    const row = rows.get(control.domain)
    if (!row) continue
    if (control.status === 'implemented') row.implemented += 1
    else if (control.status === 'partial') row.partial += 1
    else row.gap += 1
  }

  return order.flatMap((domain) => {
    const row = rows.get(domain)
    return row ? [row] : []
  })
}
