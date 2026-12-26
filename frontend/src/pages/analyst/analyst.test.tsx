import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { AxiosError } from 'axios'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../api/client'
import type { AssistantAnswer, AssistantQuestion } from '../../api/types'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'

const PAGE = '/analyst?match=match-kadikoy'
const ASK = '*/assistant/ask'

const ANSWER: AssistantAnswer = {
  request_id: 'request-1',
  answer: 'ITU Football pressed with a PPDA of 9.8.',
  status: 'answered',
  used_stats: [
    { id: 'ppda', name: 'PPDA', value: 9.8, unit: '', match_id: 'match-kadikoy', team: 'ITU Football', player: null },
  ],
  used_tools: ['team_metrics'],
  model: 'claude-sonnet-5-6',
  fallback_used: false,
}

const answerWith = (changes: Partial<AssistantAnswer>) =>
  server.use(http.post(ASK, () => HttpResponse.json({ ...ANSWER, ...changes })))

const failWith = (status: number, code: string) =>
  server.use(http.post(ASK, () => HttpResponse.json({ error: { code, message: 'Text of the service.' } }, { status })))

const question = () => screen.findByLabelText('Your question')
const conversation = () => within(screen.getByRole('log', { name: 'Conversation' }))

async function open(path = PAGE, as = 'user-murat') {
  const user = renderApp(path, { as })
  await question()
  return user
}

type TestUser = Awaited<ReturnType<typeof open>>

