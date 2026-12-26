import { api } from './client'
import type { AssistantAnswer, AssistantQuestion } from './types'

/** The local model alone can take more than two minutes. */
export const ANSWER_TIMEOUT_MINUTES = 3

export async function askAssistant(question: AssistantQuestion) {
  const { data } = await api.post<AssistantAnswer>('/assistant/ask', question, {
    // The assistant is a service of its own beside the backend, so its path has no /api.
    baseURL: '/',
    timeout: ANSWER_TIMEOUT_MINUTES * 60_000,
  })
  return data
}
