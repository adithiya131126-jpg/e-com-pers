import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const emptyForm = { name: '', platform: 'custom', base_url: '' }

async function request(path, options = {}) {
  let response
  try {
    response = await sessionFetch(`${apiUrl}/api/admin/demo/shops${path}`, {
      ...options,
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) },
    })
  } catch {
    throw new Error('The local demo API is not reachable. Start the backend and try again.')
  }
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || 'Demo shop request failed.')
  return result
}

export default function ShopConnectionsScreen() {
  const [shops, setShops] = useState([])
  const [form, setForm] = useState(emptyForm)
  const [editingId, setEditingId] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function load() {
    setLoading(true)
    setError('')
    try { setShops(await request('')) } catch (failure) { setError(failure.message) }
    finally { setLoading(false) }
  }

  useEffect(() => { void load() }, [])

  async function save(event) {
    event.preventDefault()
    setBusy(true); setError(''); setNotice('')
    try {
      const path = editingId ? `/${encodeURIComponent(editingId)}` : ''
      const result = await request(path, { method: editingId ? 'PATCH' : 'POST', body: JSON.stringify(form) })
      setShops((rows) => editingId ? rows.map((row) => row.id === result.id ? result : row) : [result, ...rows])
      setForm(emptyForm); setEditingId('')
      setNotice(editingId ? 'Demo shop details saved.' : 'Demo shop record added.')
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }

  function edit(shop) {
    setEditingId(shop.id)
    setForm({ name: shop.name, platform: shop.platform, base_url: shop.base_url || '' })
    setNotice('Editing demo shop record.')
  }

  async function remove(shop) {
    if (!window.confirm(`Remove demo shop “${shop.name}”?`)) return
    setBusy(true); setError(''); setNotice('')
    try {
      await request(`/${encodeURIComponent(shop.id)}`, { method: 'DELETE' })
      setShops((rows) => rows.filter((row) => row.id !== shop.id))
      if (editingId === shop.id) { setEditingId(''); setForm(emptyForm) }
      setNotice('Demo shop record removed.')
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }

  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Local synthetic workspace</p><h1>Shop Connections</h1><p>Manage example shop records used by this local demo. Adding a record does not connect to the platform or send data.</p></div><button className="saas-secondary-button" onClick={load} disabled={loading || busy}>Refresh</button></div>
    <section className="saas-notice-card"><strong>Integration status: not connected</strong><p>Shop platform selection is demo metadata. No OAuth connection, sync, customer data transfer, or API credential is created here.</p><a href="/api-integration">View the Integration API contract</a></section>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}{notice && <p className="saas-message" role="status">{notice}</p>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>{editingId ? 'Edit demo shop' : 'Add demo shop'}</h2><p>These records are stored separately from private tenant shops.</p></div></div>
      <form className="saas-shop-form" onSubmit={save}>
        <label>Shop name<input value={form.name} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} required maxLength="160" /></label>
        <label>Platform<select value={form.platform} onChange={(event) => setForm((current) => ({ ...current, platform: event.target.value }))}><option value="custom">Custom API</option><option value="shopify">Shopify</option><option value="woocommerce">WooCommerce</option><option value="magento">Magento</option><option value="other">Other</option></select></label>
        <label>Store URL<input type="url" value={form.base_url} onChange={(event) => setForm((current) => ({ ...current, base_url: event.target.value }))} placeholder="https://shop.example.test" /></label>
        <button className="saas-primary-button" disabled={busy || !form.name.trim()}>{busy ? 'Saving…' : editingId ? 'Save changes' : 'Add demo shop'}</button>
        {editingId && <button type="button" className="saas-secondary-button" onClick={() => { setEditingId(''); setForm(emptyForm) }}>Cancel edit</button>}
      </form>
    </section>
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Demo shop records</h2><p>{loading ? 'Loading…' : `${shops.length} record(s)`}</p></div></div>
      {!loading && !shops.length && <div className="saas-empty"><strong>No demo shops yet</strong><span>Add a record above to try the local management workflow.</span></div>}
      <div className="saas-shop-list">{shops.map((shop) => <article className="saas-shop-card" key={shop.id}><div className="saas-shop-heading"><span className="saas-shop-icon">{shop.name.slice(0, 1).toUpperCase()}</span><div><h3>{shop.name}</h3><p>{shop.platform}{shop.base_url ? ` · ${shop.base_url}` : ''}</p></div><span className="saas-pill">Demo record</span></div><p className="saas-message">Catalogue, order, and customer sync: unavailable; no provider connection was attempted.</p><div className="saas-shop-actions"><button className="saas-secondary-button" onClick={() => edit(shop)} disabled={busy}>Edit</button><button className="saas-link-button" onClick={() => remove(shop)} disabled={busy}>Remove</button></div></article>)}</div>
    </section>
  </>
}
