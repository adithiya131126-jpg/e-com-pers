import { ADMIN_SESSION_KEY } from './adminAuth.js'
import { sessionFetch } from './api.js'

export const LOCAL_ADMIN_ACCESS = 'local-development'

export async function discoverAdminAccess({ apiUrl, fetchImpl = fetch }) {
  const token = globalThis.localStorage?.getItem(ADMIN_SESSION_KEY) || ''
  if (!token) return ''
  const response = await sessionFetch(`${apiUrl}/api/auth/me`, { headers: { Authorization: `Bearer ${token}` } }, 'admin', fetchImpl)
  if (response.status === 401 || response.status === 403) {
    globalThis.localStorage?.removeItem(ADMIN_SESSION_KEY)
    return ''
  }
  if (!response.ok) throw new Error('Admin session could not be verified because the backend returned an error.')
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
