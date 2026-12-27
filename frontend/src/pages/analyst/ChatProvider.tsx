import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react'
import { askAssistant } from '../../api/assistant'
import { toApiError } from '../../api/client'
import type { AssistantQuestion } from '../../api/types'
import { ChatContext, type ChatContextValue, type ChatEntry } from './ChatContext'

const NO_ENTRIES: ChatEntry[] = []

const keyOf = (teamId: string, matchId: string) => `${teamId}/${matchId}`

/**
 * Keeps the conversations while the user opens other pages. They are only in memory, because the assistant stores none:
 * signing out or loading the page again ends them.
 */
export function ChatProvider({ children }: { children: ReactNode }) {
  const [chats, setChats] = useState<Record<string, ChatEntry[]>>({})
  const [lastMatchId, setLastMatchId] = useState<string | null>(null)
  const nextId = useRef(1)

  const send = useCallback(async (question: AssistantQuestion, id: number) => {
    const key = keyOf(question.team_id, question.match_id)
    const askedAt = Date.now()
    // After "New session" the entry is gone, and a late answer is dropped with it.
    const finish = (result: Partial<ChatEntry>) =>
      setChats((current) => ({
        ...current,
        [key]: (current[key] ?? []).map((entry) => (entry.id === id ? { ...entry, ...result } : entry)),
      }))

    finish({ askedAt, error: undefined })
    try {
      const answer = await askAssistant(question)
      finish({ answer, seconds: (Date.now() - askedAt) / 1000 })
    } catch (error) {
      finish({ error: toApiError(error) })
    }
  }, [])

  const ask = useCallback(
    (question: AssistantQuestion) => {
      const id = nextId.current++
      const key = keyOf(question.team_id, question.match_id)
      const entry = { id, question: question.question, askedAt: Date.now() }
      setLastMatchId(question.match_id)
      setChats((current) => ({ ...current, [key]: [...(current[key] ?? []), entry] }))
      void send(question, id)
    },
    [send],
  )

  const startNewSession = useCallback((teamId: string, matchId: string) => {
    setChats((current) => ({ ...current, [keyOf(teamId, matchId)]: [] }))
  }, [])

  const value = useMemo<ChatContextValue>(
    () => ({
      conversation: (teamId, matchId) => chats[keyOf(teamId, matchId)] ?? NO_ENTRIES,
      lastMatchId,
      ask,
      askAgain: (question, id) => void send(question, id),
      startNewSession,
    }),
    [chats, lastMatchId, ask, send, startNewSession],
  )

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}
