import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
const { ProcessingStatusBadge } = await vite.ssrLoadModule('/src/components/shared/status-badge.tsx')
const { documentStatusFilters, filterDocumentsByStatus } = await vite.ssrLoadModule('/src/pages/evidence-page.tsx')
after(() => vite.close())

test('status filter options preserve existing statuses and label pending deletion', () => {
  assert.deepEqual(documentStatusFilters, [
    { value: 'all', label: 'All statuses' },
    { value: 'uploaded', label: 'Uploaded' },
    { value: 'indexed', label: 'Indexed' },
    { value: 'failed', label: 'Failed' },
    { value: 'deleting', label: 'Deletion pending' },
  ])
})

test('deleting status filter returns only documents with pending deletion', () => {
  const documents = [
    { id: '1', filename: 'one.pdf', processing_status: 'uploaded' },
    { id: '2', filename: 'two.pdf', processing_status: 'deleting' },
    { id: '3', filename: 'three.pdf', processing_status: 'deleting' },
  ]

  assert.deepEqual(
    filterDocumentsByStatus(documents, 'deleting').map((document) => document.id),
    ['2', '3'],
  )
  assert.deepEqual(
    filterDocumentsByStatus(documents, 'deleting', 'three').map((document) => document.id),
    ['3'],
  )
})

test('deleting status badge displays Deletion pending', () => {
  const html = renderToStaticMarkup(ProcessingStatusBadge({ status: 'deleting' }))
  assert.match(html, /Deletion pending/)
})
