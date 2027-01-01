import test from 'node:test'
import assert from 'node:assert/strict'
import { signInAdmin, validateAdminSession } from './adminAuth.js'

test('admin sign in posts credentials only to backend and returns a token', async () => {
  let request
  const result = await signInAdmin({
    apiUrl: 'http://localhost:8000',
    email: 'admin@example.test',
    password: 'dummy-test-password',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return {
        ok: true,
        json: async () => ({ access_token: 'test-token', user: { role: 'admin' } }),
      }
    },
  })

  assert.equal(request.url, 'http://localhost:8000/api/admin/login')
  assert.equal(request.options.method, 'POST')
  assert.deepEqual(JSON.parse(request.options.body), {
    email: 'admin@example.test', password: 'dummy-test-password',
  })
  assert.equal(result.access_token, 'test-token')
})

test('non-admin account cannot open the dashboard', async () => {
  await assert.rejects(
    signInAdmin({
      apiUrl: 'http://localhost:8000', email: 'customer@example.test', password: 'dummy-test-password',
      fetchImpl: async () => ({
        ok: true,
        json: async () => ({ access_token: 'customer-token', user: { role: 'customer' } }),
      }),
    }),
    /configured STREETLANE administrator/,
  )
})

test('owner account cannot sign in to the single-admin dashboard', async () => {
  await assert.rejects(signInAdmin({
    apiUrl: '', email: 'owner@example.test', password: 'dummy-test-password',
    fetchImpl: async () => ({ ok: true, json: async () => ({ access_token: 'owner-token', user: { role: 'owner' } }) }),
  }), /configured STREETLANE administrator/)
})

test('login failures show the backend authentication message', async () => {
  await assert.rejects(
    signInAdmin({
      apiUrl: 'http://localhost:8000', email: 'admin@example.test', password: 'wrong-test-password',
      fetchImpl: async () => ({
        ok: false,
        json: async () => ({ detail: 'Password is incorrect.' }),
      }),
    }),
    /Password is incorrect/,
  )
})

test('backend connection failures show a clear message', async () => {
  await assert.rejects(
    signInAdmin({
      apiUrl: 'http://localhost:8000', email: 'admin@example.test', password: 'dummy-test-password',
      fetchImpl: async () => { throw new TypeError('Failed to fetch') },
    }),
    /Backend is not reachable/,
  )
})

test('missing admin account message is shown clearly', async () => {
  await assert.rejects(
    signInAdmin({
      apiUrl: 'http://localhost:8000', email: 'missing@example.test', password: 'dummy-test-password',
      fetchImpl: async () => ({
        ok: false,
        json: async () => ({ detail: 'Workspace owner account not found. Register a business workspace first.' }),
      }),
    }),
    /Workspace owner account not found/,
  )
})

test('admin session validation distinguishes expiry from temporary backend failure', async () => {
  const expired = await validateAdminSession({
    apiUrl: '', token: 'test-token',
    fetchImpl: async () => ({ ok: false, status: 401 }),
  })
  assert.equal(expired, null)

  await assert.rejects(validateAdminSession({
    apiUrl: '', token: 'test-token',
    fetchImpl: async () => ({ ok: false, status: 503 }),
  }), /could not be verified/)
})
