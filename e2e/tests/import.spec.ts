import { expect, test, type Page } from '@playwright/test'

// UI tests for the import page (UC-04, UC-05; FR-06 to FR-08, FR-04).
// They run against the web client with its mock API (frontend/.env.development), so they need no backend. The mock
// lists invented matches, a job goes one step further each time the list of jobs is read, and it has two sample jobs:
// a finished import of the match against Kadıköy United and a failed one (FC Beispiel - SV Muster) that can be retried.
// The mock keeps its data in the browser, so every test starts with the same state.
const PASSWORD = 'tacticlens1'
const COACH = 'murat.kaya@itu.edu.tr'
const PLAYER = 'can.aydin@itu.edu.tr'
const JOBS = 'Import jobs'
const CSV_HEADER = 'type,period,seconds,team,player,x,y'

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('E-mail address').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/matches$/)
}

async function openImport(page: Page) {
  await page.getByRole('navigation').getByRole('link', { name: 'Import' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Import a match' })).toBeVisible()
}

function jobRow(page: Page, title: string) {
  return page.getByRole('list', { name: JOBS }).getByRole('listitem').filter({ hasText: title })
}

async function uploadFile(page: Page, rows: string[]) {
  await page.getByLabel('Match file').setInputFiles({
    name: 'match.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from([CSV_HEADER, ...rows].join('\n')),
  })
  await page.getByLabel('Home team').fill('Home FC')
  await page.getByLabel('Away team').fill('Away FC')
  await page.getByLabel('Date', { exact: true }).fill('2026-12-27')
  await page.getByRole('button', { name: 'Upload file' }).click()
}

test.describe('UC-04 Import a match from open data, FR-06', () => {
  test('BB-66 FR-06, UC-04 main flow: a coach imports a match of an open dataset and opens it', async ({ page }) => {
    await signIn(page, COACH)
    await openImport(page)
    await page.getByRole('button', { name: /Northland – Eastland/ }).click()
    await page.getByRole('button', { name: 'Start import' }).click()
    await expect(page.getByText('The import of Northland - Eastland was started.')).toBeVisible()
    // The job goes from queued through running to succeeded while the page asks again.
    const job = jobRow(page, 'Northland - Eastland')
    await expect(job.getByText('Succeeded')).toBeVisible({ timeout: 20_000 })
    await job.getByRole('link', { name: 'Open match: Northland - Eastland' }).click()
    await expect(page).toHaveURL(/\/matches\/match-/)
    await expect(page.getByRole('heading', { name: /Northland.*Eastland/ })).toBeVisible()
  })

  test('BB-67 FR-06, UC-04 main flow, step 3: a source without dates asks for the date of the match', async ({ page }) => {
    await signIn(page, COACH)
    await openImport(page)
    await page.getByText('Metrica', { exact: true }).click()
    await page.getByRole('button', { name: /Home – Away/ }).first().click()
    await page.getByLabel('Date of the match').fill('2026-12-26')
    await page.getByRole('button', { name: 'Start import' }).click()
    await expect(page.getByText('The import of Home - Away was started.')).toBeVisible()
    await expect(jobRow(page, 'Home - Away')).toBeVisible()
  })
})

test.describe('UC-05 Upload a file, FR-07', () => {
  test('BB-68 FR-07, UC-05 main flow, steps 1-4: a coach uploads a correct CSV file', async ({ page }) => {
    await signIn(page, COACH)
    await openImport(page)
    await uploadFile(page, ['pass,1,0,Home FC,Player 10,52.5,34'])
    await expect(page.getByText('The import of Home FC - Away FC was started.')).toBeVisible()
    await expect(jobRow(page, 'Home FC - Away FC')).toBeVisible()
  })

  test('BB-69 FR-07, UC-05 A1: a file with mistakes is rejected with its rows and fields', async ({ page }) => {
    await signIn(page, COACH)
    await openImport(page)
    await uploadFile(page, ['pas,1,0,Home FC,Player 10,52.5,34', 'pass,1,5,Home FC,Player 10,130,34'])
    await expect(page.getByText('match.csv was rejected.')).toBeVisible()
    const problems = page.getByRole('table', { name: 'Problems of the file' })
    await expect(problems.getByRole('row', { name: /2 type 'pas' is not allowed/ })).toBeVisible()
    await expect(problems.getByRole('row', { name: /3 x 130 is outside 0 to 105/ })).toBeVisible()
    // No job was made for it. The page reads the list of jobs again only after a started import, so it is loaded anew.
    await page.reload()
    await expect(page.getByRole('heading', { level: 1, name: 'Import a match' })).toBeVisible()
    await expect(jobRow(page, 'FC Beispiel - SV Muster')).toBeVisible()
    await expect(jobRow(page, 'Home FC - Away FC')).toHaveCount(0)
  })
})

test.describe('FR-08 Import as a background job', () => {
  test('BB-70 FR-08, UC-04 E1: a failed import shows its reason and can be started again', async ({ page }) => {
    await signIn(page, COACH)
    await openImport(page)
    const job = jobRow(page, 'FC Beispiel - SV Muster')
    await expect(job.getByText('Failed')).toBeVisible()
    await expect(job.getByText('The data source could not be reached.')).toBeVisible()
    await job.getByRole('button', { name: 'Retry import: FC Beispiel - SV Muster' }).click()
    await expect(job.getByText('Succeeded')).toBeVisible({ timeout: 20_000 })
    await expect(job.getByRole('button', { name: /Retry import/ })).toHaveCount(0)
  })
})

test.describe('FR-04 Role-based access to the import', () => {
  test('BB-71 FR-04: a player has no link to the import page and is refused when opening it', async ({ page }) => {
    await signIn(page, PLAYER)
    // The menu is there before its missing link counts.
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Matches' })).toBeVisible()
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Import' })).toHaveCount(0)
    await page.goto('/import')
    await expect(page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Import a match' })).toHaveCount(0)
  })
})
