export async function discoveryRequest(path, options = {}, apiUrl = '') {
  const response = await fetch(`${apiUrl.replace(/\/$/, '')}${path}`, options)
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(body.detail || 'Product discovery is unavailable.')
  return body
}

export const fetchDiscovery = (apiUrl, params = '') => discoveryRequest(`/api/public/discovery${params ? `?${params}` : ''}`, {}, apiUrl)
export const fetchMarketplaceProviders = (apiUrl) => discoveryRequest('/api/public/providers', {}, apiUrl)
export const fetchDemoShoppers = (apiUrl) => discoveryRequest('/api/public/demo-shoppers', {}, apiUrl)
export const fetchDemoRecommendations = (apiUrl, shopperId) => discoveryRequest(`/api/public/recommendations/${encodeURIComponent(shopperId)}`, {}, apiUrl)
export const recordDemoSearch = (apiUrl, payload) => discoveryRequest('/api/public/demo-search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }, apiUrl)
