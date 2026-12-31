import { useEffect, useState } from 'react'
import { discoverAdminAccess, LOCAL_ADMIN_ACCESS } from './adminApi.js'
import { customerProfileHref, fetchSegments } from './segmentsApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const money = (value) => `₹${Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`

function rfmRecency(customer) {
  return customer.has_purchase ? `${customer.recency_days} days` : 'No purchase'
}

export default function SegmentsScreen() {
  const [accessToken, setAccessToken] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [refreshCount, setRefreshCount] = useState(0)

  useEffect(() => {
    let active = true
    discoverAdminAccess({ apiUrl })
      .then((access) => { if (active && access) setAccessToken(access) })
      .catch(() => { if (active) setError('Backend is not reachable. Start the backend and refresh this page.') })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!accessToken) return
    let active = true
    setLoading(true)
    setError('')
    fetchSegments({ apiUrl, accessToken })
      .then((result) => { if (active) setData(result) })
      .catch((requestError) => { if (active) setError(requestError.message || 'Segment data could not be loaded.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [accessToken, refreshCount])

  useEffect(() => {
    const onFocus = () => setRefreshCount((value) => value + 1)
    const onStorage = (event) => {
      if (event.key === 'personalise-data-updated-at') setRefreshCount((value) => value + 1)
    }
    window.addEventListener('focus', onFocus)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener('focus', onFocus)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const navigation = <>
    <nav className="platform-nav" aria-label="Platform screens"><a href="/overview">Overview</a><a className="is-current" href="/segments">Segments</a><a href="/customers">Customers</a><a href="/campaigns">Campaigns</a><a href="/send-log">Send log</a><a href="/">Upload data</a></nav>
    <div className="admin-session"><span>{accessToken === LOCAL_ADMIN_ACCESS ? 'Local synthetic demo' : 'Demo data unavailable'}</span></div>
  </>

  if (!accessToken) return <DemoUnavailable title="Local demo segments unavailable" detail={error} />

  return <div className="admin-shell csv-shell">
    <header className="admin-header"><a className="admin-shop-name" href="/">PERSONALISE</a><div className="platform-header-actions">{navigation}</div></header>
    <main className="csv-content segments-content">
      <div className="csv-title segments-page-title"><div><p className="admin-eyebrow">Customer intelligence</p><h1>RFM segments</h1><p>Customer groups built from recency, purchase frequency, and monetary value.</p></div>
        <button className="overview-refresh" onClick={() => setRefreshCount((value) => value + 1)} disabled={loading}>{loading ? 'Refreshing…' : '↻ Refresh segments'}</button>
      </div>

      <section className="rfm-explainer" aria-label="RFM definitions">
        <div><strong>R · Recency</strong><span>Days since the last purchase</span></div>
        <div><strong>F · Frequency</strong><span>Number of distinct orders</span></div>
        <div><strong>M · Monetary</strong><span>Total recorded purchase value</span></div>
        <span className="rfm-method-badge">{data ? (data.cluster_count ? `${data.cluster_count} K-Means group(s)` : 'K-Means pending') : 'K-Means grouping'}</span>
      </section>

      {error && <div className="overview-error" role="alert"><span>{error}</span><button onClick={() => setRefreshCount((value) => value + 1)}>Try again</button></div>}
      {!data && loading && <div className="overview-loading" role="status">Calculating RFM groups…</div>}
      {data?.data_status === 'empty' && <section className="overview-empty segments-empty">
        <span className="overview-empty-mark" aria-hidden="true">◎</span><p className="admin-eyebrow">Customer intelligence</p><h2>No customer data yet</h2>
        <p>Sync customer and purchase history from a connected shop to calculate RFM values and build customer groups.</p><a className="overview-upload-link" href="/shops">Connect a shop</a>
      </section>}
      {data && data.data_status !== 'empty' && <>
        <section className={`segments-status-note status-${data.data_status}`} role="status"><strong>{data.data_status === 'ready' ? 'Segment data ready' : data.data_status === 'no_purchase_history' ? 'Purchase history needed' : 'Limited data'}</strong><span>{data.status_message}</span></section>
        <div className="segments-summary-line"><span>{data.customer_count.toLocaleString('en-IN')} customer(s)</span><span>{data.customers_with_purchase_history.toLocaleString('en-IN')} with purchase history</span><span>{data.cluster_count} K-Means group(s)</span></div>
        {data.lifecycle_segments?.length > 0 && <section className="lifecycle-panel"><div className="saas-section-heading"><div><h2>Lifecycle cohorts</h2><p>New, returning, loyal, VIP, at-risk, and inactive labels derived from purchase history.</p></div></div><div className="lifecycle-grid">{data.lifecycle_segments.map((segment) => <article key={segment.name}><strong>{segment.customer_count}</strong><span>{segment.name}</span></article>)}</div></section>}
        {data.segments.map((segment) => <section className="segment-detail-card" key={segment.name} aria-labelledby={`segment-${segment.name.replaceAll(' ', '-')}`}>
          <div className="segment-detail-heading"><div><span className="segment-kicker">Segment</span><h2 id={`segment-${segment.name.replaceAll(' ', '-')}`}>{segment.name}</h2><p>{segment.description}</p></div><span className="segment-customer-count">{segment.customer_count} customer{segment.customer_count === 1 ? '' : 's'}</span></div>
          <div className="segment-action"><strong>Suggested action</strong><span>{segment.suggested_action}</span></div>
          <div className="segment-customer-table-wrap"><table className="segment-customer-table">
            <thead><tr><th>Customer</th><th>Lifecycle</th><th>Recency</th><th>Frequency</th><th>Monetary</th><th>12-month value estimate</th><th>Profile</th></tr></thead>
            <tbody>{segment.customers.map((customer) => <tr key={customer.customer_id}>
              <td><strong>{customer.name || 'Unnamed customer'}</strong><small>{customer.email || customer.customer_id}</small></td>
              <td>{customer.lifecycle_segment}</td><td>{rfmRecency(customer)}</td><td>{customer.frequency}</td><td>{money(customer.monetary)}</td><td>{customer.estimated_clv_12m == null ? 'Not enough history' : money(customer.estimated_clv_12m)}</td>
              <td><a href={customerProfileHref(customer.customer_id)}>View profile <span aria-hidden="true">↗</span></a></td>
            </tr>)}</tbody>
          </table></div>
        </section>)}
      </>}
      <footer className="csv-footer">RFM values and K-Means groups are recalculated from current order and customer data.</footer>
    </main>
  </div>
}
