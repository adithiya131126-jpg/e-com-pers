import { adminHeaders } from './adminApi.js'

async function getJson(url, accessToken, fetchImpl) {
  let response
  try {
    response = await fetchImpl(url, { headers: adminHeaders(accessToken) })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Customer data could not be loaded.')
  return result
}

export function fetchCustomers({ apiUrl, accessToken, fetchImpl = fetch }) {
  return getJson(`${apiUrl.replace(/\/$/, '')}/api/admin/customers`, accessToken, fetchImpl)
}

export function fetchCustomerProfile({ apiUrl, customerId, accessToken, fetchImpl = fetch }) {
  return getJson(`${apiUrl.replace(/\/$/, '')}/api/admin/customers/${encodeURIComponent(customerId)}/profile`, accessToken, fetchImpl)
}
