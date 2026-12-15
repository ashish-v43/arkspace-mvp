import type { ReactNode } from 'react'

function inline(text: string): ReactNode[] {
  const pattern = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|_[^_\n]+_)/g
  const nodes: ReactNode[] = []
  let cursor = 0
  let match: RegExpExecArray | null
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > cursor) nodes.push(text.slice(cursor, match.index))
    const token = match[0]
    const strong = token.startsWith('**') || token.startsWith('__')
    const content = token.slice(strong ? 2 : 1, strong ? -2 : -1)
    nodes.push(strong
      ? <strong key={match.index} className="font-semibold text-slate-900">{content}</strong>
      : <em key={match.index}>{content}</em>)
    cursor = match.index + token.length
  }
  if (cursor < text.length) nodes.push(text.slice(cursor))
  return nodes
}

function tableCells(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split(/(?<!\\)\|/).map((cell) => cell.replace(/\\\|/g, '|').trim())
}

function isTableSeparator(line: string): boolean {
  const cells = tableCells(line)
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell))
}

export function MarkdownSummary({ content }: { content: string }) {
  const lines = content.replace(/\r\n?/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index]
    if (!line.trim()) { index++; continue }

    const heading = /^(#{1,3})\s+(.+?)\s*#*\s*$/.exec(line)
    if (heading) {
      const level = heading[1].length
      const Tag = (`h${level}`) as 'h1' | 'h2' | 'h3'
      const classes = level === 1 ? 'text-lg font-semibold' : level === 2 ? 'text-base font-semibold' : 'text-sm font-semibold'
      blocks.push(<Tag key={`h-${index}`} className={`${classes} text-slate-900`}>{inline(heading[2])}</Tag>)
      index++
      continue
    }

    if (index + 1 < lines.length && line.includes('|') && isTableSeparator(lines[index + 1])) {
      const headers = tableCells(line)
      index += 2
      const rows: string[][] = []
      while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
        rows.push(tableCells(lines[index]))
        index++
      }
      blocks.push(
        <div key={`table-${index}`} className="max-w-full overflow-x-auto rounded-md border border-slate-200">
          <table className="w-full min-w-max border-collapse text-left text-sm">
            <thead className="bg-slate-50"><tr>{headers.map((cell, cellIndex) => <th key={cellIndex} className="border-b border-slate-200 px-3 py-2 font-semibold text-slate-800">{inline(cell)}</th>)}</tr></thead>
            <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex} className="odd:bg-white even:bg-slate-50/60">
              {headers.map((_, cellIndex) => <td key={cellIndex} className="border-b border-slate-100 px-3 py-2 align-top">{inline(row[cellIndex] ?? '')}</td>)}
            </tr>)}</tbody>
          </table>
        </div>,
      )
      continue
    }

    const listMatch = /^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/.exec(line)
    if (listMatch) {
      const ordered = Boolean(listMatch[2])
      const items: string[] = []
      while (index < lines.length) {
        const item = /^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/.exec(lines[index])
        if (!item || Boolean(item[2]) !== ordered) break
        items.push(item[3])
        index++
      }
      const List = ordered ? 'ol' : 'ul'
      blocks.push(<List key={`list-${index}`} className={`${ordered ? 'list-decimal' : 'list-disc'} space-y-1 pl-6`}>
        {items.map((item, itemIndex) => <li key={itemIndex}>{inline(item)}</li>)}
      </List>)
      continue
    }

    const paragraph: string[] = [line]
    index++
    while (index < lines.length && lines[index].trim() &&
      !/^#{1,3}\s+/.test(lines[index]) &&
      !/^\s*(?:[-+*]|\d+[.)])\s+/.test(lines[index]) &&
      !(lines[index].includes('|') && index + 1 < lines.length && isTableSeparator(lines[index + 1]))) {
      paragraph.push(lines[index])
      index++
    }
    blocks.push(<p key={`p-${index}`}>{paragraph.map((part, partIndex) => <span key={partIndex}>{partIndex > 0 ? <br /> : null}{inline(part)}</span>)}</p>)
  }

  return <div className="max-w-full space-y-3 break-words [overflow-wrap:anywhere]">{blocks}</div>
}
