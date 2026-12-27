import { expect, test } from '@playwright/test'

test.describe('UC-01 Register and log in', () => {
  test('BB-04 main flow, steps 1-4 and 6: a new user registers, logs in and is offered to create a team', async ({ page }) => {
    const email = `new.coach.${Date.now()}@example.com`
    await page.goto('/register')
    await page.getByLabel('Name').fill('New Coach')
    await page.getByLabel('E-mail address').fill(email)
    await page.getByLabel('Password').fill('tacticlens1')
    await page.getByRole('button', { name: 'Create account' }).click()

    // The client shows the login page itself once the account exists (step 3).
    await expect(page).toHaveURL(/\/login$/)
    await page.getByLabel('E-mail address').fill(email)
    await page.getByLabel('Password').fill('tacticlens1')
    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(page).toHaveURL(/\/teams\/new$/)
    await expect(page.getByRole('heading', { name: 'Create a team' })).toBeVisible()
  })

  test('BB-05 error flow E1: a duplicate e-mail address is rejected', async ({ page }) => {
    await page.goto('/register')
    await page.getByLabel('Name').fill('Murat Kaya')
    await page.getByLabel('E-mail address').fill('murat.kaya@itu.edu.tr')
    await page.getByLabel('Password').fill('tacticlens1')
    await page.getByRole('button', { name: 'Create account' }).click()
    await expect(page.getByText('An account with this e-mail address already exists.')).toBeVisible()
  })
})
