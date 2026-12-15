import type { DocumentType } from '@/types'
import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export const fieldClass =
  'w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm text-slate-900 shadow-sm outline-none focus-visible:border-slate-500 focus-visible:ring-2 focus-visible:ring-slate-400/40'

export function inferDocumentType(filename: string): DocumentType {
  const extension = filename.split('.').pop()?.toLowerCase()
  if (extension === 'pdf') return 'pdf'
  if (extension === 'doc' || extension === 'docx') return 'docx'
  if (extension === 'xls' || extension === 'xlsx') return 'xlsx'
  if (extension === 'csv') return 'csv'
  if (extension === 'md') return 'md'
  return 'other'
}
