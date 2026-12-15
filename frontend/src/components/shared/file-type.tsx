import { cn } from '@/lib/utils'
import type { DocumentType } from '@/types'

const styles: Record<DocumentType, string> = {
  pdf: 'bg-rose-50 text-rose-800',
  docx: 'bg-sky-50 text-sky-900',
  xlsx: 'bg-emerald-50 text-emerald-800',
  csv: 'bg-slate-100 text-slate-700',
  md: 'bg-amber-50 text-amber-900',
  other: 'bg-slate-100 text-slate-600',
}

const labels: Record<DocumentType, string> = {
  pdf: 'PDF',
  docx: 'DOC',
  xlsx: 'XLS',
  csv: 'CSV',
  md: 'MD',
  other: 'FILE',
}

export function FileType({ type }: { type: DocumentType }) {
  return (
    <span className={cn('inline-grid h-7 w-10 place-items-center rounded text-[10px] font-semibold', styles[type])}>
      {labels[type]}
    </span>
  )
}
