import assert from 'node:assert/strict'
import path from 'node:path'
import { existsSync } from 'node:fs'
import { chromium } from 'playwright-core'

const baseURL = process.env.STREETLANE_LOCAL_URL || 'http://localhost:5173'
const cachedChromium = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1248', 'chrome-win64', 'chrome.exe')
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || (existsSync(cachedChromium) ? cachedChromium : undefined)
const routes = [
  '/', '/overview', '/shops', '/customers', '/segments', '/recommendations', '/automation',
  '/campaigns', '/send-log', '/analytics', '/api-integration', '/settings', '/import',
]
const failures = []
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : {}), headless: true })

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  page.setDefaultTimeout(10000)
  await page.route('https://images.unsplash.com/**', (route) => route.abort())
  page.on('pageerror', (error) => failures.push(`page error: ${error.message}`))
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.text().includes('Failed to load resource')) failures.push(`console: ${message.text()}`)
  })
  page.on('response', (response) => {
    if (response.url().includes('/api/') && response.status() >= 400) failures.push(`API ${response.status()}: ${new URL(response.url()).pathname}`)
  })

  for (const route of routes) {
    const response = await page.goto(`${baseURL}${route}`, { waitUntil: 'domcontentloaded' })
    assert(response?.ok(), `${route} returned HTTP ${response?.status()}`)
    const heading = page.locator('h1').first()
    await heading.waitFor({ state: 'visible' })
    await page.waitForFunction(() => !document.querySelector('h1')?.textContent.toLowerCase().includes('unavailable'))
    console.log(`${route}: ${(await heading.innerText()).replaceAll('\n', ' ')}`)
  }

  await page.goto(baseURL, { waitUntil: 'domcontentloaded' })
  const productCards = page.locator('.discovery-product-card')
  await productCards.first().waitFor({ state: 'visible' })
  assert((await productCards.count()) > 0, 'Product catalogue is empty')
  console.log(`Products: ${await productCards.count()} demo product cards visible without login`)

  await page.goto(`${baseURL}/customers`, { waitUntil: 'domcontentloaded' })
  await page.waitForFunction(() => document.querySelector('.customer-select-controls select')
    || document.querySelector('.customer-empty-directory') || document.querySelector('.customer-inline-error'))
  const customerSelect = page.getByLabel('Select customer')
  if (await customerSelect.count()) {
    const options = await customerSelect.locator('option').count()
    if (options > 1) {
      await customerSelect.selectOption({ index: 1 })
      await page.locator('.customer-profile-card').waitFor({ state: 'visible' })
      console.log('Customers: synthetic customer profile loaded without login')
    } else {
      console.log('Customers: page opened; no selectable demo profile is currently loaded')
    }
  } else {
    const empty = await page.locator('.customer-empty-directory').count()
    assert(empty > 0, 'Customer page has neither a list nor an empty state')
    console.log('Customers: page opened with its empty state')
  }

  assert.deepEqual(failures, [], failures.join('\n'))
  console.log(`PASS: ${routes.length} routes loaded without login; no API or browser errors.`)
} finally {
  await browser.close()
}
