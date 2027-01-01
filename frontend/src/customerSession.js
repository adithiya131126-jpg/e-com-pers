export const CUSTOMER_SESSION_KEY = 'streetlane-user-session'

export async function loadCustomerAccount({
  apiFetch,
  token,
  includeRecommendations = false,
  onAccount = () => {},
  onRecommendations = () => {},
  onAccountReady = () => {},
}) {
  const headers = { Authorization: `Bearer ${token}` }
  const overview = await apiFetch('/api/account', { headers })
  onAccount(overview)
  onAccountReady()

  if (!includeRecommendations) return { overview, recommendations: null }

  const recommendations = await apiFetch('/api/account/recommendations', { headers })
  onRecommendations(recommendations)
  return { overview, recommendations }
}

export function clearCustomerSessionOnUnauthorized(error, storage = globalThis.localStorage) {
  if (error?.status !== 401) return false
  storage?.removeItem(CUSTOMER_SESSION_KEY)
  return true
}
