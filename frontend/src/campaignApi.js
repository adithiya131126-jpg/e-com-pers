import { adminHeaders } from './adminApi.js'

async function requestJson({ apiUrl, path, accessToken, method = 'GET', body, fetchImpl }) {
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}${path}`, {
      method,
      headers: adminHeaders(accessToken, body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Campaign data could not be loaded.')
  return result
}

export function fetchCampaignSettings(options) {
  return requestJson({ ...options, path: '/api/admin/campaigns', fetchImpl: options.fetchImpl || fetch })
}

export function fetchCampaignSegments(options) {
  return requestJson({ ...options, path: '/api/admin/segments', fetchImpl: options.fetchImpl || fetch })
}

export function previewCampaignTarget({ apiUrl, accessToken, targetType, targetId, fetchImpl = fetch }) {
  return requestJson({
    apiUrl, accessToken, fetchImpl, path: '/api/admin/campaigns/target-preview', method: 'POST',
    body: { target_type: targetType, target_id: targetId },
  })
}

export function runCampaignTarget({ apiUrl, accessToken, targetType, targetId, fetchImpl = fetch }) {
  return requestJson({
    apiUrl, accessToken, fetchImpl, path: '/api/admin/campaigns/target-run', method: 'POST',
    body: { target_type: targetType, target_id: targetId },
  })
}
