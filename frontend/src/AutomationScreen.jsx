import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { adminHeaders, discoverAdminAccess } from './adminApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export default function AutomationScreen() {
  const [token, setToken] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => { discoverAdminAccess({ apiUrl }).then((access) => access && setToken(access)).catch(() => setError('Backend is not reachable.')) }, [])
  useEffect(() => {
    if (!token) return
    sessionFetch(`${apiUrl}/api/admin/campaigns`, { headers: adminHeaders(token) }).then(async (response) => { const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Automation settings could not be loaded.'); setData(result) }).catch((requestError) => setError(requestError.message))
  }, [token])
  if (!token) return <DemoUnavailable title="Local demo automation unavailable" detail={error} />

  return <><div className="saas-page-heading"><div><p className="saas-eyebrow">Lifecycle marketing</p><h1>Marketing Automation</h1><p>Review audience rules and campaign simulations. Delivery remains disabled.</p></div><a className="saas-primary-link" href="/campaigns">Open campaign management</a></div>{error && <p className="saas-message is-error" role="alert">{error}</p>}
    {data && <section className="saas-metric-grid"><article className="saas-metric-card"><span>Campaign mode</span><strong className="saas-metric-label">Draft / simulation</strong><small>Email and SMS delivery are disabled.</small></article><article className="saas-metric-card"><span>Schedule interval</span><strong>{data.schedule_hours}h</strong><small>Schedule metadata only; workers do not deliver.</small></article><article className="saas-metric-card"><span>Campaign channels</span><strong className="saas-metric-label">Disabled</strong><small>No external email/SMS calls are made.</small></article></section>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Available journeys</h2><p>Draft journey definitions and audience previews.</p></div></div>{!data && <p className="saas-loading">Loading automation settings…</p>}<div className="saas-journey-list">{data?.campaigns?.map((campaign) => <article key={campaign.id}><span className="saas-journey-icon">{campaign.name.slice(0, 1)}</span><div><h3>{campaign.name}</h3><p>{campaign.description}</p></div><span className="saas-pill">{campaign.enabled ? 'Simulation schedule listed · no delivery' : 'Draft · delivery disabled'}</span></article>)}</div></section>
    <section className="saas-card saas-notice-card"><strong>Campaign simulation safety</strong><p>Audience targeting, content preview, and synthetic analytics remain available. Scheduled jobs are held and delivery/retry endpoints reject requests. Open Campaign Management to preview and simulate an audience.</p><a href="/campaigns">Open campaign management</a></section>
  </>
}
