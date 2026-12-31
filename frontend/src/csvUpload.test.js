import test from 'node:test'
import assert from 'node:assert/strict'
import { uploadCsv } from './csvUpload.js'

test('CSV upload sends raw file text with the current admin credential', async () => {
  let request
  const result = await uploadCsv({
    apiUrl: 'http://localhost:8000/',
    entity: 'customers',
    file: { text: async () => 'id,name\nc1,Asha\n' },
    accessToken: 'admin-token',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ created: 1, updated: 0 }) }
    },
  })
  assert.equal(request.url, 'http://localhost:8000/api/admin/import/customers')
  assert.equal(request.options.headers.Authorization, 'Bearer admin-token')
  assert.equal(request.options.headers['Content-Type'], 'text/csv; charset=utf-8')
  assert.equal(request.options.body, 'id,name\nc1,Asha\n')
  assert.deepEqual(result, { created: 1, updated: 0 })
})

test('CSV upload surfaces row validation errors from the API', async () => {
  await assert.rejects(() => uploadCsv({
    apiUrl: '', entity: 'orders', file: { text: async () => 'bad' }, accessToken: '',
    fetchImpl: async () => ({
      ok: false,
      json: async () => ({ detail: { message: 'Nothing imported.', errors: ['Row 2: invalid product.'] } }),
    }),
  }), /Nothing imported\.\nRow 2: invalid product\./)
})
