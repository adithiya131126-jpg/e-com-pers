import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchDemoCustomers, fetchDemoProfile, loadDemoData, resetDemoData } from './demoDataApi.js'

test('demo customer search safely encodes an email query', async () => {
  const originalFetch = globalThis.fetch
  let requested
  globalThis.fetch = async (url) => { requested = String(url); return { ok: true, json: async () => [{ id: 'demo-customer-1' }] } }
  try {
    assert.equal((await fetchDemoCustomers('/api', 'a+b@example.com'))[0].id, 'demo-customer-1')
    assert.match(requested, /search=a%2Bb%40example.com/)
  } finally { globalThis.fetch = originalFetch }
})

test('demo customer search sends the query to the backend API', async () => {
  const originalFetch = globalThis.fetch
  let requested
  globalThis.fetch = async (url) => { requested = String(url); return { ok: true, json: async () => [{ id: 'demo-customer-005' }] } }
  try {
    const rows = await fetchDemoCustomers('http://127.0.0.1:8010/', 'Demo Customer 005')
    assert.equal(requested, 'http://127.0.0.1:8010/api/admin/demo/customers?search=Demo%20Customer%20005')
    assert.equal(rows[0].id, 'demo-customer-005')
  } finally { globalThis.fetch = originalFetch }
})

test('demo profile lookup encodes the customer ID', async () => {
  const originalFetch = globalThis.fetch
  let requested
  globalThis.fetch = async (url) => { requested = String(url); return { ok: true, json: async () => ({ customer: { id: 'demo/a' }, recommendations: [] }) } }
  try {
    await fetchDemoProfile('', 'demo/a')
    assert.equal(requested, '/api/admin/demo/customers/demo%2Fa/profile')
  } finally { globalThis.fetch = originalFetch }
})

test('load and reset invoke only synthetic workspace endpoints', async () => {
  const originalFetch = globalThis.fetch
  const requests = []
  globalThis.fetch = async (url, options = {}) => { requests.push([String(url), options.method || 'GET']); return { ok: true, json: async () => ({ loaded: true }) } }
  try {
    await loadDemoData('')
    await resetDemoData('')
    assert.deepEqual(requests, [['/api/admin/demo/load', 'POST'], ['/api/admin/demo/reset', 'POST']])
  } finally { globalThis.fetch = originalFetch }
})
