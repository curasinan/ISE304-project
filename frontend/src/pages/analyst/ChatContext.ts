import { createContext, useContext } from 'react'
import type { ApiErrorBody, AssistantAnswer, AssistantQuestion } from '../../api/types'

/** One question and what came back; without `answer` and `error` the assistant is still working. */
export interface ChatEntry {
  id: number
  question: string
  askedAt: number
  answer?: AssistantAnswer
  /** Seconds until the answer was there. */
  seconds?: number
  error?: ApiErrorBody
}

export interface ChatContextValue {
  /** The conversation of this session about one match (FR-27). */
  conversation: (teamId: string, matchId: string) => ChatEntry[]
  /** The match of the last question. */
  lastMatchId: string | null
  ask: (question: AssistantQuestion) => void
  /** Sends a question again that ended with an error. */
  askAgain: (question: AssistantQuestion, id: number) => void
  startNewSession: (teamId: string, matchId: string) => void
}

export const ChatContext = createContext<ChatContextValue | null>(null)

export function useChat() {
  const value = useContext(ChatContext)
  if (!value) throw new Error('useChat must be used inside ChatProvider')
  return value
}
