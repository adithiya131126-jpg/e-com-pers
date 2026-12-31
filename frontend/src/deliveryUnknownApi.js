import { adminHeaders } from './adminApi.js'

async function requestJson(url, options, fetchImpl) {
  let response
  try {
    response = await fetchImpl(url, options)
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Delivery resolution request failed.')
  return result
}

export async function fetchUnknownDeliveries({ apiUrl, accessToken, fetchImpl = fetch }) {
  const base = apiUrl.replace(/\/$/, '')
  const result = await requestJson(`${base}/api/admin/campaigns/delivery-unknown`, {
    headers: adminHeaders(accessToken),
  }, fetchImpl)
  return Array.isArray(result.attempts) ? result.attempts : []
}

export async function resolveUnknownDelivery({
  apiUrl, accessToken, attemptId, state, note, confirmNoDelivery = false, fetchImpl = fetch,
}) {
  const base = apiUrl.replace(/\/$/, '')
  return requestJson(`${base}/api/admin/campaigns/delivery-unknown/${encodeURIComponent(attemptId)}/resolve`, {
    method: 'POST',
    headers: adminHeaders(accessToken, { 'Content-Type': 'application/json' }),
    body: JSON.stringify({ state, note, confirm_no_delivery: confirmNoDelivery }),
  }, fetchImpl)
}
