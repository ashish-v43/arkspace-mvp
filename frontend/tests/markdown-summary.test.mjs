import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
const { MarkdownSummary } = await vite.ssrLoadModule('/src/components/shared/markdown-summary.tsx')
after(() => vite.close())

const render = (content) => renderToStaticMarkup(MarkdownSummary({ content }))

test('renders supported headings and bold/italic emphasis', () => {
  const html = render('# Executive Summary\nA **bold** and *italic* observation.')
  assert.match(html, /<h1[^>]*>Executive Summary<\/h1>/)
  assert.match(html, /<strong[^>]*>bold<\/strong>/)
  assert.match(html, /<em>italic<\/em>/)
  assert.doesNotMatch(html, /\*\*|(?<!\*)\*(?!\*)/)
})

test('renders ordered and unordered lists', () => {
  const html = render('- First\n- **Second**\n\n1. One\n2. Two')
  assert.match(html, /<ul[^>]*>[\s\S]*<li>First<\/li>[\s\S]*<\/ul>/)
  assert.match(html, /<ol[^>]*>[\s\S]*<li>One<\/li>[\s\S]*<\/ol>/)
  assert.match(html, /<strong[^>]*>Second<\/strong>/)
})

test('renders tables with borders, responsive wrapper, and inline formatting', () => {
  const html = render('| Item | Value |\n| --- | --- |\n| **Users** | *Managed* |')
  assert.match(html, /<div[^>]*overflow-x-auto/)
  assert.match(html, /<table/)
  assert.match(html, /<th[^>]*>Item<\/th>/)
  assert.match(html, /<td[^>]*><strong[^>]*>Users<\/strong><\/td>/)
  assert.match(html, /<td[^>]*><em>Managed<\/em><\/td>/)
})

test('treats raw HTML as escaped text and preserves line breaks', () => {
  const html = render('<script>alert(1)</script>\nsecond line')
  assert.doesNotMatch(html, /<script>/)
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/)
  assert.match(html, /<br\s*\/>second line/)
})
