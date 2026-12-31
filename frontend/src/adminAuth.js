export async function signInAdmin({ apiUrl, email, password, fetchImpl = fetch }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl}/api/admin/login`, {
      method: 'POST',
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
  const response = await fetchImpl(`${apiUrl}/api/auth/me`, { headers: { Authorization: `Bearer ${token}` } })
  if (!response.ok) return null
  const result = await response.json().catch(() => ({}))
  return result.role === 'admin' ? result : null
}

export async function signOutAdmin({ apiUrl, token, fetchImpl = fetch }) {
  if (!token) return
  await fetchImpl(`${apiUrl}/api/auth/logout`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
}
