export function validateGmailRecipient(_value) {
  return 'Email delivery is disabled by system policy.'
}

export async function sendManualRecipientTestEmail() {
  throw new Error('Email delivery is disabled by system policy. No email was sent.')
}