async function ask(user: TestUser, text: string) {
  await user.type(await question(), `${text}{Enter}`)
}

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('asking', () => {
  it('needs a match before a question', async () => {
    const user = await open('/analyst')
    expect(await question()).toBeDisabled()
    expect(screen.getByText(/Choose a match first/)).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Match'), 'ITU Football – Kadıköy United · 2026-12-06')
    expect(await question()).toBeEnabled()
    expect(screen.getByText('Sample data')).toBeInTheDocument()
  })

  it('sends the team, the match and the question, and nothing else', async () => {
    let sent: AssistantQuestion | undefined
    let token: string | null = null
    server.use(
      http.post(ASK, async ({ request }) => {
        sent = (await request.json()) as AssistantQuestion
        token = request.headers.get('Authorization')
        return HttpResponse.json(ANSWER)
      }),
    )
    const user = await open()
    await ask(user, '  What was our PPDA?  ')
    expect(await screen.findByText(ANSWER.answer)).toBeInTheDocument()
    expect(sent).toEqual({ team_id: 'team-itu', match_id: 'match-kadikoy', question: 'What was our PPDA?' })
    expect(token).toBe('Bearer mock-token-user-murat')
    expect(await question()).toHaveValue('')
  })

  it('puts a suggested question into the field without sending it', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: /better chances/ }))
    expect(await question()).toHaveValue('Which team had the better chances (xG)?')
    expect(await question()).toHaveFocus()
    expect(conversation().queryByRole('listitem')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByRole('table', { name: 'Statistics used' })).toBeInTheDocument()
    expect(screen.getByText('Sample answer')).toBeInTheDocument()
  })

  it('does not send an empty question, and Shift+Enter starts a new line', async () => {
    const user = await open()
    await user.type(await question(), '   {Enter}')
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    expect(conversation().queryByRole('listitem')).not.toBeInTheDocument()
    await user.clear(await question())
    await user.type(await question(), 'one{Shift>}{Enter}{/Shift}two')
    expect(await question()).toHaveValue('one\ntwo')
  })

  it('shows that the assistant works, and takes one question at a time', async () => {
    let release = () => {}
    const waiting = new Promise<void>((resolve) => (release = resolve))
    server.use(
      http.post(ASK, async () => {
        await waiting
        return HttpResponse.json(ANSWER)
      }),
    )
    const user = await open()
    await ask(user, 'What was our PPDA?')
    expect(screen.getByText(/The assistant is working/)).toBeInTheDocument()
    await user.type(await question(), 'Next question')
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    release()
    expect(await screen.findByText(ANSWER.answer)).toBeInTheDocument()
    expect(screen.queryByText(/The assistant is working/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled()
  })

  it('explains a long wait', async () => {
    server.use(http.post(ASK, () => new Promise<never>(() => {})))
    await open()
    vi.useFakeTimers()
    fireEvent.change(screen.getByLabelText('Your question'), { target: { value: 'PPDA?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.queryByText(/longer than usual/)).not.toBeInTheDocument()
    act(() => vi.advanceTimersByTime(11_000))
    expect(screen.getByText(/longer than usual/)).toBeInTheDocument()
  })
})

describe('answers', () => {
  it('lists the statistics and links those that have a view', async () => {
    answerWith({
      used_stats: [
        ...ANSWER.used_stats,
        { id: 'xg', name: 'xG', value: 0.7, unit: '', match_id: 'match-kadikoy', team: 'ITU Football', player: 'Barış Güneş' },
        { id: 'field_tilt', name: 'Field tilt', value: 57.3, unit: '%', match_id: 'match-kadikoy', team: null, player: null },
        { id: 'distance', name: 'Distance', value: 9, unit: 'km', match_id: 'match-kadikoy', team: null, player: 'Can Aydın' },
      ],
    })
    const user = await open()
    await ask(user, 'PPDA?')
    const rows = within(await screen.findByRole('table', { name: 'Statistics used' })).getAllByRole('row')
    const text = rows.slice(1).map((row) => [...row.children].map((cell) => cell.textContent))
    const match = 'ITU Football – Kadıköy United · 2026-12-06'
    expect(text).toEqual([
      ['PPDA', 'ITU Football', '9.8', match],
      ['xG', 'Barış Güneş (ITU Football)', '0.7', match],
      ['Field tilt', '–', '57.3%', match],
      ['Distance', 'Can Aydın', '9 km', match],
    ])
    expect(screen.getByText('Claude')).toBeInTheDocument()
    expect(screen.queryByText('Sample answer')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'PPDA' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'xG' }))
    expect(await screen.findByRole('group', { name: 'Shot map' })).toBeInTheDocument()
  })

  it('shows Markdown and HTML as plain text', async () => {
    answerWith({ answer: '**bold** <img src=x onerror=alert(1)>' })
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByText('**bold** <img src=x onerror=alert(1)>')).toBeInTheDocument()
    expect(conversation().queryByRole('img')).not.toBeInTheDocument()
  })

  it('marks an answer of the local model', async () => {
    answerWith({ model: 'llama3.1:8b', fallback_used: true })
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByText('Local model (fallback)')).toBeInTheDocument()
    expect(screen.queryByText('Claude')).not.toBeInTheDocument()
  })

  it('says what is missing when there are no data', async () => {
    const user = await open()
    await ask(user, 'How many kilometres did Can Aydın run?')
    expect(await screen.findByText(/event data only/)).toBeInTheDocument()
    expect(screen.getByText('No data')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('has its own text for a refused question', async () => {
    answerWith({ status: 'refused', answer: 'Fixed text of the service.', used_stats: [], used_tools: [] })
    const user = await open()
    await ask(user, 'What will the weather be like?')
    expect(await screen.findByText(/I cannot answer this question .* Ask about possession/)).toBeInTheDocument()
    expect(screen.getByText('Not answered')).toBeInTheDocument()
    expect(screen.queryByText('Fixed text of the service.')).not.toBeInTheDocument()
  })
})

describe('errors', () => {
  it.each([
    [403, 'forbidden', /cannot ask about this match/, false],
    [413, 'input_too_large', /too long/, false],
    [422, 'invalid_request', /could not be read/, false],
    [500, 'internal_error', /Text of the service/, true],
    [502, 'provider_rejected', /did not accept this question/, true],
    [502, 'ungrounded_answer', /not in the statistics of the match/, true],
    [503, 'all_models_failed', /No language model can answer/, true],
    [503, 'metrics_unavailable', /statistics of the match cannot be read/, true],
  ])('explains %i %s', async (status, code, text, canAskAgain) => {
    failWith(status, code)
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    expect(screen.queryAllByRole('button', { name: 'Ask again' })).toHaveLength(canAskAgain ? 1 : 0)
  })

  it('asks again in the same place', async () => {
    server.use(
      http.post(ASK, () => HttpResponse.json({ error: { code: 'all_models_failed', message: '' } }, { status: 503 }), {
        once: true,
      }),
    )
    const user = await open()
    await ask(user, 'PPDA?')
    await user.click(await screen.findByRole('button', { name: 'Ask again' }))
    expect(await screen.findByRole('table', { name: 'Statistics used' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(conversation().getAllByRole('listitem')).toHaveLength(1)
  })

  it('closes the field when the quota is used up', async () => {
    failWith(402, 'quota_exceeded')
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The monthly AI quota of ITU Football is used up. An administrator can change it.',
    )
    expect(await question()).toBeDisabled()
  })

  it('returns to sign-in when the token is not accepted', async () => {
    failWith(401, 'invalid_credentials')
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('stops waiting after three minutes', async () => {
    const post = vi.spyOn(api, 'post').mockRejectedValue(new AxiosError('timeout', AxiosError.ECONNABORTED))
    const user = await open()
    await ask(user, 'PPDA?')
    expect(await screen.findByRole('alert')).toHaveTextContent('There was no answer within 3 minutes.')
    expect(post.mock.calls[0][2]).toMatchObject({ timeout: 180_000 })
  })
})

describe('session', () => {
  it('keeps the conversation of each match while other pages are open', async () => {
    const user = await open()
    await ask(user, 'How did we press?')
    await screen.findByRole('table')
    await user.selectOptions(screen.getByLabelText('Match'), 'Moda Athletic – ITU Football · 2026-11-22')
    expect(screen.getByText(/Ask your first question/)).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Matches' }))
    await screen.findByRole('heading', { name: 'Matches' })
    await user.click(screen.getByRole('link', { name: 'AI analyst' }))
    expect(await screen.findByText('How did we press?')).toBeInTheDocument()
  })

  it('starts a new session and drops an answer that comes too late', async () => {
    let release = () => {}
    let answered = false
    const waiting = new Promise<void>((resolve) => (release = resolve))
    server.use(
      http.post(ASK, async () => {
        await waiting
        answered = true
        return HttpResponse.json(ANSWER)
      }),
    )
    const user = await open()
    await ask(user, 'PPDA?')
    await user.click(screen.getByRole('button', { name: 'New session' }))
    release()
    await waitFor(() => expect(answered).toBe(true))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.getByText(/Ask your first question/)).toBeInTheDocument()
    expect(screen.queryByText(ANSWER.answer)).not.toBeInTheDocument()
  })

  it('opens from a match with that match chosen', async () => {
    const user = renderApp('/matches/match-moda/shots', { as: 'user-selin' })
    await user.click(await screen.findByRole('link', { name: 'Ask the AI analyst' }))
    expect(await screen.findByLabelText('Match')).toHaveDisplayValue('Moda Athletic – ITU Football · 2026-11-22')
  })
})

describe('access and matches', () => {
  it('is not for players', async () => {
    renderApp(PAGE, { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })

  it('does not offer the assistant to a player in a match', async () => {
    renderApp('/matches/match-kadikoy', { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Ask the AI analyst' })).not.toBeInTheDocument()
  })

  it('says when the season has no matches', async () => {
    server.use(http.get('*/api/matches', () => HttpResponse.json([])))
    await open('/analyst')
    expect(screen.getByText(/no matches in this season/)).toBeInTheDocument()
  })

  it('loads the matches again after an error', async () => {
    server.use(http.get('*/api/matches', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp('/analyst', { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await question()).toBeInTheDocument()
  })
})

describe('sample answers', () => {
  it.each([
    ['Compare our pressing', /9\.8 .* 13\.4/, 2],
    ['Which team had the better chances?', /The xG was 1\.62 for ITU Football and 2\.48 for Kadıköy United/, 2],
    ['How many shots did we take?', /shots 14, shots on target 6, goals 2/, 3],
    ['Which team had more field tilt?', /57\.3% .* 42\.7%/, 2],
    ['How did Barış Güneş play?', /shots 3, goals 1, xG 0\.56/, 3],
  ])('%s', async (text, expected, statistics) => {
    const user = await open()
    await ask(user, text)
    expect(await conversation().findByText(expected)).toBeInTheDocument()
    expect(screen.getAllByRole('row')).toHaveLength(statistics + 1)
  })

  it.each([
    ['match-kadikoy', 'What was our possession?', /no data about passes/],
    ['match-kadikoy', 'How did we press in the second half?', /no values for a half/],
    ['match-moda', 'What was our xG?', /not computed yet/],
    ['match-moda', 'How did Barış Güneş play?', /not computed yet/],
    ['match-kadikoy', 'Who wins the league?', /I cannot answer this question/],
  ])('has no numbers in %s for: %s', async (match, text, expected) => {
    const user = await open(`/analyst?match=${match}`)
    await ask(user, text)
    expect(await conversation().findByText(expected)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('gives an error for its test words', async () => {
    const user = await open()
    await ask(user, '#models')
    expect(await screen.findByRole('alert')).toHaveTextContent('No language model can answer')
  })
})
