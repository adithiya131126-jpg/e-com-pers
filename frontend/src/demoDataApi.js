const root = (apiUrl = '') => `${apiUrl.replace(/\/$/, '')}/api/admin/demo`

async function request(path, options = {}, apiUrl = '') {
  let response
  try {
    response = await fetch(`${root(apiUrl)}${path}`, options)
  } catch {
    throw new Error('Backend is not reachable. Start the local demo API and try again.')
  }
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Demo workspace request failed.')
  return payload
}

export const fetchDemoStatus = (apiUrl) => request('/status', {}, apiUrl)
export const fetchDemoCustomers = (apiUrl, search = '') => request(`/customers${search ? `?search=${encodeURIComponent(search)}` : ''}`, {}, apiUrl)
export const fetchDemoProfile = (apiUrl, customerId) => request(`/customers/${encodeURIComponent(customerId)}/profile`, {}, apiUrl)
export const fetchDemoOverview = (apiUrl) => request('/overview', {}, apiUrl)
export const loadDemoData = (apiUrl) => request('/load', { method: 'POST' }, apiUrl)
export const resetDemoData = (apiUrl) => request('/reset', { method: 'POST' }, apiUrl)
