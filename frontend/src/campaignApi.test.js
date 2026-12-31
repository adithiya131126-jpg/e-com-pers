import test from 'node:test'
import assert from 'node:assert/strict'
import { previewCampaignTarget, runCampaignTarget } from './campaignApi.js'

test('campaign preview posts the chosen segment and uses admin authorization', async () => {
  let request
  const data = { candidate_count: 4, previews: [{ recipient: 'qa@example.test' }] }
  const result = await previewCampaignTarget({
    apiUrl: 'https://api.example.test/', accessToken: 'admin-token',
    targetType: 'segment', targetId: 'Loyal regulars',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => data }
    },
  })
  assert.equal(request.url, 'https://api.example.test/api/admin/campaigns/target-preview')
  assert.equal(request.options.headers.Authorization, 'Bearer admin-token')
  assert.deepEqual(JSON.parse(request.options.body), { target_type: 'segment', target_id: 'Loyal regulars' })
  assert.deepEqual(result, data)
})

test('campaign run sends a confirmation action request for a rule', async () => {
  let request
  await runCampaignTarget({
    apiUrl: '', accessToken: '', targetType: 'rule', targetId: 'inactive_customer',
    fetchImpl: async (url, options) => {
      request = { url, options }
      return { ok: true, json: async () => ({ summary: { sent: 1 } }) }
    },
  })
  assert.equal(request.url, '/api/admin/campaigns/target-run')
  assert.equal(request.options.method, 'POST')
  assert.deepEqual(JSON.parse(request.options.body), { target_type: 'rule', target_id: 'inactive_customer' })
})
