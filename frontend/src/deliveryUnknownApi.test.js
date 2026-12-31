import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchUnknownDeliveries, resolveUnknownDelivery } from './deliveryUnknownApi.js'

test('unknown delivery list uses the authenticated, tenant-scoped endpoint', async () => {
  let request
  const attempts = [{ id: 'attempt-1', resolution_history: [] }]
  const result = await fetchUnknownDeliveries({
    apiUrl: 'https://api.example.test/', accessToken: 'owner-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ attempts }) }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/campaigns/delivery-unknown')
  assert.equal(request.options.headers.Authorization, 'Bearer owner-token')
  assert.deepEqual(result, attempts)
})

test('resolution sends the explicit no-delivery confirmation and operator note', async () => {
  let request
  await resolveUnknownDelivery({
    apiUrl: '', accessToken: 'owner-token', attemptId: 'attempt / one',
    state: 'confirmed_not_delivered', note: 'Provider log confirms rejection.', confirmNoDelivery: true,
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ status: 'delivery_unknown' }) }
    },
  })
  assert.equal(request.url, '/api/admin/campaigns/delivery-unknown/attempt%20%2F%20one/resolve')
  assert.deepEqual(JSON.parse(request.options.body), {
    state: 'confirmed_not_delivered', note: 'Provider log confirms rejection.', confirm_no_delivery: true,
  })
})

test('resolution API errors are shown to the caller', async () => {
  await assert.rejects(() => fetchUnknownDeliveries({
    apiUrl: '', accessToken: '',
    fetchImpl: async () => ({ ok: false, json: async () => ({ detail: 'Workspace owner permissions are required.' }) }),
  }), /Workspace owner permissions are required/)
})
