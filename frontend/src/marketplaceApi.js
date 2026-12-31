export async function loadProviderStatuses({ apiUrl = '', fetchImpl = fetch } = {}) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/public/providers`)
  } catch {
    throw new Error('Marketplace status is unavailable because the backend could not be reached.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || 'Marketplace status could not be loaded.')
  return Array.isArray(result.providers) ? result.providers : []
}

export async function testProviderConnection(provider, { apiUrl = '', fetchImpl = fetch } = {}) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/public/providers/${encodeURIComponent(provider)}/test`, { method: 'POST' })
  } catch {
    throw new Error('The marketplace connection test could not reach the backend.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || 'Marketplace connection test failed.')
  return result
}

export function providerStatusLabel(status) {
  return ({
    credentials_missing: 'Credentials missing',
    verified: 'Verified',
    configured_not_verified: 'Configured · not verified',
    ok: 'Verified',
    cached: 'Verified · cached result',
    rate_limited: 'Provider rate limited',
    invalid_credentials: 'Credentials rejected',
    provider_error: 'Provider check failed',
  })[status] || 'Not verified'
}
