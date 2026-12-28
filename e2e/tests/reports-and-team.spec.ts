import { expect, test, type Page } from '@playwright/test'

// UI tests for the reports (UC-12; FR-28 to FR-31) and for the team page (UC-03; FR-04, FR-05).
// They run against the web client with its mock API (frontend/.env.development), so they need no backend.
// The mock keeps its data in the browser, so every test starts with the two sample reports: the post-match
// report of the match against Kadıköy United (shared with the players) and a scouting report on Moda Athletic.
const PASSWORD = 'tacticlens1'
const COACH = 'murat.kaya@itu.edu.tr'
const ANALYST = 'selin.ates@itu.edu.tr'
const PLAYER = 'can.aydin@itu.edu.tr'

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('E-mail address').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/matches$/)
}

async function signOut(page: Page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/login$/)
}

async function openReports(page: Page) {
  await page.getByRole('navigation').getByRole('link', { name: 'Reports' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Reports' })).toBeVisible()
}

async function generate(page: Page) {
  await page.getByRole('button', { name: 'Generate' }).click()
  await expect(page.getByRole('button', { name: 'Download PDF' })).toBeVisible()
}

test.describe('UC-12 Generate a report, FR-28 to FR-31', () => {
  test('BB-59 FR-28, UC-12 main flow: a coach generates a post-match report', async ({ page }) => {
    await signIn(page, COACH)
    await openReports(page)
    const reports = page.getByRole('list').getByRole('button')
    await expect(reports).toHaveCount(2)
    await generate(page)
    await expect(reports).toHaveCount(3)
    await expect(page.getByRole('list').getByRole('button', { name: /Post-match report/ })).toHaveCount(2)
    await expect(page.getByRole('heading', { name: 'ITU Football 2-1 Kadıköy United' })).toBeVisible()
  })

  test('BB-60 FR-29, UC-12 alternative flow: an analyst can make scouting reports only', async ({ page }) => {
    await signIn(page, ANALYST)
    await openReports(page)
    await expect(page.getByRole('combobox', { name: 'Report type' })).toHaveCount(0)
    await expect(page.getByRole('combobox', { name: 'Opponent' })).toBeVisible()
    const scouting = page.getByRole('list').getByRole('button', { name: /Opponent scouting report/ })
    await expect(scouting).toHaveCount(1)
    await generate(page)
    await expect(scouting).toHaveCount(2)
    // An analyst cannot share or delete a report.
    await expect(page.getByRole('switch', { name: 'Shared with players' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
  })

  test('BB-61 FR-30, UC-12 main flow: a coach downloads the report as a PDF', async ({ page }) => {
    await signIn(page, COACH)
    await openReports(page)
    await generate(page)
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download PDF' }).click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(/\.pdf$/)
    const path = await file.path()
    const { readFileSync } = await import('node:fs')
    expect(readFileSync(path).subarray(0, 5).toString()).toBe('%PDF-')
  })

  test('BB-62 FR-31, FR-04: a player reads a report only after the coach has shared it', async ({ page }) => {
    // The sample scouting report is not shared: the player sees the post-match report only.
    await signIn(page, PLAYER)
    await openReports(page)
    await expect(page.getByText('Shared reports')).toBeVisible()
    await expect(page.getByRole('list').getByRole('button')).toHaveCount(1)
    await expect(page.getByRole('list').getByRole('button', { name: /Moda Athletic/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Download PDF' })).toBeVisible()
    // A player cannot generate, share or delete.
    await expect(page.getByRole('button', { name: 'Generate' })).toHaveCount(0)
    await expect(page.getByRole('switch', { name: 'Shared with players' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
    await signOut(page)

    await signIn(page, COACH)
    await openReports(page)
    await page.getByRole('list').getByRole('button', { name: /Moda Athletic/ }).click()
    await page.getByRole('switch', { name: 'Shared with players' }).click()
    await expect(page.getByRole('switch', { name: 'Shared with players' })).toBeChecked()
    await signOut(page)

    await signIn(page, PLAYER)
    await openReports(page)
    await expect(page.getByRole('list').getByRole('button')).toHaveCount(2)
    await expect(page.getByRole('list').getByRole('button', { name: /Moda Athletic/ })).toHaveCount(1)
  })

  test('BB-63 UC-12: a coach deletes a report after confirming', async ({ page }) => {
    await signIn(page, COACH)
    await openReports(page)
    const reports = page.getByRole('list').getByRole('button')
    await expect(reports).toHaveCount(2)
    await reports.filter({ hasText: 'Moda Athletic' }).click()
    await page.getByRole('button', { name: 'Delete' }).click()
    await expect(page.getByText('Delete this report?')).toBeVisible()
    await page.getByRole('button', { name: 'Delete report' }).click()
    await expect(reports).toHaveCount(1)
    await expect(reports.filter({ hasText: 'Moda Athletic' })).toHaveCount(0)
  })
})

test.describe('UC-03 Create a team and invite members, FR-04, FR-05', () => {
  test('BB-64 FR-05, UC-03 main flow: a coach sees the members and invites a person', async ({ page }) => {
    await signIn(page, COACH)
    await page.getByRole('navigation').getByRole('link', { name: 'Team' }).click()
    await expect(page.getByRole('heading', { level: 1, name: 'ITU Football' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Members' })).toBeVisible()
    await expect(page.getByText(COACH)).toBeVisible()
    await page.getByLabel('E-mail address').fill('new.member@itu.edu.tr')
    await page.getByRole('button', { name: 'Send invitation' }).click()
    await expect(page.getByRole('rowheader', { name: 'new.member@itu.edu.tr' })).toBeVisible()
    await expect(page.getByRole('row', { name: /new\.member@itu\.edu\.tr/ })).toContainText('Invitation pending')
  })

  test('BB-65 FR-04, UC-03 alternative flow: a player cannot invite, change roles or link players', async ({ page }) => {
    await signIn(page, PLAYER)
    await page.getByRole('navigation').getByRole('link', { name: 'Team' }).click()
    await expect(page.getByRole('heading', { level: 1, name: 'ITU Football' })).toBeVisible()
    await expect(page.getByText('Only a coach can invite, change roles and link players.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Send invitation' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'New season' })).toHaveCount(0)
  })
})
