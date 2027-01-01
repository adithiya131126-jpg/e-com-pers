import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { adminHeaders, discoverAdminAccess } from './adminApi.js'
import { fetchDemoRecommendations } from './discoveryApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'
import ProductImage from './ProductImage.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const scoreKeys = ['precision', 'recall', 'ndcg']

export default function RecommendationsScreen() {
  const [token, setToken] = useState('')
  const [data, setData] = useState(null)
  const [customerId, setCustomerId] = useState('')
  const [customerResult, setCustomerResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => { discoverAdminAccess({ apiUrl }).then((access) => access && setToken(access)).catch(() => setError('Backend is not reachable.')) }, [])
  useEffect(() => {
    if (!token) return
    setLoading(true)
    sessionFetch(`${apiUrl}/api/admin/recommendations/evaluation`, { headers: adminHeaders(token) })
      .then(async (response) => { const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Recommendation metrics could not be loaded.'); return result })
      .then(setData).catch((requestError) => setError(requestError.message)).finally(() => setLoading(false))
  }, [token])

  async function getCustomerRecommendations(event) {
    event.preventDefault(); setLoading(true); setError(''); setCustomerResult(null)
    try {
      const result = await fetchDemoRecommendations(apiUrl, customerId.trim())
      setCustomerResult({ ...result, recommendations: result.recommended_for_you || [] })
    } catch (requestError) { setError(requestError.message) } finally { setLoading(false) }
  }

  if (!token) return <DemoUnavailable title="Local demo recommendations unavailable" detail={error} />

  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Product intelligence</p><h1>AI Recommendations</h1><p>Recommendation quality and customer-specific product suggestions from isolated synthetic behavior.</p></div></div>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}
    {loading && !data && <div className="saas-card saas-loading" role="status">Loading recommendation metrics…</div>}
    {data && <section className="saas-metric-grid"><article className="saas-metric-card"><span>Customers evaluated</span><strong>{data.customers_evaluated}</strong><small>{data.method}</small></article><article className="saas-metric-card"><span>Evaluation cutoff</span><strong>Top {data.cutoff}</strong><small>Temporal last-purchase holdout</small></article><article className="saas-metric-card"><span>Data source</span><strong className="saas-metric-label">{data.data_label}</strong><small>Current workspace events and catalogue</small></article></section>}
    {data?.customers_evaluated === 0 && <section className="saas-card saas-empty"><strong>Not enough purchase history yet</strong><span>Sync customer purchases from a connected shop to calculate recommendation quality.</span></section>}
    {data?.customers_evaluated > 0 && <section className="saas-card"><div className="saas-section-heading"><div><h2>Ranking performance</h2><p>Measured against held-out purchases</p></div></div><div className="saas-score-grid">{['hybrid', 'popularity'].map((method) => <article key={method} className="saas-score-card"><h3>{method === 'hybrid' ? 'Personalised ranking' : 'Popularity baseline'}</h3>{scoreKeys.map((key) => <p key={key}><span>{key.toUpperCase()}@{data.cutoff}</span><strong>{data[method]?.[`${key}@${data.cutoff}`] ?? '—'}</strong></p>)}</article>)}</div></section>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Preview for a demo customer</h2><p>Enter a synthetic demo customer ID, such as demo-customer-005.</p></div></div><form className="saas-inline-form" onSubmit={getCustomerRecommendations}><label className="sr-only" htmlFor="recommendation-customer-id">Demo customer ID</label><input id="recommendation-customer-id" value={customerId} onChange={(event) => setCustomerId(event.target.value)} placeholder="Demo customer ID" required /><button className="saas-primary-button" disabled={loading}>Get recommendations</button></form>{customerResult && <div className="saas-recommendation-list">{customerResult.recommendations.length ? customerResult.recommendations.map((item) => <article key={item.id}><ProductImage product={item} alt="" /><div><strong>{item.name}</strong><span>{item.category} · {item.reason}</span></div></article>) : <p className="saas-empty">No recommendations are available for this demo customer yet.</p>}</div>}</section>
  </>
}
