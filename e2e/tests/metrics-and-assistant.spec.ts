import { expect, test, type Page } from '@playwright/test'

// UI tests for viewing the metrics of a match (UC-06, UC-08) and for asking the AI analyst (UC-11).
// They run against the web client with its mock API (frontend/.env.development), so they need no backend.
// The mock matches and the prepared answers are in frontend/src/mocks.
const PASSWORD = 'tacticlens1'
const COACH = 'murat.kaya@itu.edu.tr'
const PLAYER = 'can.aydin@itu.edu.tr'

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('E-mail address').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/matches$/)
}

async function openKadikoyMatch(page: Page) {
  await page.getByRole('link', { name: /Kadıköy United/ }).click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Kadıköy United')
}

async function ask(page: Page, question: string) {
  await page.getByLabel('Your question').fill(question)
  await page.getByRole('button', { name: 'Send' }).click()
}

test.describe('UC-06 View match metrics, UC-08 View shot map and heatmap with xG', () => {
  test('BB-47 UC-06 main flow, step 1: a coach opens a match from the match list', async ({ page }) => {
    await signIn(page, COACH)
    await openKadikoyMatch(page)
    const header = page.getByRole('heading', { level: 1 })
    await expect(header).toContainText('ITU Football')
    await expect(header).toContainText('2 – 1')
    await expect(page.getByRole('navigation', { name: 'Match' }).getByRole('link')).toHaveText([
      'Overview',
      'Shots & xG',
      'Heatmaps',
      'Passing',
      'Compare',
    ])
  })

  test('BB-48 UC-08 main flow, steps 1-3: the Shots tab shows the shot map and the team totals', async ({ page }) => {
    await signIn(page, COACH)
    await openKadikoyMatch(page)
    await page.getByRole('link', { name: 'Shots & xG' }).click()

    await expect(page).toHaveURL(/\/matches\/match-kadikoy\/shots$/)
    const totals = page.getByRole('table').filter({ hasText: 'Shots (on target)' })
    await expect(totals.getByRole('columnheader', { name: 'ITU Football' })).toBeVisible()
    await expect(totals.getByRole('columnheader', { name: 'Kadıköy United' })).toBeVisible()
    // The goals of both teams are the score of the match.
    await expect(totals.getByRole('row', { name: /^Goals/ })).toContainText('2')
    await expect(totals.getByRole('row', { name: /^Goals/ })).toContainText('1')
  })

  test('BB-49 UC-08 main flow, steps 4-5: choosing a team updates the totals', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/matches/match-kadikoy/shots')
    const totals = page.getByRole('table').filter({ hasText: 'Shots (on target)' })
    const goals = totals.getByRole('row', { name: /^Goals/ })
    await expect(goals.getByRole('cell').nth(0)).toHaveText('2')
    await expect(goals.getByRole('cell').nth(1)).toHaveText('1')

    await page.getByLabel('Team', { exact: true }).selectOption({ label: 'Kadıköy United' })

    // The other team is hidden in the totals.
    await expect(goals.getByRole('cell').nth(0)).toHaveText('–')
    await expect(goals.getByRole('cell').nth(1)).toHaveText('1')
  })

  test('BB-50 UC-08 main flow, steps 6-7: the Heatmaps tab draws the heatmap of a team', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/matches/match-kadikoy/shots')
    await page.getByRole('link', { name: 'Heatmaps' }).click()
    await expect(page).toHaveURL(/\/matches\/match-kadikoy\/heatmaps$/)
    await expect(page.getByRole('group', { name: /^Heatmap of / }).first()).toBeVisible()
  })

  test('BB-51 FR-04, UC-06 alternative flow A2: a player sees only the overview of a match', async ({ page }) => {
    await signIn(page, PLAYER)
    await page.getByRole('link', { name: /Kadıköy United/ }).click()
    await expect(page.getByRole('navigation', { name: 'Match' }).getByRole('link')).toHaveText(['Overview'])
    await expect(page.getByRole('link', { name: 'Ask the AI analyst' })).toHaveCount(0)
  })
})

