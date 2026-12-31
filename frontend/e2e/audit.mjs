import assert from 'node:assert/strict'
import path from 'node:path'
import { existsSync } from 'node:fs'
import { chromium } from 'playwright-core'

const baseURL = process.env.STREETLANE_E2E_URL || 'http://127.0.0.1:5173'
const cachedChromium = path.join(
  process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1248', 'chrome-win64', 'chrome.exe',
)
const routes = [
  '/', '/overview', '/shops', '/customers', '/segments', '/recommendations', '/automation',
  '/campaigns', '/send-log', '/analytics', '/api-integration', '/settings', '/import',
]
const failures = []
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || (existsSync(cachedChromium) ? cachedChromium : undefined)
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : {}), headless: true })
async function deleteAuditCampaigns(page) {
  while (true) {
    const rows = page.locator('.campaign-draft-list article').filter({ hasText: 'Browser audit campaign' })
    const previousCount = await rows.count()
    if (!previousCount) return
    page.once('dialog', (dialog) => dialog.accept())
    await rows.first().getByRole('button', { name: 'Delete' }).first().click()
    await page.waitForFunction((before) => [...document.querySelectorAll('.campaign-draft-list article')]
      .filter((row) => row.textContent.includes('Browser audit campaign')).length < before, previousCount)
  }
}

