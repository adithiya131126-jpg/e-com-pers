import { sessionFetch } from './api.js'

export async function signInAdmin({ apiUrl, email, password, fetchImpl = fetch }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl}/api/admin/login`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || 'Admin sign in failed.')
  if (result.user?.role !== 'admin') throw new Error('Only the configured STREETLANE administrator can sign in.')
  return result
}

export const ADMIN_SESSION_KEY = 'streetlane-admin-session'

export async function validateAdminSession({ apiUrl, token, fetchImpl = fetch }) {
  if (!token) return null
  const response = await sessionFetch(`${apiUrl}/api/auth/me`, { headers: { Authorization: `Bearer ${token}` } }, 'admin', fetchImpl)
  if (response.status === 401 || response.status === 403) return null
  if (!response.ok) throw new Error('Admin session could not be verified because the backend returned an error.')
  const result = await response.json().catch(() => ({}))
  return result.role === 'admin' ? result : null
}

export async function signOutAdmin({ apiUrl, token, fetchImpl = fetch }) {
  if (!token) return
  await sessionFetch(`${apiUrl}/api/auth/logout`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } }, 'admin', fetchImpl)
}
