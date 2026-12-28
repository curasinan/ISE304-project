import { setupServer } from 'msw/node'
import { adminHandlers } from './admin'
import { assistantHandlers } from './assistant'
import { handlers } from './handlers'
import { importHandlers } from './imports'
import { reportHandlers } from './reports'
import { scoutingHandlers } from './scouting'
import { teamHandlers } from './team'

export const server = setupServer(
  ...handlers,
  ...adminHandlers,
  ...reportHandlers,
  ...teamHandlers,
  ...importHandlers,
  ...scoutingHandlers,
  ...assistantHandlers,
)
