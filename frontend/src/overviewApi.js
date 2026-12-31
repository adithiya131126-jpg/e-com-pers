import { adminHeaders } from './adminApi.js'

export async function fetchOverview({ apiUrl, accessToken, fetchImpl = fetch }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/admin/overview`, {
      headers: adminHeaders(accessToken),
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = typeof result.detail === 'string' ? result.detail : 'Overview data could not be loaded.'
    throw new Error(detail)
  }
  return result
}
