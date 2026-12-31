import { adminHeaders } from './adminApi.js'

export async function fetchSegments({ apiUrl, accessToken, fetchImpl = fetch }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/admin/segments`, {
      headers: adminHeaders(accessToken),
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Segment data could not be loaded.')
  return result
}

export function customerProfileHref(customerId) {
  return `/customers?customer=${encodeURIComponent(customerId)}`
}
