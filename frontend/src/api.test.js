import test from 'node:test'
import assert from 'node:assert/strict'
import { apiFetch, sessionFetch } from './api.js'

test('apiFetch preserves backend status for authentication handling', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 401,
    json: async () => ({ detail: 'Authentication token is invalid or expired.' }),
  })
  try {
    await assert.rejects(apiFetch('/api/account'), (error) => {
      assert.equal(error.message, 'Authentication token is invalid or expired.')
      assert.equal(error.status, 401)
      return true
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

function installStorage() {
  const values = new Map()
  const oldStorage = globalThis.localStorage
  globalThis.localStorage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: (key) => values.delete(key),
  }
  return { values, restore: () => { globalThis.localStorage = oldStorage } }
}

test('concurrent expired admin requests share one refresh and retry with its access token', async () => {
  const storage = installStorage()
  storage.values.set('streetlane-admin-session', 'expired-access')
  let refreshes = 0
  const requests = []
  const fetchImpl = async (url, options) => {
    requests.push({ url, options })
    if (String(url).endsWith('/api/auth/refresh/admin')) {
      refreshes += 1
      await new Promise((resolve) => setTimeout(resolve, 5))
      return { ok: true, status: 200, json: async () => ({ access_token: 'rotated-access' }) }
    }
    if (options.headers.get('Authorization') === 'Bearer rotated-access') return { ok: true, status: 200 }
    return { ok: false, status: 401 }
  }
  try {
    const results = await Promise.all([
      sessionFetch('/api/admin/users', { headers: { Authorization: 'Bearer expired-access' } }, 'admin', fetchImpl),
      sessionFetch('/api/admin/products', { headers: { Authorization: 'Bearer expired-access' } }, 'admin', fetchImpl),
    ])
    assert.equal(results.every((response) => response.ok), true)
    assert.equal(refreshes, 1)
    assert.equal(storage.values.get('streetlane-admin-session'), 'rotated-access')
    assert.equal(requests.filter(({ url }) => !String(url).endsWith('/api/auth/refresh/admin')).length, 4)
    assert.ok(requests.every(({ options }) => options.credentials === 'include'))
  } finally { storage.restore() }
})

test('expired customer access token restores from the refresh cookie and retries the account request', async () => {
  const storage = installStorage()
  storage.values.set('streetlane-user-session', 'expired-customer')
  const requests = []
  const fetchImpl = async (url, options) => {
    requests.push({ url, options })
    if (String(url).endsWith('/api/auth/refresh/customer')) {
      return { ok: true, status: 200, json: async () => ({ access_token: 'restored-customer' }) }
    }
    return options.headers.get('Authorization') === 'Bearer restored-customer'
      ? { ok: true, status: 200 }
      : { ok: false, status: 401 }
  }
  try {
    const response = await sessionFetch('/api/account', { headers: { Authorization: 'Bearer expired-customer' } }, null, fetchImpl)
    assert.equal(response.ok, true)
    assert.equal(storage.values.get('streetlane-user-session'), 'restored-customer')
    assert.equal(requests.length, 3)
    assert.equal(requests[1].options.credentials, 'include')
    assert.equal(requests[2].options.headers.get('Authorization'), 'Bearer restored-customer')
  } finally { storage.restore() }
})

test('customer refresh failure clears only the customer session', async () => {
  const storage = installStorage()
  storage.values.set('streetlane-user-session', 'expired-customer')
  storage.values.set('streetlane-admin-session', 'valid-admin')
  let calls = 0
  const fetchImpl = async (url) => {
    calls += 1
    return String(url).endsWith('/api/auth/refresh/customer')
      ? { ok: false, status: 401 }
      : { ok: false, status: 401 }
  }
  try {
    const response = await sessionFetch('/api/account', { headers: { Authorization: 'Bearer expired-customer' } }, null, fetchImpl)
    assert.equal(response.status, 401)
    assert.equal(storage.values.has('streetlane-user-session'), false)
    assert.equal(storage.values.get('streetlane-admin-session'), 'valid-admin')
    assert.equal(calls, 2)
  } finally { storage.restore() }
})

test('temporary refresh errors preserve the saved session for retry', async () => {
  const storage = installStorage()
  storage.values.set('streetlane-admin-session', 'expired-admin')
  const fetchImpl = async (url) => String(url).endsWith('/api/auth/refresh/admin')
    ? { ok: false, status: 503 }
    : { ok: false, status: 401 }
  try {
    const response = await sessionFetch('/api/admin/users', { headers: { Authorization: 'Bearer expired-admin' } }, null, fetchImpl)
    assert.equal(response.status, 503)
    assert.equal(storage.values.get('streetlane-admin-session'), 'expired-admin')
  } finally { storage.restore() }
})
