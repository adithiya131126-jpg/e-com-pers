import { adminHeaders } from './adminApi.js'

export async function uploadCsv({ apiUrl, entity, file, accessToken, fetchImpl = fetch }) {
  if (!file) throw new Error('Choose a CSV file first.')
  let body
  try {
    body = await file.text()
  } catch {
    throw new Error('This file could not be read. Choose a UTF-8 CSV file and try again.')
  }
  let response
  try {
    response = await fetchImpl(`${apiUrl.replace(/\/$/, '')}/api/admin/import/${entity}`, {
      method: 'POST',
      headers: adminHeaders(accessToken, { 'Content-Type': 'text/csv; charset=utf-8' }),
      body,
    })
  } catch {
    throw new Error('Backend is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = result.detail
    const message = typeof detail === 'string' ? detail : detail?.message
    const errors = detail?.errors || []
    throw new Error([message || 'CSV import failed.', ...errors].join('\n'))
  }
  return result
}
