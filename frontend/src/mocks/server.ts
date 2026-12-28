import { setupServer } from 'msw/node'
import { adminHandlers } from './admin'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'
import { reportHandlers } from './reports'
import { teamHandlers } from './team'

export const server = setupServer(...handlers, ...adminHandlers, ...reportHandlers, ...teamHandlers, ...assistantHandlers)
