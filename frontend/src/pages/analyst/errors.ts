import { ANSWER_TIMEOUT_MINUTES } from '../../api/assistant'
import type { ApiErrorBody } from '../../api/types'

interface ErrorText {
  text: string
  /** The same question can be answered later. */
  canAskAgain: boolean
}

/** The text for an error code of the assistant (docs/contracts.md, section 5). */
export function errorText({ code, message }: ApiErrorBody, teamName: string): ErrorText {
  switch (code) {
    case 'quota_exceeded':
      return {
        text: `The monthly AI quota of ${teamName} is used up. An administrator can change it.`,
        canAskAgain: true,
      }
    case 'forbidden':
      return {
        text: 'You cannot ask about this match. The match has to be in the library of your team, and only coaches and analysts can ask.',
        canAskAgain: false,
      }
    case 'input_too_large':
    case 'request_too_large':
      return { text: 'This question is too long. Ask a shorter one.', canAskAgain: false }
    case 'invalid_request':
      return { text: 'This question could not be read. Write it in other words.', canAskAgain: false }
    case 'ungrounded_answer':
      return {
        text: 'The answer had a number that is not in the statistics of the match, so it is not shown. Other words can help.',
        canAskAgain: true,
      }
    case 'provider_rejected':
      return { text: 'The language model did not accept this question, so there is no answer.', canAskAgain: true }
    case 'all_models_failed':
      return { text: 'No language model can answer at the moment. Try again in a few minutes.', canAskAgain: true }
    case 'metrics_unavailable':
      return { text: 'The statistics of the match cannot be read at the moment. Try again in a few minutes.', canAskAgain: true }
    case 'timeout':
      return {
        text: `There was no answer within ${ANSWER_TIMEOUT_MINUTES} minutes. The question may still count towards the AI quota of the team.`,
        canAskAgain: true,
      }
    default:
      return { text: message, canAskAgain: true }
  }
}
