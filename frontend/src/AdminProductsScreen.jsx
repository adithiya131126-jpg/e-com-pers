import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { adminHeaders } from './adminApi.js'
import { ADMIN_SESSION_KEY } from './adminAuth.js'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export default function AdminProductsScreen() {
  const [products, setProducts] = useState([])
  const [drafts, setDrafts] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function load() {
    setLoading(true); setError('')
    try {
      const token = localStorage.getItem(ADMIN_SESSION_KEY) || ''
      const response = await sessionFetch(`${apiUrl}/api/admin/products`, { headers: adminHeaders(token) })
      const result = await response.json().catch(() => [])
      if (!response.ok) throw new Error(result.detail || 'Product inventory could not be loaded.')
      setProducts(Array.isArray(result) ? result : [])
      setDrafts(Object.fromEntries((Array.isArray(result) ? result : []).map((row) => [row.id, String(row.stock ?? 0)])))
    } catch (failure) { setError(failure.message) }
    finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [])
  async function saveStock(product) {
    setError(''); setNotice('')
    const stock = Number(drafts[product.id])
    if (!Number.isInteger(stock) || stock < 0) { setError('Stock must be a whole number at least zero.'); return }
    try {
      const token = localStorage.getItem(ADMIN_SESSION_KEY) || ''
      const response = await sessionFetch(`${apiUrl}/api/admin/products/${encodeURIComponent(product.id)}/stock`, { method: 'PATCH', headers: adminHeaders(token, { 'Content-Type': 'application/json' }), body: JSON.stringify({ stock }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Stock update failed.')
      setProducts((current) => current.map((row) => row.id === product.id ? { ...row, stock: result.stock } : row))
      setNotice(`Inventory updated for ${product.name}.`)
    } catch (failure) { setError(failure.message) }
  }
  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Catalogue administration</p><h1>Products</h1><p>Review product records and update inventory values.</p></div><button className="saas-secondary-button" onClick={load} disabled={loading}>Refresh products</button></div>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}{notice && <p className="saas-message" role="status">{notice}</p>}
    <section className="saas-card">{loading ? <p role="status">Loading products…</p> : products.length ? <div className="admin-user-table-wrap"><table className="admin-user-table"><thead><tr><th>Product</th><th>Category</th><th>Price</th><th>Marketplace</th><th>Stock</th><th>Action</th></tr></thead><tbody>{products.map((product) => <tr key={product.id}><td>{product.name}</td><td>{product.category || 'Not supplied'}</td><td>{product.price == null ? 'Not supplied' : `${product.currency || 'INR'} ${product.price}`}</td><td>{product.marketplace || product.seller_name || 'Workspace'}</td><td><input aria-label={`Stock for ${product.name}`} type="number" min="0" step="1" value={drafts[product.id] ?? ''} onChange={(event) => setDrafts((current) => ({ ...current, [product.id]: event.target.value }))} /></td><td><button className="saas-secondary-button" onClick={() => saveStock(product)}>Save stock</button></td></tr>)}</tbody></table></div> : <div className="saas-empty"><strong>No product records</strong><span>Import or connect a catalogue to manage products.</span></div>}</section>
  </>
}
