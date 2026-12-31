import test from 'node:test'
import assert from 'node:assert/strict'
import { customerProfileHref, fetchSegments } from './segmentsApi.js'

test('segments API loads the protected RFM and K-Means group data', async () => {
  let request
  const data = { method: 'RFM + K-Means', data_status: 'limited_data', segments: [] }
  const result = await fetchSegments({
    apiUrl: 'https://api.example.test/', accessToken: 'admin-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => data }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/segments')
  assert.equal(request.options.headers.Authorization, 'Bearer admin-token')
  assert.deepEqual(result, data)
})

test('customer links open the selected customer profile', () => {
  assert.equal(customerProfileHref('sample customer/1'), '/customers?customer=sample%20customer%2F1')
})
