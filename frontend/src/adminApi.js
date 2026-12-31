import { ADMIN_SESSION_KEY } from './adminAuth.js'

export const LOCAL_ADMIN_ACCESS = 'local-development'

export async function discoverAdminAccess({ apiUrl, fetchImpl = fetch }) {
  const token = globalThis.localStorage?.getItem(ADMIN_SESSION_KEY) || ''
  if (!token) return ''
  const response = await fetchImpl(`${apiUrl}/api/auth/me`, { headers: { Authorization: `Bearer ${token}` } })
  if (!response.ok) { globalThis.localStorage?.removeItem(ADMIN_SESSION_KEY); return '' }
  const user = await response.json().catch(() => ({}))
  return user.role === 'admin' ? token : ''
}

export function adminHeaders(accessToken, extra = {}) {
  const headers = { ...extra }
  if (accessToken && accessToken !== LOCAL_ADMIN_ACCESS) {
    headers.Authorization = `Bearer ${accessToken}`
  }
  return headers
}
