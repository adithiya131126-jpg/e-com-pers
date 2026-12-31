import { useEffect, useState } from 'react'
import { fetchDemoCustomers, fetchDemoProfile, fetchDemoStatus, loadDemoData, resetDemoData } from './demoDataApi.js'
import ProductImage from './ProductImage.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const money = (value) => `₹${Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
const dateLabel = (value) => {
  if (!value) return 'Date not recorded'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Date not recorded' : date.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}
const titleCase = (value) => String(value || 'Activity').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())

function ProfileMetric({ label, value }) {
  return <div className="customer-rfm-metric"><span>{label}</span><strong>{value}</strong></div>
}

export default function CustomerProfileScreen() {
  const [customers, setCustomers] = useState(null)
  const [customerLoading, setCustomerLoading] = useState(true)
  const [customerError, setCustomerError] = useState('')
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState(() => new URLSearchParams(window.location.search).get('customer') || '')
  const [profile, setProfile] = useState(null)
  const [profileLoading, setProfileLoading] = useState(false)
  const [profileError, setProfileError] = useState('')
  const [demoStatus, setDemoStatus] = useState(null)
  const [demoBusy, setDemoBusy] = useState(false)

  useEffect(() => {
    let active = true
    setCustomerError('')
    setCustomerLoading(true)
    fetchDemoCustomers(apiUrl, search)
      .then((rows) => { if (active) setCustomers(rows) })
      .catch((error) => { if (active) { setCustomers([]); setCustomerError(error.message || 'Customer directory could not be loaded.') } })
      .finally(() => { if (active) setCustomerLoading(false) })
    return () => { active = false }
  }, [search])

  useEffect(() => {
    let active = true
    fetchDemoStatus(apiUrl).then((status) => { if (active) setDemoStatus(status) }).catch((error) => { if (active) setCustomerError(error.message || 'Demo data status could not be loaded.') })
    return () => { active = false }
  }, [customers?.length])

  useEffect(() => {
    if (!selectedId) {
      setProfile(null)
      setProfileError('')
      return
    }
    let active = true
    setProfileLoading(true)
    setProfileError('')
    fetchDemoProfile(apiUrl, selectedId)
      .then((result) => { if (active) setProfile(result) })
      .catch((error) => { if (active) { setProfile(null); setProfileError(error.message || 'Customer profile could not be loaded.') } })
      .finally(() => { if (active) setProfileLoading(false) })
    return () => { active = false }
  }, [selectedId])

  async function manageDemo(action) {
    setDemoBusy(true); setCustomerError('')
    try {
      const result = action === 'load' ? await loadDemoData(apiUrl) : await resetDemoData(apiUrl)
      setDemoStatus({ loaded: result.loaded, customers: result.customers || 0 })
      setSearch(''); setCustomers(await fetchDemoCustomers(apiUrl)); setSelectedId(''); setProfile(null)
    } catch (error) { setCustomerError(error.message || 'Demo data action failed.') }
    finally { setDemoBusy(false) }
  }

  

  const navigation = <>
    <nav className="platform-nav" aria-label="Platform screens"><a href="/overview">Overview</a><a href="/segments">Segments</a><a className="is-current" href="/customers">Customers</a><a href="/campaigns">Campaigns</a><a href="/send-log">Send log</a><a href="/">Upload data</a></nav>
    <div className="admin-session"><span>Local synthetic demo</span></div>
  </>

  return <div className="admin-shell csv-shell">
    <header className="admin-header"><a className="admin-shop-name" href="/">PERSONALISE</a><div className="platform-header-actions">{navigation}</div></header>
    <main className="csv-content customer-content">
      <div className="csv-title customer-page-title"><div><p className="admin-eyebrow">Synthetic customer intelligence</p><h1>Customer profiles</h1><p>Explore fictional customer history and individual recommendations. No tenant customer records are shown.</p></div></div>

      <section className="demo-control-card"><div><span className="demo-kicker">ISOLATED SYNTHETIC DATA</span><h2>Demo customer lab</h2><p>120 fictional profiles with example.com emails. Load and reset only affects the separate demo workspace.</p></div><div><span className="demo-count">{demoStatus?.customers ?? 0} customers</span><button className="campaign-run-button" disabled={demoBusy} onClick={() => manageDemo('load')}>{demoBusy ? 'Working…' : 'Load demo data'}</button><button className="saas-secondary-button" disabled={demoBusy} onClick={() => manageDemo('reset')}>Reset demo data</button></div></section>

      <section className="customer-selector-panel" aria-labelledby="customer-select-heading">
        <div><p className="admin-eyebrow">Find a customer</p><h2 id="customer-select-heading">Search and select</h2></div>
        {customerError && <p className="customer-inline-error" role="alert">{customerError}</p>}
        <div className="customer-select-controls">
          <label>Search by name, email, city, or ID<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search customers" /></label>
          {customers?.length > 0 && <label>Select customer<select value={customers.some((row) => row.id === selectedId) ? selectedId : ''} onChange={(event) => setSelectedId(event.target.value)}>
            <option value="">Choose a customer…</option>
            {customers.map((customer) => <option value={customer.id} key={customer.id}>{customer.name || customer.id}{customer.email ? ` · ${customer.email}` : ''}{customer.demo_segment ? ` · ${customer.demo_segment}` : ''}</option>)}
          </select></label>}
        </div>
        {customers?.length === 0 && <div className="customer-empty-directory"><strong>{search ? 'No demo customers match this search' : 'No demo customers loaded'}</strong><span>{search ? 'Try a different name, email, city, or customer ID.' : 'Load synthetic demo data to explore individual profiles and recommendations.'}</span></div>}
        {customerLoading && <p className="customer-loading" role="status">Loading customer directory…</p>}
      </section>

      {profileLoading && <div className="customer-loading customer-profile-loading" role="status">Loading customer profile…</div>}
      {profileError && <p className="customer-inline-error" role="alert">{profileError}</p>}
      {!selectedId && customers?.length > 0 && <div className="customer-select-prompt">Select a customer to view their profile and recommendations.</div>}

      {profile && <>
        <section className="customer-profile-card" aria-labelledby="customer-name-heading">
          <div className="customer-avatar" aria-hidden="true">{(profile.customer.name || '?').trim().charAt(0).toUpperCase()}</div>
          <div className="customer-profile-main"><p className="admin-eyebrow">Customer profile</p><h2 id="customer-name-heading">{profile.customer.name || 'Unnamed customer'}</h2>
            <div className="customer-details"><span>{profile.customer.email || 'Email not provided'}</span><span>{profile.customer.city || 'City not provided'}</span><span>ID: {profile.customer.id}</span></div>
            {profile.customer.interests?.length > 0 && <div className="customer-interest-list">{profile.customer.interests.map((interest) => <span key={interest}>{interest}</span>)}</div>}
          </div>
          <div className="customer-rfm-badge"><span>RFM segment</span><strong>{profile.rfm?.segment || 'Not available'}</strong></div>
        </section>

        <section className="customer-rfm-panel" aria-label="Customer RFM values">
          <ProfileMetric label="Recency" value={profile.rfm?.has_purchase ? `${profile.rfm.recency_days} days` : 'No purchase'} />
          <ProfileMetric label="Order frequency" value={profile.rfm?.frequency ?? '—'} />
          <ProfileMetric label="Monetary value" value={money(profile.rfm?.monetary)} />
          <ProfileMetric label="Last activity" value={profile.customer.last_active_at ? dateLabel(profile.customer.last_active_at) : 'Not recorded'} />
          <ProfileMetric label="Average order value" value={profile.value_analytics?.average_order_value == null ? 'No orders' : money(profile.value_analytics.average_order_value)} />
          <ProfileMetric label="Estimated 12-month CLV" value={profile.value_analytics?.estimated_customer_lifetime_value == null ? 'Insufficient history' : money(profile.value_analytics.estimated_customer_lifetime_value)} />
        </section>
        {profile.value_analytics?.clv_basis && <p className="customer-shortfall">{profile.value_analytics.clv_basis} · Synthetic demo estimate.</p>}

        <section className="customer-recommendation-panel" aria-labelledby="customer-recommendations-heading">
          <div className="customer-section-heading"><div><p className="admin-eyebrow">Personalized for this customer</p><h2 id="customer-recommendations-heading">Recommendations</h2></div><span>{profile.recommendations_available} of 5 available</span></div>
          {profile.recommendations.length ? <div className="customer-recommendation-grid">{profile.recommendations.map((product) => <article className="customer-recommendation-card" key={product.id}>
            <ProductImage product={product} alt="" /><span className="customer-product-category">{product.category || 'Product'}</span><h3>{product.name || 'Unnamed product'}</h3><strong className="customer-product-price">{money(product.price)}</strong><small className="discovery-price-source">Synthetic demo price</small><p>{product.reason || 'Popular with shoppers'}</p>
          </article>)}</div> : <div className="customer-missing-state">No recommendations are available because there are no products in the current catalog. Upload a product CSV to add recommendations.</div>}
          {profile.personalized_offer && <aside className="demo-personal-offer"><span>{profile.personalized_offer.label}</span><strong>{profile.personalized_offer.discount_percent}% tailored demo offer</strong><p>{profile.personalized_offer.description}</p></aside>}
          {profile.purchased_products?.length > 0 && <p className="demo-purchased">Previously purchased: {profile.purchased_products.map((product) => product.name).join(', ')}</p>}
          {profile.recommendations.length > 0 && profile.recommendations.length < 5 && <p className="customer-shortfall">Only {profile.recommendations.length} recommendations are available because the catalog has fewer eligible products.</p>}
        </section>

        <section className="customer-history-grid">
          <article className="customer-history-panel" aria-labelledby="customer-orders-heading"><div className="customer-section-heading"><div><p className="admin-eyebrow">Purchase history</p><h2 id="customer-orders-heading">Orders</h2></div><span>{profile.orders.length}</span></div>
            {profile.orders.length ? <div className="customer-history-list">{profile.orders.map((order) => <article className="customer-order-card" key={order.id}>
              <div className="customer-history-top"><strong>{order.id || 'Order'}</strong><span>{dateLabel(order.created_at)}</span></div><div className="customer-order-lines">
                {(order.items || []).map((item, index) => <span key={`${item.product_id || 'item'}-${index}`}>{item.quantity || 1} × {item.product_name || item.product_id || 'Product'}</span>)}
                {!order.items?.length && <span>Order items not recorded</span>}
              </div><div className="customer-history-bottom"><span>{titleCase(order.status || 'Order')}</span><strong>{money(order.total)}</strong></div>
            </article>)}</div> : <div className="customer-missing-state">No orders recorded for this customer yet.</div>}
          </article>

          <article className="customer-history-panel" aria-labelledby="customer-activity-heading"><div className="customer-section-heading"><div><p className="admin-eyebrow">Engagement history</p><h2 id="customer-activity-heading">Recent activity</h2></div><span>{profile.activity_total}</span></div>
            {profile.activity.length ? <div className="customer-activity-list">{profile.activity.map((event, index) => <article className="customer-activity-row" key={event.id || `${event.timestamp}-${index}`}>
              <span className="customer-activity-dot" aria-hidden="true" /><div><strong>{titleCase(event.event_type)}</strong><span>{event.product_name || 'Product not recorded'}{event.quantity ? ` · quantity ${event.quantity}` : ''}</span><small>{dateLabel(event.timestamp)}</small></div>
              {event.amount !== undefined && event.amount !== null && <b>{money(event.amount)}</b>}
            </article>)}</div> : <div className="customer-missing-state">No activity history recorded for this customer yet.</div>}
            {profile.activity_total > profile.activity.length && <p className="customer-shortfall">Showing the latest {profile.activity.length} of {profile.activity_total} activity records.</p>}
          </article>
        </section>
      </>}
      <footer className="csv-footer">Synthetic customer data is isolated from workspace records. Recommendations are computed individually from each demo profile’s activity.</footer>
    </main>
  </div>
}
