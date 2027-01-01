import test from 'node:test'
import assert from 'node:assert/strict'
import { clearCustomerSessionOnUnauthorized, CUSTOMER_SESSION_KEY, loadCustomerAccount } from './customerSession.js'

test('an unauthorized customer session is cleared after token expiry or invalidation', () => {
  const removed = []
  const storage = { removeItem: (key) => removed.push(key) }

  assert.equal(clearCustomerSessionOnUnauthorized({ status: 401 }, storage), true)
  assert.deepEqual(removed, [CUSTOMER_SESSION_KEY])
})

test('transient backend errors do not discard the customer session', () => {
  const removed = []
  const storage = { removeItem: (key) => removed.push(key) }

  assert.equal(clearCustomerSessionOnUnauthorized({ status: 503 }, storage), false)
  assert.deepEqual(removed, [])
})

test('account loading completes before a slow recommendations response', async () => {
  let resolveRecommendations
  let resolveAccountReady
  let recommendationsLoaded = false
  const ready = new Promise((resolve) => { resolveAccountReady = resolve })
  const recommendationsPromise = new Promise((resolve) => { resolveRecommendations = resolve })
  const account = { user: { name: 'Customer', interests: [], marketing_consent: false } }
  const recommendationData = { recommendations: [{ id: 'product-1' }] }
  const calls = []

  const loading = loadCustomerAccount({
    apiFetch: (path) => {
      calls.push(path)
      return path === '/api/account' ? Promise.resolve(account) : recommendationsPromise
    },
    token: 'customer-token',
    includeRecommendations: true,
    onAccount: (value) => assert.equal(value, account),
    onRecommendations: (value) => { recommendationsLoaded = value === recommendationData },
    onAccountReady: resolveAccountReady,
  })

  await ready
  assert.deepEqual(calls, ['/api/account', '/api/account/recommendations'])
  assert.equal(recommendationsLoaded, false)

  resolveRecommendations(recommendationData)
  await loading
  assert.equal(recommendationsLoaded, true)
})
