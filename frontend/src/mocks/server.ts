import { setupServer } from 'msw/node'
import { adminHandlers } from './admin'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'

export const server = setupServer(...handlers, ...adminHandlers, ...assistantHandlers)
