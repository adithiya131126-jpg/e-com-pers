import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchOverview } from './overviewApi.js'

test('overview requests current API metrics with the admin token', async () => {
  let request
  const data = { customers: 4, orders: 8, revenue: 11940, products: 8, segments: [], is_empty: false }
  const result = await fetchOverview({
    apiUrl: 'https://api.example.test/',
    accessToken: 'signed-admin-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => data }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/overview')
  assert.equal(request.options.headers.Authorization, 'Bearer signed-admin-token')
  assert.deepEqual(result, data)
})

test('overview API errors are available for the screen retry state', async () => {
  await assert.rejects(() => fetchOverview({
    apiUrl: '', accessToken: '',
    fetchImpl: async () => ({ ok: false, json: async () => ({ detail: 'Admin access required.' }) }),
  }), /Admin access required/)
})
