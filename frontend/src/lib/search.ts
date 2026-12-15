import type { WorkspaceBundle } from '@/types'

export type SearchGroup = 'Documents' | 'Controls' | 'Findings' | 'Questionnaires' | 'Activity'

export type SearchHit = {
  id: string
  group: SearchGroup
  title: string
  meta: string
  href: string
}

function includes(value: string, query: string) {
  return value.toLowerCase().includes(query)
}

export function searchWorkspace(bundle: WorkspaceBundle, rawQuery: string): SearchHit[] {
  const query = rawQuery.trim().toLowerCase()
  if (query.length < 2) return []

  const hits: SearchHit[] = []
  const encoded = encodeURIComponent(rawQuery.trim())

  for (const document of bundle.documents) {
    const haystack = `${document.name} ${document.category} ${document.owner} ${document.id}`
    if (!includes(haystack, query)) continue
    hits.push({
      id: `doc-${document.id}`,
      group: 'Documents',
      title: document.name,
      meta: `${document.category} · ${document.version}`,
      href: `/evidence?focus=${encodeURIComponent(document.id)}&q=${encoded}`,
    })
  }

  for (const control of bundle.controls) {
    const haystack = `${control.id} ${control.title} ${control.framework} ${control.domain} ${control.description}`
    if (!includes(haystack, query)) continue
    hits.push({
      id: `control-${control.id}`,
      group: 'Controls',
      title: `${control.id} ${control.title}`,
      meta: `${control.framework} · ${control.domain}`,
      href: `/controls?focus=${encodeURIComponent(control.id)}&q=${encoded}`,
    })
  }

  for (const finding of bundle.findings) {
    const haystack = `${finding.id} ${finding.title} ${finding.owner} ${finding.summary}`
    if (!includes(haystack, query)) continue
    hits.push({
      id: `finding-${finding.id}`,
      group: 'Findings',
      title: finding.title,
      meta: `${finding.id} · ${finding.severity}`,
      href: `/findings?focus=${encodeURIComponent(finding.id)}&q=${encoded}`,
    })
  }

  for (const questionnaire of bundle.questionnaires) {
    const prompts = questionnaire.questions.map((question) => question.prompt).join(' ')
    const haystack = `${questionnaire.name} ${questionnaire.customer} ${prompts}`
    if (!includes(haystack, query)) continue
    hits.push({
      id: `q-${questionnaire.id}`,
      group: 'Questionnaires',
      title: questionnaire.name,
      meta: questionnaire.customer,
      href: `/questionnaires/${questionnaire.id}`,
    })
  }

  for (const event of bundle.activity) {
    const haystack = `${event.user} ${event.action} ${event.resource}`
    if (!includes(haystack, query)) continue
    hits.push({
      id: `act-${event.id}`,
      group: 'Activity',
      title: event.action,
      meta: `${event.user} · ${event.resource}`,
      href: `/activity?q=${encoded}`,
    })
  }

  return hits.slice(0, 12)
}
