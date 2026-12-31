import { useEffect, useState } from 'react'
import { loadProviderStatuses, providerStatusLabel, testProviderConnection } from './marketplaceApi.js'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export default function SettingsScreen() {
  const [providers, setProviders] = useState([])
  const [loading, setLoading] = useState(true)
  const [testing, setTesting] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh() {
    setLoading(true)
    setError('')
    try { setProviders(await loadProviderStatuses({ apiUrl })) }
    catch (failure) { setError(failure.message) }
    finally { setLoading(false) }
  }

  useEffect(() => { void refresh() }, [])

  async function test(provider) {
    setTesting(provider)
    setError('')
    setNotice('')
    try {
      const result = await testProviderConnection(provider, { apiUrl })
      setNotice(`${result.provider}: ${providerStatusLabel(result.status)}. ${result.detail}`)
      setProviders(await loadProviderStatuses({ apiUrl }))
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Application information</p><h1>Settings</h1><p>Provider credentials stay on the backend. A configured provider is not shown as connected until a real API check succeeds.</p></div><button className="saas-secondary-button" onClick={refresh} disabled={loading || Boolean(testing)}>Refresh status</button></div>
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Marketplace connections</h2><p>Connection checks use a fixed read-only product query. They do not send messages, place orders, or display credentials.</p></div></div>
      {error && <p className="saas-message is-error" role="alert">{error}</p>}
      {notice && <p className="saas-message" role="status">{notice}</p>}
      {loading ? <p className="saas-message" role="status">Loading provider status…</p> : providers.length === 0 ? <div className="saas-empty"><strong>No marketplace providers are available</strong><span>Check the backend connection and refresh.</span></div> : <div className="saas-provider-list">{providers.map((provider) => <article className="saas-provider-row" key={provider.provider}>
        <div className="saas-provider-copy"><div><h3>{provider.provider}</h3><span className={`saas-provider-status status-${provider.status}`}>{providerStatusLabel(provider.status)}</span></div><p>{provider.detail}</p></div>
        <button className="saas-secondary-button" onClick={() => test(provider.provider)} disabled={!provider.configured || Boolean(testing)}>{testing === provider.provider ? 'Checking…' : 'Test connection'}</button>
      </article>)}</div>}
      <p className="saas-provider-note">Shopify OAuth installations are scoped to a workspace shop and require its owner authorization. This public status panel never lists or changes private shop credentials.</p>
    </section>
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Data boundary</h2><p>Public local demo requests use isolated synthetic records. Private tenant APIs and credentials are not displayed in this interface.</p></div></div><div className="saas-metric-grid"><article className="saas-metric-card"><span>Customer records</span><strong className="saas-metric-label">Synthetic demo only</strong></article><article className="saas-metric-card"><span>External marketplace data</span><strong className="saas-metric-label">Provider status shown</strong></article><article className="saas-metric-card"><span>Email and SMS</span><strong className="saas-metric-label">Disabled</strong></article></div></section>
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Available tools</h2><p>Use these pages to explore the local application workflows.</p></div></div><div className="saas-settings-links"><a href="/shops">Shop demo records</a><a href="/api-integration">Integration API documentation</a><a href="/import">Import synthetic demo data</a></div></section>
  </>
}
