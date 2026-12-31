import { adminHeaders } from './adminApi.js'

export async function fetchSendLog({ apiUrl, accessToken, fetchImpl = fetch }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/admin/campaigns/send-log`, {
      headers: adminHeaders(accessToken),
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Send log could not be loaded.')
  return Array.isArray(result.entries) ? result.entries : []
}
