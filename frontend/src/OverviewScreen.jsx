import { useCallback, useEffect, useState } from 'react'
import { discoverAdminAccess, LOCAL_ADMIN_ACCESS } from './adminApi.js'
import { fetchOverview } from './overviewApi.js'
import { fetchDemoOverview } from './demoDataApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const money = (value) => `₹${Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`

export default function OverviewScreen({ analytics = false }) {
  const [accessToken, setAccessToken] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [refreshCount, setRefreshCount] = useState(0)
  const [demoOverview, setDemoOverview] = useState(null)
  const [demoError, setDemoError] = useState('')

  useEffect(() => {
    let active = true
    discoverAdminAccess({ apiUrl })
      .then((access) => { if (active && access) setAccessToken(access) })
      .catch(() => { if (active) setError('Backend is not reachable. Start the backend and refresh this page.') })
    return () => { active = false }
  }, [])

  const refresh = useCallback(async () => {
    if (!accessToken) return
    setLoading(true)
    setError('')
    setDemoError('')
    try {
      setData(await fetchOverview({ apiUrl, accessToken }))
      try { setDemoOverview(await fetchDemoOverview(apiUrl)) } catch (demoRequestError) { setDemoOverview(null); setDemoError(demoRequestError.message || 'Synthetic demo metrics could not be loaded.') }
    } catch (requestError) {
      setError(typeof requestError.message === 'string' ? requestError.message : 'Overview data could not be loaded.')
    } finally {
      setLoading(false)
    }
  }, [accessToken])

  useEffect(() => { void refresh() }, [refresh, refreshCount])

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

  const sessionNav = <>
    <nav className="platform-nav" aria-label="Platform screens"><a className="is-current" href="/overview">Overview</a><a href="/segments">Segments</a><a href="/customers">Customers</a><a href="/campaigns">Campaigns</a><a href="/send-log">Send log</a><a href="/">Upload data</a></nav>
    <div className="admin-session"><span>{accessToken === LOCAL_ADMIN_ACCESS ? 'Local synthetic demo' : 'Demo data unavailable'}</span></div>
  </>

  if (!accessToken) return <DemoUnavailable title="Local demo overview unavailable" detail={error} />

  return <div className="admin-shell csv-shell">
    <header className="admin-header"><a className="admin-shop-name" href="/">PERSONALISE</a><div className="platform-header-actions">{sessionNav}</div></header>
    <main className="csv-content overview-content">
      <div className="csv-title overview-title"><div><p className="admin-eyebrow">Workspace</p><h1>{analytics ? 'Analytics & Reports' : 'Overview'}</h1><p>{analytics ? 'Customer behavior, recommendations, and campaign performance from this workspace.' : 'Connected shops, customer behavior, recommendations, and campaign performance.'}</p></div>
        <button className="overview-refresh" type="button" onClick={() => setRefreshCount((value) => value + 1)} disabled={loading}>{loading ? 'Refreshing…' : '↻ Refresh data'}</button>
      </div>

      {error && <div className="overview-error" role="alert"><span>{error}</span><button onClick={() => setRefreshCount((value) => value + 1)}>Try again</button></div>}
      {demoError && <div className="overview-error" role="alert"><span>{demoError}</span><button onClick={() => setRefreshCount((value) => value + 1)}>Try again</button></div>}
      {!data && loading && <div className="overview-loading" role="status">Loading workspace data…</div>}
      {data?.is_empty && <section className="overview-empty" aria-labelledby="overview-empty-title">
        <span className="overview-empty-mark" aria-hidden="true">↗</span><p className="admin-eyebrow">Your workspace is ready</p><h2 id="overview-empty-title">No data yet</h2>
        <p>Connect a shop and sync product, customer, and event data to begin analysis.</p><a className="overview-upload-link" href="/shops">Connect a shop</a>
      </section>}
      {data && !data.is_empty && <>
        <section className="saas-metric-grid" aria-label="Workspace overview">
          <article className="saas-metric-card"><span>Verified shop connections</span><strong>{data.connected_shops}</strong><small>Connections verified with an active shop API key</small></article>
          <article className="saas-metric-card"><span>Customers</span><strong>{data.customers.toLocaleString('en-IN')}</strong><small>Unified customer profiles</small></article>
          <article className="saas-metric-card"><span>Tracked events</span><strong>{data.tracked_events.toLocaleString('en-IN')}</strong><small>Behavior and purchase events</small></article>
          <article className="saas-metric-card"><span>Active segments</span><strong>{data.active_segments}</strong><small>Current RFM customer groups</small></article>
          <article className="saas-metric-card"><span>Recommendations generated</span><strong>{data.generated_recommendations.toLocaleString('en-IN')}</strong><small>Recorded recommendation requests</small></article>
          <article className="saas-metric-card"><span>Draft campaign journeys</span><strong>{data.active_campaigns}</strong><small>Simulation only; delivery is disabled</small></article>
          <article className="saas-metric-card"><span>Products</span><strong>{data.products}</strong><small>Current workspace catalogue</small></article>
          <article className="saas-metric-card"><span>Orders</span><strong>{data.orders}</strong><small>Recorded purchases</small></article>
          <article className="saas-metric-card"><span>Revenue</span><strong>{money(data.revenue)}</strong><small>Recorded order totals</small></article>
        </section>

        <section className="saas-card"><div className="saas-section-heading"><div><h2>Campaign performance</h2><p>Signed tracking requests are deduplicated. SMTP acceptance does not confirm inbox delivery.</p></div></div><div className="saas-metric-grid"><article className="saas-metric-card"><span>Tracked open request rate</span><strong>{data.campaign_open_rate == null ? '?' : `${(data.campaign_open_rate * 100).toFixed(1)}%`}</strong><small>Unique signed pixel requests; privacy proxies may inflate counts</small></article><article className="saas-metric-card"><span>Signed click rate</span><strong>{data.campaign_click_rate == null ? '?' : `${(data.campaign_click_rate * 100).toFixed(1)}%`}</strong><small>Unique valid signed redirects</small></article><article className="saas-metric-card"><span>Conversion rate</span><strong>{data.campaign_conversion_rate == null ? '?' : `${(data.campaign_conversion_rate * 100).toFixed(1)}%`}</strong><small>Explicitly linked purchases per SMTP accepted send</small></article><article className="saas-metric-card"><span>Attributed revenue</span><strong className="saas-metric-label">{data.campaign_attributed_revenue == null ? 'Unavailable' : money(data.campaign_attributed_revenue)}</strong><small>Explicitly linked purchase values; not an estimate</small></article></div></section>

        <section className="overview-segments-panel" aria-labelledby="overview-segments-title">
          <div className="overview-segments-heading"><div><p className="admin-eyebrow">Customer intelligence</p><h2 id="overview-segments-title">Customer segments</h2><p>Counts from current customer RFM data</p></div><span>{data.customers.toLocaleString('en-IN')} customers</span></div>
          {data.segments.length ? <div className="overview-segment-list">{data.segments.map((segment) => <div className="overview-segment-row" key={segment.name}>
            <div><span>{segment.name}</span><strong>{segment.customers.toLocaleString('en-IN')}</strong></div>
            <div className="overview-segment-track"><span style={{ width: `${data.customers ? (segment.customers / data.customers) * 100 : 0}%` }} /></div>
          </div>)}</div> : <p className="overview-no-segments">No customer segments yet. Upload customer and order data to calculate RFM groups.</p>}
        </section>
      </>}
      {demoOverview && <section className="demo-overview-card"><div className="demo-overview-heading"><div><span className="demo-kicker">SYNTHETIC SANDBOX · SEPARATE FROM WORKSPACE</span><h2>Demo data pulse</h2><p>Fictional customer and purchase activity for safely previewing the platform.</p></div><a href="/customers?demo=1">Explore demo customers ↗</a></div><div className="demo-overview-metrics"><article><span>Demo customers</span><strong>{demoOverview.customers}</strong></article><article><span>Products</span><strong>{demoOverview.products}</strong></article><article><span>Orders</span><strong>{demoOverview.orders}</strong></article><article><span>Demo revenue</span><strong>{money(demoOverview.revenue)}</strong></article><article><span>Behavior events</span><strong>{demoOverview.events}</strong></article><article><span>Recommendation requests recorded</span><strong>{demoOverview.recommendations}</strong></article><article><span>Saved demo drafts</span><strong>{demoOverview.campaign_drafts}</strong></article><article><span>Campaign simulations</span><strong>{demoOverview.campaign_simulations}</strong></article><article><span>Last-run audience matches</span><strong>{demoOverview.simulated_audience_matches}</strong></article><article><span>Repeat purchase rate</span><strong>{demoOverview.repeat_customer_rate == null ? 'Unavailable' : `${(demoOverview.repeat_customer_rate * 100).toFixed(1)}%`}</strong></article><article><span>At-risk customers</span><strong>{demoOverview.at_risk_customers ?? 0}</strong></article></div><div className="demo-chart-grid">{[['Customer additions','customers'],['Purchase trends','orders'],['Recorded revenue','revenue']].map(([label,key]) => <div className="demo-chart" key={key}><h3>{label}</h3><div className="demo-bars">{(demoOverview.monthly_trends || []).map((point) => { const max = Math.max(1, ...(demoOverview.monthly_trends || []).map((row) => row[key])); return <div key={`${key}-${point.month}`}><span style={{ height: `${Math.max(4, point[key] / max * 100)}%` }} title={`${point.month}: ${key === 'revenue' ? money(point[key]) : point[key]}`} /><small>{point.month}</small></div> })}</div></div>)}</div><div className="demo-segment-pills">{Object.entries(demoOverview.segments || {}).map(([name, count]) => <span key={name}><b>{count}</b> {name.replaceAll('_', ' ')}</span>)}</div><section className="demo-product-performance"><h3>Product performance from recorded demo activity</h3>{demoOverview.top_products?.length ? <div className="demo-product-performance-list">{demoOverview.top_products.map((product) => <article key={product.id}><strong>{product.name}</strong><span>{product.category || 'Category unavailable'}</span><span>{product.views} views</span><span>{product.units_sold} units purchased</span><b>{money(product.revenue)}</b></article>)}</div> : <p>No demo product views or purchases are recorded yet.</p>}</section><small className="demo-metric-note">Recommendation requests count only stored requests. Campaign results show saved audience simulations; no email or SMS is delivered.</small></section>}
      <footer className="csv-footer">Overview metrics recalculate from stored data when you open or refresh this screen.</footer>
    </main>
  </div>
}
