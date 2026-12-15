import { defaultProfile, seedBundles } from '@/data/mock'
import { findingStatusMeta } from '@/lib/labels'
import type {
  ActivityEvent,
  DocumentItem,
  FindingItem,
  Profile,
  QuestionItem,
  WorkspaceBundle,
  WorkspaceId,
} from '@/types'
import { createContext, useContext, useState, type ReactNode } from 'react'

type Toast = { id: string; message: string }
type NotificationPrefs = { reviews: boolean; assignments: boolean }
type QuestionPatch = Partial<Pick<QuestionItem, 'draft' | 'evidenceIds' | 'review'>>
type ActivityInput = Omit<ActivityEvent, 'id' | 'timestamp' | 'user'>

type WorkspaceContextValue = {
  workspaceId: WorkspaceId
  bundle: WorkspaceBundle
  sidebarCollapsed: boolean
  toggleSidebar: () => void
  mobileNavOpen: boolean
  setMobileNavOpen: (open: boolean) => void
  profile: Profile
  updateProfile: (profile: Profile) => void
  prefs: NotificationPrefs
  setPrefs: (prefs: NotificationPrefs) => void
  addDocument: (input: Omit<DocumentItem, 'id' | 'updatedAt' | 'sessionOnly'>) => void
  updateFinding: (id: string, patch: Partial<Pick<FindingItem, 'status' | 'progress'>>) => void
  updateQuestion: (questionnaireId: string, questionId: string, patch: QuestionPatch, activity?: ActivityInput) => void
  markNotificationRead: (id: string) => void
  markAllNotificationsRead: () => void
  resetWorkspaceData: () => void
  toasts: Toast[]
  pushToast: (message: string) => void
  dismissToast: (id: string) => void
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)

function withActivity(bundle: WorkspaceBundle, event: Omit<ActivityEvent, 'id' | 'timestamp'>): WorkspaceBundle {
  return {
    ...bundle,
    activity: [
      {
        id: `act-${crypto.randomUUID().slice(0, 8)}`,
        timestamp: new Date().toISOString(),
        ...event,
      },
      ...bundle.activity,
    ],
  }
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const workspaceId: WorkspaceId = 'northwind'
  const [bundles, setBundles] = useState(() => structuredClone(seedBundles))
  const [profile, setProfile] = useState<Profile>(defaultProfile)
  const [prefs, setPrefs] = useState<NotificationPrefs>({ reviews: true, assignments: true })
  const [toasts, setToasts] = useState<Toast[]>([])
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem('arkspace.sidebar') === 'collapsed'
    } catch {
      return false
    }
  })

  const bundle = bundles[workspaceId]

  function pushToast(message: string) {
    const id = crypto.randomUUID()
    setToasts((current) => [...current.slice(-2), { id, message }])
    window.setTimeout(() => {
      setToasts((current) => current.filter((toast) => toast.id !== id))
    }, 3600)
  }

  function dismissToast(id: string) {
    setToasts((current) => current.filter((toast) => toast.id !== id))
  }

  function toggleSidebar() {
    setSidebarCollapsed((current) => {
      const next = !current
      try {
        localStorage.setItem('arkspace.sidebar', next ? 'collapsed' : 'expanded')
      } catch {
        // Preference storage is optional.
      }
      return next
    })
  }

  function updateProfile(next: Profile) {
    setProfile(next)
    pushToast('Profile updated for this browser session.')
  }

  function addDocument(input: Omit<DocumentItem, 'id' | 'updatedAt' | 'sessionOnly'>) {
    const document: DocumentItem = {
      ...input,
      id: `doc-${crypto.randomUUID().slice(0, 8)}`,
      updatedAt: new Date().toISOString(),
      sessionOnly: true,
    }
    setBundles((current) => {
      const next = withActivity(
        { ...current[workspaceId], documents: [document, ...current[workspaceId].documents] },
        {
          user: profile.name,
          action: 'Added document in this browser session',
          resource: document.name,
          outcome: 'Success',
        },
      )
      return { ...current, [workspaceId]: next }
    })
    pushToast('Document added in this browser session. It was not uploaded or indexed.')
  }

  function updateFinding(id: string, patch: Partial<Pick<FindingItem, 'status' | 'progress'>>) {
    const existing = bundle.findings.find((item) => item.id === id)
    if (!existing) return
    const progress = patch.progress === undefined ? existing.progress : Math.max(0, Math.min(100, patch.progress))
    const nextFinding: FindingItem = { ...existing, ...patch, progress }
    setBundles((current) => {
      const currentBundle = current[workspaceId]
      const findings = currentBundle.findings.map((item) => (item.id === id ? nextFinding : item))
      const next = withActivity(
        { ...currentBundle, findings },
        {
          user: profile.name,
          action: `Updated finding to ${findingStatusMeta[nextFinding.status].label} (session only)`,
          resource: existing.id,
          outcome: 'Success',
        },
      )
      return { ...current, [workspaceId]: next }
    })
    pushToast('Finding updated in this browser session.')
  }

  function updateQuestion(
    questionnaireId: string,
    questionId: string,
    patch: QuestionPatch,
    activity?: ActivityInput,
  ) {
    setBundles((current) => {
      const currentBundle = current[workspaceId]
      const questionnaires = currentBundle.questionnaires.map((questionnaire) => {
        if (questionnaire.id !== questionnaireId) return questionnaire
        return {
          ...questionnaire,
          questions: questionnaire.questions.map((question) =>
            question.id === questionId ? { ...question, ...patch } : question,
          ),
        }
      })
      let next: WorkspaceBundle = { ...currentBundle, questionnaires }
      if (activity) {
        next = withActivity(next, { ...activity, user: profile.name })
      }
      return { ...current, [workspaceId]: next }
    })
  }

  function markNotificationRead(id: string) {
    setBundles((current) => {
      const currentBundle = current[workspaceId]
      return {
        ...current,
        [workspaceId]: {
          ...currentBundle,
          notifications: currentBundle.notifications.map((item) => (item.id === id ? { ...item, read: true } : item)),
        },
      }
    })
  }

  function markAllNotificationsRead() {
    setBundles((current) => {
      const currentBundle = current[workspaceId]
      return {
        ...current,
        [workspaceId]: {
          ...currentBundle,
          notifications: currentBundle.notifications.map((item) => ({ ...item, read: true })),
        },
      }
    })
  }

  function resetWorkspaceData() {
    setBundles((current) => ({
      ...current,
      [workspaceId]: structuredClone(seedBundles[workspaceId]),
    }))
    pushToast('Illustrative demo data was reset.')
  }

  const value: WorkspaceContextValue = {
    workspaceId,
    bundle,
    sidebarCollapsed,
    toggleSidebar,
    mobileNavOpen,
    setMobileNavOpen,
    profile,
    updateProfile,
    prefs,
    setPrefs,
    addDocument,
    updateFinding,
    updateQuestion,
    markNotificationRead,
    markAllNotificationsRead,
    resetWorkspaceData,
    toasts,
    pushToast,
    dismissToast,
  }

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace() {
  const value = useContext(WorkspaceContext)
  if (!value) throw new Error('useWorkspace must be used within WorkspaceProvider')
  return value
}
