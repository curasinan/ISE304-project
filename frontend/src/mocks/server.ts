import { setupServer } from 'msw/node'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'
import { reportHandlers } from './reports'

export const server = setupServer(...handlers, ...reportHandlers, ...assistantHandlers)