test.describe('UC-11 Ask the AI analyst a tactical question', () => {
  test('BB-52 main flow, steps 1-6: a question about pressing gets an answer with its statistics', async ({ page }) => {
    await signIn(page, COACH)
    await page.getByRole('link', { name: 'AI analyst' }).click()
    await page.getByLabel('Match').selectOption({ label: 'ITU Football – Kadıköy United · 2026-12-06' })

    await ask(page, 'How intensively did we press compared with the opponent?')

    const log = page.getByRole('log', { name: 'Conversation' })
    await expect(log).toContainText('ITU Football pressed more intensively', { timeout: 15_000 })
    const used = log.getByRole('table')
    await expect(used.getByRole('caption')).toHaveText('Statistics used')
    const rowOf = (team: string) => used.getByRole('row').filter({ has: page.getByRole('cell', { name: team, exact: true }) })
    await expect(rowOf('ITU Football')).toContainText('9.8')
    await expect(rowOf('Kadıköy United')).toContainText('13.4')
  })

  test('BB-53 main flow, step 1: the link on a match opens the analyst with this match chosen', async ({ page }) => {
    await signIn(page, COACH)
    await openKadikoyMatch(page)
    await page.getByRole('link', { name: 'Ask the AI analyst' }).click()
    await expect(page).toHaveURL(/\/analyst\?match=match-kadikoy$/)
    await expect(page.getByLabel('Match')).toHaveValue('match-kadikoy')
    await expect(page.getByLabel('Your question')).toBeEnabled()
  })

  test('BB-54 main flow, step 7: a follow-up question in the same session gets its own answer', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/analyst?match=match-kadikoy')
    const log = page.getByRole('log', { name: 'Conversation' })

    await ask(page, 'Which team had more field tilt?')
    await expect(log).toContainText('played more in the attacking third', { timeout: 15_000 })
    await ask(page, 'Which team had the better chances (xG)?')
    await expect(log).toContainText('had the better chances', { timeout: 15_000 })
    await expect(log.getByRole('listitem').filter({ hasText: 'You:' })).toHaveCount(2)
  })

  test('BB-55 alternative flow A2: a question without data is answered with the missing data, no number is invented', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/analyst?match=match-kadikoy')
    await ask(page, 'How many kilometres did the midfielders run?')

    const log = page.getByRole('log', { name: 'Conversation' })
    await expect(log).toContainText('Without tracking data nobody can say how far a player ran', { timeout: 15_000 })
    await expect(log).toContainText('No data')
    await expect(log.getByRole('table')).toHaveCount(0)
  })

  test('BB-56 error flow E1: when the quota is used up the page says so and blocks new questions', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/analyst?match=match-kadikoy')
    await ask(page, 'How many shots did we take? #quota')

    await expect(page.getByRole('alert')).toContainText('The monthly AI quota of ITU Football is used up.', {
      timeout: 15_000,
    })
    await expect(page.getByLabel('Your question')).toBeDisabled()
  })

  test('BB-57 error flow E2: when all models fail there is an error message and no answer', async ({ page }) => {
    await signIn(page, COACH)
    await page.goto('/analyst?match=match-kadikoy')
    await ask(page, 'How many shots did we take? #models')

    const log = page.getByRole('log', { name: 'Conversation' })
    await expect(page.getByRole('alert')).toContainText('No language model can answer at the moment.', {
      timeout: 15_000,
    })
    await expect(log.getByRole('table')).toHaveCount(0)
  })

  test('BB-58 FR-04: a player has no AI analyst page in the menu', async ({ page }) => {
    await signIn(page, PLAYER)
    await expect(page.getByRole('link', { name: 'AI analyst' })).toHaveCount(0)
  })
})
