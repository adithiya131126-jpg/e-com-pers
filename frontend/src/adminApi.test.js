import test from 'node:test'
import assert from 'node:assert/strict'
import { adminHeaders, discoverAdminAccess } from './adminApi.js'

test('a missing session cannot discover admin access', async () => {
  let request
  const mode = await discoverAdminAccess({
    apiUrl: 'http://localhost:8000',
    fetchImpl: async (url) => {
      request = url
      return { ok: true, json: async () => ({ local_admin: true }) }
    },
  })

  assert.equal(request, undefined)
  assert.equal(mode, '')
  assert.deepEqual(adminHeaders(mode), {})
})

test('signed admin sessions become bearer authorization headers', async () => {
  globalThis.localStorage = { getItem: () => 'saved-token', removeItem: () => {} }
  let request
  const mode = await discoverAdminAccess({
    apiUrl: 'https://shop.example.test',
    fetchImpl: async (url, options) => { request = { url, options }; return { ok: true, json: async () => ({ role: 'admin' }) } },
  })
  assert.equal(request.url, 'https://shop.example.test/api/auth/me')
  assert.equal(request.options.headers.get('Authorization'), 'Bearer saved-token')
  assert.equal(mode, 'saved-token')
  assert.deepEqual(adminHeaders('signed-token'), { Authorization: 'Bearer signed-token' })
  delete globalThis.localStorage
})

test('expired admin session is cleared but a temporary backend error preserves it', async () => {
  let token = 'saved-token'
  globalThis.localStorage = {
    getItem: () => token,
    removeItem: () => { token = '' },
  }
  const expired = await discoverAdminAccess({
    apiUrl: '',
    fetchImpl: async () => ({ ok: false, status: 401 }),
  })
  assert.equal(expired, '')
  assert.equal(token, '')

  token = 'saved-token'
  await assert.rejects(discoverAdminAccess({
    apiUrl: '',
    fetchImpl: async () => ({ ok: false, status: 503 }),
  }), /could not be verified/)
  assert.equal(token, 'saved-token')
  delete globalThis.localStorage
})
