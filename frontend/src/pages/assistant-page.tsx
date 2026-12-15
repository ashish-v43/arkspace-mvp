import { Card, PageHeader, StatusNotice } from '@/components/shared/page'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/inputs'
import { ApiError, askQuestion, type AskResponse } from '@/lib/api'
import { suggestedQuestions } from '@/lib/assistant'
import { Bot, LoaderCircle, Send, UserRound } from 'lucide-react'
import { useState } from 'react'

type Message = {
  id: number
  question: string
  pending: boolean
  reply?: AskResponse
  error?: string
}

export function AssistantPage() {
  const [question, setQuestion] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [asking, setAsking] = useState(false)

  async function submit(nextQuestion = question) {
    const trimmed = nextQuestion.trim()
    if (!trimmed) {
      setFormError('Enter a question before sending.')
      return
    }
    if (trimmed.length < 3) {
      setFormError('Enter at least 3 characters.')
      return
    }
    if (trimmed.length > 2000) {
      setFormError('Questions must be 2,000 characters or fewer.')
      return
    }
    if (asking) return

    const id = Date.now()
    setFormError(null)
    setQuestion('')
    setAsking(true)
    setMessages((current) => [...current, { id, question: trimmed, pending: true }])
    try {
      const reply = await askQuestion(trimmed)
      setMessages((current) => current.map((message) => (message.id === id ? { ...message, pending: false, reply } : message)))
    } catch (cause: unknown) {
      const error = cause instanceof ApiError ? cause.message : 'The assistant could not answer that question.'
      setMessages((current) => current.map((message) => (message.id === id ? { ...message, pending: false, error } : message)))
    } finally {
      setAsking(false)
    }
  }

  return (
    <>
      <PageHeader
        title="AI assistant"
        description="Ask a question about indexed documents. Answers are generated from retrieved evidence and include source citations."
      />
      <div className="grid gap-5 lg:grid-cols-[1fr_280px]">
        <Card className="flex min-h-[560px] flex-col">
          <div className="flex items-center gap-2 border-b border-slate-200 px-5 py-4">
            <Bot className="h-4 w-4 text-slate-600" />
            <h2 className="text-sm font-semibold text-slate-900">Conversation</h2>
            <Badge className="ml-auto" tone="info">
              Grounded
            </Badge>
          </div>
          <div className="flex-1 space-y-5 p-5">
            {messages.length === 0 ? (
              <div className="flex h-full min-h-72 items-center justify-center text-center">
                <div>
                  <Bot className="mx-auto h-8 w-8 text-slate-400" />
                  <p className="mt-3 text-sm font-medium text-slate-700">Ask about an indexed document</p>
                  <p className="mt-1 max-w-md text-sm text-slate-500">
                    The assistant answers only from retrieved evidence. If the documents do not contain enough support, it abstains.
                  </p>
                </div>
              </div>
            ) : (
              messages.map((message) => (
                <div key={message.id} className="space-y-3">
                  <div className="ml-auto flex max-w-[85%] gap-2">
                    <div className="rounded-lg bg-navy-900 px-3 py-2 text-sm leading-5 text-white">{message.question}</div>
                    <UserRound className="mt-1 h-4 w-4 shrink-0 text-slate-500" />
                  </div>
                  <div className="flex max-w-[92%] gap-2">
                    <Bot className="mt-1 h-4 w-4 shrink-0 text-slate-500" />
                    <div className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-slate-50 p-3">
                      {message.pending ? (
                        <p className="flex items-center gap-2 text-sm text-slate-600" role="status">
                          <LoaderCircle className="h-4 w-4 animate-spin" />
                          Retrieving evidence and generating an answer…
                        </p>
                      ) : null}
                      {message.error ? <StatusNotice tone="error">{message.error}</StatusNotice> : null}
                      {message.reply ? <AnswerBody reply={message.reply} /> : null}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
          <form
            className="border-t border-slate-200 p-4"
            onSubmit={(event) => {
              event.preventDefault()
              void submit()
            }}
          >
            <label className="sr-only" htmlFor="question">
              Ask a question
            </label>
            <div className="flex gap-3">
              <Textarea
                id="question"
                rows={2}
                value={question}
                onChange={(event) => {
                  setQuestion(event.target.value)
                  if (formError) setFormError(null)
                }}
                placeholder="Ask about an indexed document…"
                disabled={asking}
              />
              <Button type="submit" className="self-end" disabled={asking || !question.trim()}>
                {asking ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                Send
              </Button>
            </div>
            {formError ? <p className="mt-2 text-sm text-rose-700">{formError}</p> : null}
          </form>
        </Card>
        <Card className="h-fit p-4">
          <h2 className="text-sm font-semibold text-slate-900">Suggested questions</h2>
          <p className="mt-1 text-sm text-slate-500">Sent to the ArkSpace API. The last question is expected to abstain.</p>
          <div className="mt-4 space-y-2">
            {suggestedQuestions.map((item) => (
              <button
                key={item}
                type="button"
                disabled={asking}
                onClick={() => void submit(item)}
                className="w-full rounded-md border border-slate-200 px-3 py-2 text-left text-sm text-slate-700 hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
              >
                {item}
              </button>
            ))}
          </div>
        </Card>
      </div>
    </>
  )
}

function AnswerBody({ reply }: { reply: AskResponse }) {
  return (
    <>
      <div className="mb-2 flex items-center gap-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Generated answer</p>
        {reply.abstained ? <Badge tone="warn">Insufficient evidence</Badge> : null}
      </div>
      <p className="whitespace-pre-line text-sm leading-6 text-slate-700">{reply.answer}</p>
      {reply.abstained ? (
        <p className="mt-3 text-xs leading-5 text-slate-500">
          The assistant did not answer because the indexed documents do not contain enough supporting evidence.
        </p>
      ) : reply.citations.length > 0 ? (
        <div className="mt-3 border-t border-slate-200 pt-3">
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Sources</p>
          <div className="space-y-2">
            {reply.citations.map((citation) => (
              <div key={`${citation.document_id}-${citation.chunk_id}`} className="rounded border border-slate-200 bg-white px-2.5 py-2">
                <p className="text-sm font-medium text-slate-800">{citation.filename}</p>
                <p className="text-xs text-slate-500">Page {citation.page}</p>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <p className="mt-3 text-xs leading-5 text-slate-500">This answer did not include a source citation.</p>
      )}
    </>
  )
}
