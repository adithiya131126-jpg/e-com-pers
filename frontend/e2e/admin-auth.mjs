import assert from 'node:assert/strict'
import path from 'node:path'
import { existsSync } from 'node:fs'
import { chromium } from 'playwright-core'

const baseURL = process.env.STREETLANE_E2E_URL || 'http://127.0.0.1:5174'
const apiURL = process.env.STREETLANE_E2E_API_URL || 'http://127.0.0.1:8002'
const email = process.env.STREETLANE_ADMIN_EMAIL
const password = process.env.STREETLANE_ADMIN_PASSWORD
assert(email && password, 'Set STREETLANE_ADMIN_EMAIL and STREETLANE_ADMIN_PASSWORD from the local ignored .env before running this check.')
const cachedChromium = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1248', 'chrome-win64', 'chrome.exe')
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || (existsSync(cachedChromium) ? cachedChromium : undefined)
const routes = ['/', '/overview', '/shops', '/customers', '/segments', '/recommendations', '/automation', '/campaigns', '/send-log', '/analytics', '/api-integration', '/settings', '/import']
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : {}), headless: true })

try {
  const page = await browser.newPage()
  const anonymous = await page.request.get(`${apiURL}/api/admin/summary`)
  assert.equal(anonymous.status(), 401, 'admin API rejects requests without a session')
  const anonymousDemo = await page.request.get(`${apiURL}/api/admin/demo/status`)
  assert.equal(anonymousDemo.status(), 401, 'demo API rejects requests without a session')

  await page.goto(baseURL)
  await page.getByRole('heading', { name: 'Welcome back.' }).waitFor()
  await page.getByLabel('Admin email').fill(email)
  await page.getByLabel('Password').fill('incorrect-password-for-test')
  await page.getByRole('button', { name: 'Sign in to Dashboard' }).click()
  await page.getByRole('alert').getByText(/incorrect/i).waitFor()
  assert.equal(await page.evaluate(() => localStorage.getItem('streetlane-admin-session')), null)

  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in to Dashboard' }).click()
  await page.waitForURL('**/overview')
  await page.getByRole('heading').first().waitFor()
  const token = await page.evaluate(() => localStorage.getItem('streetlane-admin-session'))
  assert(token, 'successful login persists an admin session')
  const authenticated = await page.request.get(`${apiURL}/api/admin/summary`, { headers: { Authorization: `Bearer ${token}` } })
  assert.equal(authenticated.status(), 200, 'valid admin token reaches protected API')

  await page.reload()
  assert.notEqual(await page.evaluate(() => localStorage.getItem('streetlane-admin-session')), null, 'session survives refresh')
  for (const route of routes) {
    await page.goto(`${baseURL}${route}`)
    await page.locator('.saas-layout').waitFor({ state: 'visible' })
    assert.equal(new URL(page.url()).pathname, route)
  }

  await page.getByRole('button', { name: 'Log out' }).click()
  await page.getByRole('heading', { name: 'Welcome back.' }).waitFor()
  assert.equal(await page.evaluate(() => localStorage.getItem('streetlane-admin-session')), null)
  const invalidated = await page.request.get(`${apiURL}/api/admin/summary`, { headers: { Authorization: `Bearer ${token}` } })
  assert.equal(invalidated.status(), 401, 'logout invalidates the old token on the backend')
  console.log(`PASS: login, wrong-password rejection, API authorization, refresh, logout, and ${routes.length} routes.`)
} finally {
  await browser.close()
}
