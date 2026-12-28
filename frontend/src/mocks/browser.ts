import { setupWorker } from 'msw/browser'
import { adminHandlers } from './admin'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'
import { importHandlers } from './imports'
import { reportHandlers } from './reports'
import { teamHandlers } from './team'

// The AI analyst can use the real service while everything else stays on the mock API.
const mockAssistant = import.meta.env.VITE_MOCK_ASSISTANT !== 'false'

export const worker = setupWorker(
  ...handlers,
  ...adminHandlers,
  ...reportHandlers,
  ...teamHandlers,
  ...importHandlers,
  ...(mockAssistant ? assistantHandlers : []),
)
