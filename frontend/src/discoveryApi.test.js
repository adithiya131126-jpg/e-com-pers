import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchDemoRecommendations, fetchDiscovery, fetchMarketplaceProviders, recordDemoSearch } from './discoveryApi.js'

test('product filters and sort parameters are sent to the public catalogue', async () => {
  const originalFetch = globalThis.fetch
  let requested
  globalThis.fetch = async (url) => { requested = String(url); return { ok: true, json: async () => ({ products: [], total: 0 }) } }
  try {
    await fetchDiscovery('/api', 'query=shoe&category=Sneakers&min_price=10&sort=rating')
    assert.equal(requested, '/api/api/public/discovery?query=shoe&category=Sneakers&min_price=10&sort=rating')
  } finally { globalThis.fetch = originalFetch }
})

test('demo personalization encodes persona IDs and search events stay synthetic', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options = {}) => { calls.push([String(url), options]); return { ok: true, json: async () => ({ shopper: { id: 'demo/1' } }) } }
  try {
    await fetchDemoRecommendations('', 'demo/1')
    await recordDemoSearch('', { shopper_id: 'demo/1', query: 'boots', product_ids: ['p1'] })
    assert.equal(calls[0][0], '/api/public/recommendations/demo%2F1')
    assert.equal(calls[1][0], '/api/public/demo-search')
    assert.equal(calls[1][1].method, 'POST')
    assert.match(calls[1][1].body, /"shopper_id":"demo\/1"/)
  } finally { globalThis.fetch = originalFetch }
})

test('marketplace filters are forwarded and provider status has a public endpoint', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url) => { calls.push(String(url)); return { ok: true, json: async () => ({ providers: [{ provider: 'eBay', configured: false }] }) } }
  try {
    await fetchDiscovery('', 'query=boots&marketplace=eBay')
    const response = await fetchMarketplaceProviders('/api')
    assert.equal(calls[0], '/api/public/discovery?query=boots&marketplace=eBay')
    assert.equal(calls[1], '/api/api/public/providers')
    assert.equal(response.providers[0].configured, false)
  } finally { globalThis.fetch = originalFetch }
})