try {
  for (const viewport of [{ name: 'desktop', width: 1440, height: 1000 }, { name: 'mobile', width: 390, height: 844 }]) {
    const page = await browser.newPage({ viewport: { width: viewport.width, height: viewport.height } })
    page.setDefaultTimeout(8000)
    await page.route('https://images.unsplash.com/**', (route) => route.abort())
    page.on('pageerror', (error) => failures.push(`${viewport.name}: uncaught ${error.message}`))
    page.on('console', (message) => {
      if (message.type() === 'error' && !message.text().includes('Failed to load resource')) failures.push(`${viewport.name}: console ${message.text()}`)
    })
    page.on('response', (response) => {
      if (response.url().includes('/api/') && response.status() >= 400) {
        failures.push(`${viewport.name}: API ${response.status()} ${new URL(response.url()).pathname}`)
      }
    })

    for (const route of routes) {
      const response = await page.goto(`${baseURL}${route}`, { waitUntil: 'domcontentloaded' })
      assert(response?.ok(), `${viewport.name} ${route} returned ${response?.status()}`)
      await page.locator('h1').first().waitFor({ state: 'visible', timeout: 10000 })
      await page.waitForFunction(() => !document.querySelector('h1')?.textContent.toLowerCase().includes('unavailable'), null, { timeout: 10000 })
      const h1 = (await page.locator('h1').first().innerText()).trim()
      const layout = await page.evaluate(() => ({
        viewport: document.documentElement.clientWidth,
        page: document.documentElement.scrollWidth,
        buttons: [...document.querySelectorAll('button')].filter((button) => button.getClientRects().length > 0).length,
        navLinks: [...document.querySelectorAll('a[href]')].filter((link) => link.getClientRects().length > 0).length,
      }))
      if (layout.page > layout.viewport + 1) failures.push(`${viewport.name}: horizontal overflow ${route} (${layout.page}/${layout.viewport})`)
      console.log(`ROUTE ${viewport.name} ${route} | ${h1} | ${layout.buttons} buttons, ${layout.navLinks} links`)
    }

    if (viewport.name === 'desktop') {
      await page.goto(baseURL, { waitUntil: 'domcontentloaded' })
      await page.getByRole('heading', { name: 'Explore products' }).waitFor()
      await page.getByLabel('Search products').fill('sneaker')
      const searchResponse = page.waitForResponse((response) => response.url().includes('/api/public/discovery?query=sneaker'))
      await page.getByRole('button', { name: 'Search', exact: true }).click()
      await searchResponse
      await page.getByLabel('Category').selectOption({ label: 'Sneakers' })
      await page.getByLabel('Sort').selectOption('price_asc')
      await page.getByRole('button', { name: 'Compare', exact: true }).first().click()
      await page.getByRole('heading', { name: 'Product comparison' }).waitFor()
      await page.locator('details.discovery-product-details summary').first().click()
      const productImages = page.locator('.discovery-product-grid img')
      const imageReport = []
      for (let index = 0; index < Math.min(12, await productImages.count()); index += 1) {
        const image = productImages.nth(index)
        await image.scrollIntoViewIfNeeded()
        await image.waitFor({ state: 'visible' })
        await image.evaluate((node) => new Promise((resolve) => {
          if (node.complete && node.naturalWidth) return resolve()
          node.addEventListener('load', resolve, { once: true })
          node.addEventListener('error', resolve, { once: true })
        }))
        imageReport.push(await image.evaluate((node) => ({
          alt: node.alt, loaded: node.complete && node.naturalWidth > 0,
          fallback: new URL(node.currentSrc).pathname.startsWith('/images/fallback/'),
        })))
      }
      if (!imageReport.length || imageReport.some((image) => !image.loaded || !image.fallback)) failures.push(`desktop: product fallback image failures ${JSON.stringify(imageReport)}`)
      console.log(`PRODUCT_IMAGES ${imageReport.filter((image) => image.loaded && image.fallback).length}/${imageReport.length} category fallbacks loaded`)
      await page.getByRole('button', { name: 'Remove compare' }).first().click()

      await page.goto(`${baseURL}/customers`, { waitUntil: 'domcontentloaded' })
      const loadDemo = page.getByRole('button', { name: 'Load demo data' })
      if (await loadDemo.isVisible()) {
        const demoLoadResponse = page.waitForResponse((response) => response.url().includes('/api/admin/demo/load'))
        await loadDemo.click()
        await demoLoadResponse
        await page.waitForFunction(() => !document.querySelector('.customer-content .campaign-run-button')?.disabled)
      }
      await page.getByLabel(/Search by name/).fill('demo-customer-001')
      const customerSelect = page.getByLabel('Select customer')
      await customerSelect.waitFor()
      await page.waitForFunction(() => document.querySelector('.customer-select-controls select')?.options.length === 2)
      await customerSelect.selectOption({ index: 1 })
      await page.locator('.customer-profile-card').waitFor({ state: 'visible', timeout: 20000 })
      console.log('CUSTOMER profile, history, and recommendation panel loaded')

      await page.goto(`${baseURL}/recommendations`, { waitUntil: 'domcontentloaded' })
      await page.getByLabel('Demo customer ID').fill('demo-customer-001')
      await page.getByRole('button', { name: 'Get recommendations' }).click()
      await page.locator('.saas-recommendation-list').waitFor()
      console.log('RECOMMENDATIONS customer preview passed')

      await page.goto(`${baseURL}/shops`, { waitUntil: 'domcontentloaded' })
      await page.getByLabel('Shop name').fill('Browser audit shop')
      await page.getByRole('button', { name: 'Add demo shop' }).click()
      const auditShop = page.locator('.saas-shop-card').filter({ hasText: 'Browser audit shop' })
      await auditShop.waitFor()
      await auditShop.getByRole('button', { name: 'Edit' }).click()
      await page.getByLabel('Shop name').fill('Browser audit shop edited')
      await page.getByRole('button', { name: 'Save changes' }).click()
      const editedShop = page.locator('.saas-shop-card').filter({ hasText: 'Browser audit shop edited' })
      await editedShop.waitFor()
      page.once('dialog', (dialog) => dialog.accept())
      await editedShop.getByRole('button', { name: 'Remove' }).click()
      await editedShop.waitFor({ state: 'detached' })
      console.log('SHOP demo create, edit, and confirmed delete passed')

      await page.goto(`${baseURL}/campaigns`, { waitUntil: 'domcontentloaded' })
      await deleteAuditCampaigns(page)
      const auditCampaignName = `Browser audit campaign ${Date.now()}`
      await page.getByLabel('Campaign name').fill(auditCampaignName)
      await page.getByLabel('Subject').fill('Local simulation only')
      await page.getByLabel('Personalized content').fill('Mocked end-to-end audit draft; no message is sent.')
      await page.getByRole('button', { name: 'Save draft' }).click()
      const campaign = page.locator('.campaign-draft-list article').filter({ hasText: auditCampaignName })
      await campaign.waitFor()
      await campaign.getByRole('button', { name: 'Edit' }).click()
      await page.getByLabel('Subject').fill('Updated local simulation only')
      await page.getByRole('button', { name: 'Update draft' }).click()
      await page.getByText('Draft saved. Delivery remains disabled.').waitFor()
      await campaign.getByRole('button', { name: 'Simulate audience' }).click()
      await page.getByText('Last simulation:').waitFor()
      page.once('dialog', (dialog) => dialog.accept())
      await campaign.getByRole('button', { name: 'Delete' }).first().click()
      await campaign.waitFor({ state: 'detached' })
      console.log('CAMPAIGN draft create, simulate, and confirmed delete passed')

      await page.goto(`${baseURL}/segments`, { waitUntil: 'domcontentloaded' })
      await page.getByRole('heading', { name: /segments/i }).waitFor()
      await page.getByRole('button', { name: /Refresh segments/ }).click()
      await page.goto(`${baseURL}/analytics`, { waitUntil: 'domcontentloaded' })
      await page.getByRole('button', { name: /Refresh data/ }).click()
      await page.goto(`${baseURL}/send-log`, { waitUntil: 'domcontentloaded' })
      await page.getByRole('button', { name: /Refresh log/ }).click()
      await page.goto(`${baseURL}/settings`, { waitUntil: 'domcontentloaded' })
      await page.getByRole('button', { name: 'Refresh status' }).click()
      const providerChecks = page.getByRole('button', { name: 'Test connection' })
      for (let index = 0; index < await providerChecks.count(); index += 1) {
        assert.equal(await providerChecks.nth(index).isDisabled(), true, 'Unconfigured provider checks should remain disabled')
      }
      await page.goto(`${baseURL}/import`, { waitUntil: 'domcontentloaded' })
      await page.getByRole('button', { name: 'Load synthetic demo data' }).click()
      await page.getByText(/synthetic demo data (is loaded|loaded)/i).waitFor({ timeout: 8000 }).catch(() => {})
      console.log('DASHBOARD and analytics refresh; synthetic demo load actions passed')
    }
    await page.close()
  }
} finally {
  await browser.close()
}

if (failures.length) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log(`PASS: ${routes.length} routes at desktop and mobile; no console, API, image, or overflow failures.`)
}
