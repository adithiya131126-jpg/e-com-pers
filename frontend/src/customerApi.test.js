import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchCustomerProfile, fetchCustomers } from './customerApi.js'

test('customer search loads the protected admin directory', async () => {
  let request
  const customers = [{ id: 'c1', name: 'Asha', email: 'asha@example.com' }]
  const result = await fetchCustomers({
    apiUrl: 'https://api.example.test/', accessToken: 'admin-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => customers }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/customers')
  assert.equal(request.options.headers.Authorization, 'Bearer admin-token')
  assert.deepEqual(result, customers)
})

test('customer profile URL safely encodes its ID and reports missing profiles', async () => {
  let url
  await assert.rejects(() => fetchCustomerProfile({
    apiUrl: '', customerId: 'customer/one', accessToken: '',
    fetchImpl: async (requestUrl) => {
      url = requestUrl
      return { ok: false, json: async () => ({ detail: 'Customer not found.' }) }
    },
  }), /Customer not found/)
  assert.equal(url, '/api/admin/customers/customer%2Fone/profile')
})
