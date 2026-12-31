import test from 'node:test'
import assert from 'node:assert/strict'
import { sendManualRecipientTestEmail, validateGmailRecipient } from './manualTestEmail.js'

test('email validation reports that delivery is disabled', () => {
  assert.match(validateGmailRecipient('client+order@gmail.com'), /disabled by system policy/)
})

test('manual test email is always rejected without making a network request', async () => {
  let calls = 0
  await assert.rejects(
    sendManualRecipientTestEmail({
      apiUrl: 'http://localhost:8000',
      recipient: 'client+order@gmail.com',
      testEmail: 'client+order@gmail.com',
      accessToken: 'test-access-token',
      fetchImpl: async () => { calls += 1 },
    }),
    /disabled by system policy.*No email was sent/,
  )
  assert.equal(calls, 0)
})
