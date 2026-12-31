import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchSendLog } from './sendLogApi.js'

test('send log requests the protected safe log endpoint', async () => {
  let request
  const entries = [{ status: 'preview', campaign_name: 'Loyal regulars segment', segment: 'Loyal regulars' }]
  const result = await fetchSendLog({
    apiUrl: 'https://api.example.test/', accessToken: 'admin-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ entries }) }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/campaigns/send-log')
  assert.equal(request.options.headers.Authorization, 'Bearer admin-token')
  assert.deepEqual(result, entries)
})

test('send log surfaces API errors and safely handles empty payloads', async () => {
  await assert.rejects(() => fetchSendLog({
    apiUrl: '', accessToken: '', fetchImpl: async () => ({ ok: false, json: async () => ({ detail: 'Admin access required.' }) }),
  }), /Admin access required/)
  assert.deepEqual(await fetchSendLog({
    apiUrl: '', accessToken: '', fetchImpl: async () => ({ ok: true, json: async () => ({ entries: null }) }),
  }), [])
})
