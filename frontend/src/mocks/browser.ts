import { setupWorker } from 'msw/browser'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'
import { reportHandlers } from './reports'

// The AI analyst can use the real service while everything else stays on the mock API.
const mockAssistant = import.meta.env.VITE_MOCK_ASSISTANT !== 'false'

export const worker = setupWorker(...handlers, ...reportHandlers, ...(mockAssistant ? assistantHandlers : []))
