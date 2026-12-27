import { setupServer } from 'msw/node'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'

export const server = setupServer(...handlers, ...assistantHandlers)
