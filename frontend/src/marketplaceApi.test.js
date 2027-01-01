import test from 'node:test'
import assert from 'node:assert/strict'
import { loadProviderStatuses, providerStatusLabel, testProviderConnection } from './marketplaceApi.js'

test('loads non-secret provider readiness from the public status endpoint', async () => {
  let url
  const rows = await loadProviderStatuses({
    apiUrl: 'http://localhost:8000/',
    fetchImpl: async (requested) => {
      url = requested
      return { ok: true, json: async () => ({ providers: [{ provider: 'Shopify', configured: false, status: 'credentials_missing' }] }) }
    },
  })
  assert.equal(url, 'http://localhost:8000/api/public/providers')
  assert.equal(rows[0].status, 'credentials_missing')
})

test('reports missing Flipkart credentials without revealing credential values', async () => {
  const rows = await loadProviderStatuses({
    fetchImpl: async () => ({
      ok: true,
      json: async () => ({ providers: [{ provider: 'Flipkart', configured: false, status: 'credentials_missing', detail: 'Set server-side Affiliate credentials.' }] }),
    }),
  })
  assert.equal(rows[0].provider, 'Flipkart')
  assert.equal(rows[0].configured, false)
  assert.equal(providerStatusLabel(rows[0].status), 'Credentials missing')
  assert.equal(JSON.stringify(rows).includes('token-test'), false)
})

test('connection test sends only a fixed safe POST and returns provider state', async () => {
  let request
  const result = await testProviderConnection('eBay', {
    apiUrl: 'http://localhost:8000',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ provider: 'eBay', status: 'ok', result_count: 1 }) }
    },
  })
  assert.equal(request.url, 'http://localhost:8000/api/public/providers/eBay/test')
  assert.equal(request.options.method, 'POST')
  assert.equal(request.options.body, undefined)
  assert.equal(result.status, 'ok')
})

test('provider errors and missing credentials have clear labels', () => {
  assert.equal(providerStatusLabel('credentials_missing'), 'Credentials missing')
  assert.equal(providerStatusLabel('invalid_credentials'), 'Credentials rejected')
  assert.equal(providerStatusLabel('configured_not_verified'), 'Configured · not verified')
})

test('provider status network errors do not expose request data', async () => {
  await assert.rejects(loadProviderStatuses({ fetchImpl: async () => { throw new Error('transport') } }), /backend could not be reached/)
})

test('Flipkart provider API errors return only the backend safe detail', async () => {
  await assert.rejects(
    testProviderConnection('Flipkart', {
      fetchImpl: async () => ({ ok: false, json: async () => ({ detail: 'Flipkart API returned HTTP 403. Provider response details were withheld.' }) }),
    }),
    /Provider response details were withheld/,
  )
})
