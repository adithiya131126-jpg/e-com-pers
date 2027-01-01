import assert from 'node:assert/strict'
import path from 'node:path'
import { existsSync } from 'node:fs'
import { chromium } from 'playwright-core'

const baseURL = process.env.STREETLANE_E2E_URL || 'http://127.0.0.1:5173'
const apiURL = process.env.STREETLANE_API_URL || 'http://127.0.0.1:8001'
const adminEmail = process.env.STREETLANE_E2E_ADMIN_EMAIL || ''
const adminPassword = process.env.STREETLANE_E2E_ADMIN_PASSWORD || ''
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH
  || path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1248', 'chrome-win64', 'chrome.exe')
assert(existsSync(executablePath), `Chromium not found at ${executablePath}`)
const browser = await chromium.launch({ executablePath, headless: true })
const failures = []
const accountEmail = `streetlane-browser-${Date.now()}@example.test`
const otherEmail = `streetlane-browser-other-${Date.now()}@example.test`

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  page.setDefaultTimeout(12000)
  page.on('pageerror', (error) => failures.push(`page error: ${error.message}`))
  page.on('console', (message) => { if (message.type() === 'error' && !message.text().includes('Failed to load resource')) failures.push(`console: ${message.text()}`) })
  page.on('response', (response) => { if (response.url().includes('/api/') && response.status() >= 400) failures.push(`API ${response.status()} ${new URL(response.url()).pathname}`) })

  const health = await page.request.get(`${apiURL}/api/health`)
  assert(health.ok(), `Backend health failed: ${health.status()}`)
  const setupHeaders = {}
  if (adminEmail && adminPassword) {
    const bootstrap = await page.request.post(`${apiURL}/api/admin/login`, { data: { email: adminEmail, password: adminPassword } })
    assert(bootstrap.ok(), `Isolated admin setup sign in failed: ${bootstrap.status()}`)
    setupHeaders.Authorization = `Bearer ${(await bootstrap.json()).access_token}`
  }
  const setup = await page.request.post(`${apiURL}/api/admin/demo/load`, { headers: setupHeaders })
  assert(setup.ok(), `Isolated synthetic catalogue setup failed: ${setup.status()}`)

  await page.goto(`${baseURL}/`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('heading', { name: 'Explore products' }).waitFor()
  const productCards = page.locator('.discovery-product-card')
  await page.waitForFunction(() => document.querySelector('.discovery-product-card') || document.querySelector('.discovery-error'))
  assert((await productCards.count()) > 0, 'Guest catalogue has no product cards')
  await page.getByLabel('Search products').fill('sneakers')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await page.getByRole('heading', { name: 'Explore products' }).waitFor()
  console.log(`PASS public homepage and product search: ${await productCards.count()} results`)

  await page.goto(`${baseURL}/register`)
  await page.getByLabel('Name').fill('Browser Customer')
  await page.getByLabel('Email', { exact: true }).fill(accountEmail)
  await page.getByLabel('Password').fill('BrowserCustomerPass123!')
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByRole('heading', { name: 'Welcome back, Browser Customer' }).waitFor()
  assert.equal(new URL(page.url()).pathname, '/user/dashboard', 'Registration did not redirect to the user dashboard')
  await page.goto(`${baseURL}/account`)
  await page.getByRole('heading', { name: 'Welcome back, Browser Customer' }).waitFor()
  assert.equal(new URL(page.url()).pathname, '/user/dashboard', '/account did not reach the working account dashboard')
  await page.reload()
  await page.getByRole('heading', { name: 'Welcome back, Browser Customer' }).waitFor()
  console.log('PASS registration, dashboard redirect, and session persistence after refresh')

  await page.goto(`${baseURL}/user/profile`)
  await page.getByLabel('Interests, separated by commas').fill('sneakers, performance footwear')
  await page.getByRole('button', { name: 'Save profile' }).click()
  await page.getByText(/Recommendations refreshed from your profile/).waitFor()
  await page.goto(`${baseURL}/`)
  await page.getByLabel('Search products').fill('sneakers')
  const searchActivity = page.waitForResponse((response) => response.url().includes('/api/account/activity') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  assert((await searchActivity).ok(), 'Search activity API failed')
  await page.waitForTimeout(200)
  await page.locator('.discovery-product-card details summary').first().click()
  await page.waitForResponse((response) => response.url().includes('/api/account/activity') && response.request().method() === 'POST')
  const card = productCards.first()
  const productName = await card.locator('h3').innerText()
  const saveActivity = page.waitForResponse((response) => response.url().includes('/api/account/activity') && response.request().method() === 'POST')
  await card.getByRole('button', { name: 'Save' }).click()
  assert((await saveActivity).ok(), 'Wishlist activity API failed')
  await page.goto(`${baseURL}/user/wishlist`)
  await page.getByRole('heading', { name: 'Saved products' }).waitFor()
  await page.getByRole('heading', { name: productName }).waitFor()
  await page.getByRole('button', { name: 'Remove from wishlist' }).click()
  await page.getByText('Product removed from your wishlist.').waitFor()
  await page.goto(`${baseURL}/user/activity`)
  await page.getByText(/search/).first().waitFor()
  await page.getByText(/view/).first().waitFor()
  await page.goto(`${baseURL}/user/recommendations`)
  await page.getByRole('heading', { name: 'Personalised product picks' }).waitFor()
  await page.getByText(/recorded actions and/).waitFor()
  console.log('PASS user-specific interest, search, view, wishlist, activity, and recommendation workflow')

  const other = await browser.newPage()
  await other.goto(`${baseURL}/register`)
  await other.getByLabel('Name').fill('Other Customer')
  await other.getByLabel('Email', { exact: true }).fill(otherEmail)
  await other.getByLabel('Password').fill('OtherCustomerPass123!')
  await other.getByRole('button', { name: 'Create account' }).click()
  await other.getByRole('heading', { name: 'Welcome back, Other Customer' }).waitFor()
  await other.goto(`${baseURL}/user/wishlist`)
  await other.getByText('Your wishlist is empty.').waitFor()
  await other.goto(`${baseURL}/admin/campaigns`)
  await other.getByLabel('Admin email').waitFor()
  console.log('PASS per-user data isolation and customer block from admin-only routes')

  await page.getByRole('button', { name: 'Log out' }).click()
  await page.getByRole('heading', { name: 'Find your next' }).waitFor()
  assert.equal(await page.evaluate(() => localStorage.getItem('streetlane-user-session')), null)
  await page.goto(`${baseURL}/user/dashboard`)
  await page.getByRole('heading', { name: 'Welcome back.' }).waitFor()
  console.log('PASS logout and protected user page redirect')

  await page.goto(`${baseURL}/login`)
  await page.getByLabel('Email', { exact: true }).fill(accountEmail)
  await page.getByLabel('Password').fill('BrowserCustomerPass123!')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('heading', { name: 'Welcome back, Browser Customer' }).waitFor()
  console.log('PASS user sign in and dashboard redirect')

  if (adminEmail && adminPassword) {
    await other.goto(`${baseURL}/admin/login`)
    await other.getByLabel('Admin email').fill(adminEmail)
    await other.getByLabel('Password').fill(adminPassword)
    await other.getByRole('button', { name: 'Sign in to Dashboard' }).click()
    await other.getByRole('heading', { name: /Overview|Dashboard/i }).waitFor()
    assert.equal(new URL(other.url()).pathname, '/admin/dashboard')
    await other.goto(`${baseURL}/admin/users`)
    await other.getByRole('heading', { name: 'Registered users' }).waitFor()
    const targetUser = other.locator('tr').filter({ hasText: accountEmail })
    await targetUser.waitFor()
    await targetUser.getByRole('button', { name: 'View profile' }).click()
    await other.getByRole('heading', { name: 'User profile' }).waitFor()
    await other.getByLabel('Name').fill('Browser Customer Edited')
    await other.getByRole('button', { name: 'Save profile' }).click()
    await other.getByText('User profile updated and audit logged.').waitFor()
    await other.getByLabel('Find users by name or email').fill(accountEmail)
    await other.getByRole('button', { name: 'Search users' }).click()
    await targetUser.waitFor()
    other.once('dialog', (dialog) => dialog.accept())
    await targetUser.getByRole('button', { name: 'Deactivate' }).click()
    await other.getByText(/Account deactivated/).waitFor()
    await other.locator('tr').filter({ hasText: accountEmail }).getByRole('button', { name: 'Activate' }).click()
    await other.getByText(/Account activated/).waitFor()
    console.log('PASS admin user profile, edit, confirmed deactivation, reactivation, and audit feedback')
    await other.goto(`${baseURL}/admin/products`)
    await other.getByRole('heading', { name: 'Products' }).waitFor()
    await other.goto(`${baseURL}/admin/campaigns`)
    await other.getByRole('heading', { name: /campaign/i }).first().waitFor()
    const campaignName = `Isolated browser campaign ${Date.now()}`
    await other.getByLabel('Campaign name').fill(campaignName)
    await other.getByLabel('Subject', { exact: true }).fill('Browser campaign preview')
    await other.getByLabel('Personalized content').fill('A local synthetic campaign draft for UI verification.')
    await other.getByRole('button', { name: 'Save draft' }).click()
    await other.getByText('Draft saved. Delivery remains disabled.').waitFor()
    const savedDraft = other.locator('.campaign-draft-list article').filter({ hasText: campaignName })
    await savedDraft.getByRole('button', { name: 'Simulate audience' }).click()
    await other.getByText(/customers matched · 0 sent · delivery disabled/).waitFor()
    await other.goto(`${baseURL}/admin/integrations`)
    await other.getByRole('heading', { name: 'Flipkart Affiliate API verification' }).waitFor()
    await other.getByRole('heading', { name: 'Local Ollama AI' }).waitFor()
    await other.getByRole('heading', { name: 'SMTP email delivery' }).waitFor()
    console.log('PASS separate admin sign in, dashboard, user management, campaigns, and integration status screens')
  } else {
    await other.goto(`${baseURL}/admin/login`)
    await other.getByLabel('Admin email').waitFor()
    console.log('SKIP successful admin login: provide STREETLANE_E2E_ADMIN_EMAIL and STREETLANE_E2E_ADMIN_PASSWORD')
  }

  assert.deepEqual(failures, [], failures.join('\n'))
  console.log('PASS browser workflow: no console errors or API errors')
  await other.close()
} finally {
  await browser.close()
}
