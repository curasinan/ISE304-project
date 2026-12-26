import { expect, test } from '@playwright/test'

const PASSWORD = 'tacticlens1'

async function signIn(page: import('@playwright/test').Page, email: string, password = PASSWORD) {
  await page.goto('/login')
  await page.getByLabel('E-mail address').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test.describe('UC-01 Register and log in', () => {
  test('BB-01 main flow, steps 4-6: a coach logs in and reaches the start page', async ({ page }) => {
    await signIn(page, 'murat.kaya@itu.edu.tr')
    await expect(page).toHaveURL(/\/matches$/)
    await expect(page.getByRole('heading', { name: 'Matches' })).toBeVisible()
  })

  test('BB-02 error flow E2: wrong credentials give one general message', async ({ page }) => {
    await signIn(page, 'murat.kaya@itu.edu.tr', 'wrong-password1')
    await expect(page.getByRole('alert')).toContainText('The e-mail address or the password is not correct.')
    await expect(page).toHaveURL(/\/login$/)
  })
})

test.describe('FR-04 Role-based access control', () => {
  test('BB-03 a visitor without a session is sent to the login page', async ({ page }) => {
    await page.goto('/matches')
    await expect(page).toHaveURL(/\/login$/)
  })
})
