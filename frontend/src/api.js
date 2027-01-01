const configuredApiUrl = (import.meta.env?.VITE_API_URL ?? '').trim().replace(/\/$/, '')

// Empty means same-origin. The local Vite server proxies /api to the backend.
export const apiUrl = configuredApiUrl
export const CUSTOMER_SESSION_KEY = 'streetlane-user-session'
export const ADMIN_SESSION_KEY = 'streetlane-admin-session'

const refreshInFlight = new Map()
const roleStorageKeys = { customer: CUSTOMER_SESSION_KEY, admin: ADMIN_SESSION_KEY, owner: ADMIN_SESSION_KEY }

function inferredRole(input, explicitRole) {
  if (explicitRole) return explicitRole
  const path = typeof input === 'string' ? input : input?.url || ''
  if (/\/api\/account(?:\/|\?|$)/.test(path)) return 'customer'
  if (/\/api\/admin(?:\/|\?|$)/.test(path)) return 'admin'
  return null
}

function storedToken(role) {
  if (!role) return ''
  try { return globalThis.localStorage?.getItem(roleStorageKeys[role]) || '' } catch { return '' }
}

function saveToken(role, token) {
  const key = roleStorageKeys[role]
  if (!key) return
  try {
    if (token) globalThis.localStorage?.setItem(key, token)
    else globalThis.localStorage?.removeItem(key)
  } catch { /* Storage can be unavailable in private browsing; the current request can still finish. */ }
}

async function renew(role, fetchImpl) {
  if (refreshInFlight.has(role)) return refreshInFlight.get(role)
  const promise = (async () => {
    let response
    try {
      response = await fetchImpl(`${apiUrl}/api/auth/refresh/${role}`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
      })
    } catch (error) {
      return { kind: 'network-error', error }
    }
    if (response.status === 401 || response.status === 403) return { kind: 'invalid' }
    if (!response.ok) return { kind: 'temporary-error' }
    const payload = await response.json().catch(() => ({}))
    if (typeof payload.access_token !== 'string' || !payload.access_token) return { kind: 'temporary-error' }
    saveToken(role, payload.access_token)
    return { kind: 'success', token: payload.access_token }
  })()
  refreshInFlight.set(role, promise)
  try { return await promise } finally { refreshInFlight.delete(role) }
}

export async function sessionFetch(input, options = {}, explicitRole = null, fetchImpl = fetch) {
  const { sessionRole, ...fetchOptions } = options
  const role = inferredRole(input, explicitRole || sessionRole)
  const originalHeaders = new Headers(fetchOptions.headers || (input instanceof Request ? input.headers : undefined))
  const sessionToken = storedToken(role)
  if (sessionToken && originalHeaders.has('Authorization')) originalHeaders.set('Authorization', `Bearer ${sessionToken}`)
  const requestUrl = input instanceof Request ? input : (/^https?:\/\//i.test(String(input)) ? String(input) : `${apiUrl}${input}`)
  const send = (headers) => fetchImpl(requestUrl, {
    ...fetchOptions, headers, credentials: fetchOptions.credentials || 'include',
  })
  let response = await send(originalHeaders)
  if (response.status !== 401 || !role || !storedToken(role)) return response

  const refreshed = await renew(role, fetchImpl)
  if (refreshed.kind === 'network-error') throw refreshed.error
  if (refreshed.kind === 'temporary-error') {
    return new Response(JSON.stringify({ detail: 'Session renewal is temporarily unavailable.' }), {
      status: 503, headers: { 'Content-Type': 'application/json' },
    })
  }
  if (refreshed.kind === 'invalid') {
    saveToken(role, '')
    return response
  }

  const retryHeaders = new Headers(originalHeaders)
  if (retryHeaders.has('Authorization')) retryHeaders.set('Authorization', `Bearer ${refreshed.token}`)
  response = await send(retryHeaders)
  if (response.status === 401) saveToken(role, '')
  return response
}

export async function apiFetch(path, options = {}) {
  let response
  try {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 30000)
    try { response = await sessionFetch(path, { ...options, signal: options.signal || controller.signal }) }
    finally { clearTimeout(timer) }
  } catch (error) {
    if (error?.name === 'AbortError') throw new Error('The backend request timed out. Check that STREETLANE is running, then retry.')
    throw new Error('STREETLANE backend is not reachable. Start the backend with start.bat, then retry.')
  }
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = typeof payload.detail === 'string' ? payload.detail : 'The request could not be completed.'
    const error = new Error(detail)
    error.status = response.status
    throw error
  }
  return payload
}
