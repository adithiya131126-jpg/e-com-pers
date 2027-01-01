import { sessionFetch } from './api.js'
import { useEffect, useMemo, useState } from 'react'
import { fetchDiscovery } from './discoveryApi.js'
import { toggleComparedProduct } from './discoveryUtils.js'
import ProductImage from './ProductImage.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const money = (value, currency = 'INR') => value == null ? 'Price unavailable' : new Intl.NumberFormat(undefined, { style: 'currency', currency: /^[A-Z]{3}$/.test(currency || '') ? currency : 'INR', maximumFractionDigits: 2 }).format(Number(value))

function ProductCard({ product, compare, onCompare, isSaved, onSave, onView }) {
  const updated = product.source_fetched_at ? ` - fetched ${new Date(product.source_fetched_at).toLocaleString()}` : ''
  return <article className="discovery-product-card">
    <div className="discovery-product-art"><ProductImage product={product} /><span className="discovery-demo-label">{product.source_type === 'external_marketplace' ? product.marketplace : 'SYNTHETIC DEMO'}</span></div>
    <div className="discovery-product-copy"><div className="discovery-product-meta"><span>{product.category || 'Category unavailable'}</span><span>{product.rating == null ? 'Rating unavailable' : `Rating: ${product.rating} (${product.rating_count ?? 0})`}</span></div><h3>{product.name}</h3><p className="discovery-brand">{product.brand || 'Brand unavailable'} - {product.seller_name || product.marketplace || 'STREETLANE demo catalogue'}</p><div className="discovery-product-bottom"><strong>{money(product.price, product.currency)}</strong><button className={compare ? 'selected' : ''} onClick={() => onCompare(product)}>{compare ? 'Remove compare' : 'Compare'}</button>{onSave && <button className={isSaved ? 'selected' : ''} onClick={() => onSave(product)}>{isSaved ? 'Saved' : 'Save'}</button>}</div><small className="discovery-price-source">{product.source_type === 'external_marketplace' ? 'Provider price' : 'Synthetic demo price'}</small>{product.source_type === 'external_marketplace' ? <small className="discovery-ranking">Provider listing - {product.availability || 'availability not supplied'}{product.duplicate_count > 1 ? ` - ${product.duplicate_count} similar listings` : ''}{updated}</small> : <small className="discovery-ranking">{product.purchase_count} purchases - {product.view_count} views - synthetic activity</small>}<details className="discovery-product-details"><summary onClick={() => onView?.(product)}>Product details</summary><dl><div><dt>Description</dt><dd>{product.description || 'Description unavailable'}</dd></div><div><dt>Category</dt><dd>{product.category || 'Unavailable'}</dd></div><div><dt>Brand</dt><dd>{product.brand || 'Unavailable'}</dd></div><div><dt>Rating</dt><dd>{product.rating == null ? 'Unavailable' : `${product.rating} (${product.rating_count ?? 0} ratings)`}</dd></div><div><dt>Availability</dt><dd>{product.availability || 'Not supplied by source'}</dd></div><div><dt>Data source</dt><dd>{product.source_type === 'external_marketplace' ? `${product.marketplace} provider listing` : 'Synthetic demo catalogue and activity estimates'}</dd></div></dl></details>{product.seller_url && <a className="discovery-seller-link" href={product.seller_url} target="_blank" rel="noreferrer">View at seller</a>}</div>
  </article>
}

function ProductStrip({ title, rows, onCompare }) {
  if (!rows?.length) return null
  return <section className="discovery-strip"><div className="discovery-strip-heading"><h2>{title}</h2><span>Demo activity estimate</span></div><div className="discovery-strip-scroll">{rows.slice(0, 6).map((product) => <article className="discovery-mini-card" key={`${title}-${product.id}`}><ProductImage product={product} alt="" /><div><small>{product.brand}</small><strong>{product.name}</strong><b>{money(product.price)}</b><button onClick={() => onCompare(product)}>Compare</button></div></article>)}</div></section>
}

export default function ProductDiscoveryScreen() {
  const [catalog, setCatalog] = useState(null)
  const [recommendations, setRecommendations] = useState(null)
  const [userToken, setUserToken] = useState('')
  const [savedIds, setSavedIds] = useState(new Set())
  const [aiProducts, setAiProducts] = useState(null)
  const [query, setQuery] = useState('')
  const [submittedQuery, setSubmittedQuery] = useState('')
  const [category, setCategory] = useState('')
  const [brand, setBrand] = useState('')
  const [marketplace, setMarketplace] = useState('')
  const [minPrice, setMinPrice] = useState('')
  const [maxPrice, setMaxPrice] = useState('')
  const [minRating, setMinRating] = useState('')
  const [sort, setSort] = useState('relevance')
  const [compare, setCompare] = useState([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [aiStatus, setAiStatus] = useState(null)

  const params = useMemo(() => {
    const search = new URLSearchParams({ query: submittedQuery, sort, limit: '100' })
    if (category) search.set('category', category)
    if (brand) search.set('brand', brand)
    if (marketplace) search.set('marketplace', marketplace)
    if (minPrice) search.set('min_price', minPrice)
    if (maxPrice) search.set('max_price', maxPrice)
    if (minRating) search.set('min_rating', minRating)
    return search.toString()
  }, [submittedQuery, sort, category, brand, marketplace, minPrice, maxPrice, minRating])

  useEffect(() => {
    let active = true
    setBusy(true); setError('')
    fetchDiscovery(apiUrl, params).then((result) => { if (active) setCatalog(result) }).catch((failure) => { if (active) setError(failure.message) }).finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [params])

  useEffect(() => {
    const token = localStorage.getItem('streetlane-user-session') || ''
    setUserToken(token)
    if (!token) return
    sessionFetch(`${apiUrl}/api/account`, { headers: { Authorization: `Bearer ${token}` } }).then((response) => response.ok ? response.json() : null).then((result) => {
      if (result) setSavedIds(new Set((result.wishlist || []).map((row) => row.id)))
    }).catch(() => {})
    sessionFetch(`${apiUrl}/api/account/recommendations`, { headers: { Authorization: `Bearer ${token}` } }).then((response) => response.ok ? response.json() : null).then((result) => { if (result) setRecommendations(result) }).catch(() => {})
  }, [])

  useEffect(() => {
    let active = true
    sessionFetch(`${apiUrl}/api/public/ai/status`).then((response) => response.ok ? response.json() : null).then((result) => { if (active) setAiStatus(result) }).catch(() => { if (active) setAiStatus({ available: false, status: 'service_unavailable' }) })
    return () => { active = false }
  }, [])

  useEffect(() => { setAiProducts(null) }, [params])

  async function submitSearch(event) {
    event.preventDefault()
    const next = query.trim()
    setSubmittedQuery(next)
    if (!next) return
    if (userToken) {
      try {
        const response = await sessionFetch(`${apiUrl}/api/account/activity`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${userToken}` }, body: JSON.stringify({ event_type: 'search', query: next }) })
        const result = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(result.detail || 'Search activity could not be saved.')
        const recommendationsResponse = await sessionFetch(`${apiUrl}/api/account/recommendations`, { headers: { Authorization: `Bearer ${userToken}` } })
        if (!recommendationsResponse.ok) throw new Error('Search was saved, but recommendations could not be refreshed.')
        setRecommendations(await recommendationsResponse.json())
      } catch (failure) { setError(failure.message) }
    }
    if (aiStatus?.available) sessionFetch(`${apiUrl}/api/public/ai/discover`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: next }) }).then((response) => response.ok ? response.json() : null).then((result) => { if (result?.ai_available) setAiProducts(result.products) }).catch(() => {})
  }

  function toggleCompare(product) {
    setCompare((current) => toggleComparedProduct(current, product))
  }

  async function toggleSaved(product) {
    if (!userToken) { window.location.assign('/login'); return }
    const wasSaved = savedIds.has(product.id)
    try {
      const response = await sessionFetch(`${apiUrl}/api/account/activity`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${userToken}` }, body: JSON.stringify({ event_type: wasSaved ? 'wishlist_remove' : 'wishlist_add', product_id: product.id }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Could not update saved products.')
      setSavedIds((current) => { const next = new Set(current); if (wasSaved) next.delete(product.id); else next.add(product.id); return next })
      const recommendationsResponse = await sessionFetch(`${apiUrl}/api/account/recommendations`, { headers: { Authorization: `Bearer ${userToken}` } })
      if (recommendationsResponse.ok) setRecommendations(await recommendationsResponse.json())
    } catch (failure) { setError(failure.message) }
  }
  async function recordView(product) {
    if (!userToken) return
    try {
      const response = await sessionFetch(`${apiUrl}/api/account/activity`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${userToken}` }, body: JSON.stringify({ event_type: 'view', product_id: product.id }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Product view could not be saved.')
      const recommendationsResponse = await sessionFetch(`${apiUrl}/api/account/recommendations`, { headers: { Authorization: `Bearer ${userToken}` } })
      if (recommendationsResponse.ok) setRecommendations(await recommendationsResponse.json())
    } catch (failure) { setError(failure.message) }
  }

  return <main className="discovery-page">
    <header className="discovery-public-header"><a href="/" className="discovery-brand-lockup"><span className="discovery-mark">S</span><span>STREETLANE AI<small>PRODUCT DISCOVERY</small></span></a><nav><a href="#discover">Discover</a><a href="#recommendations">Recommendations</a>{userToken ? <a href="/account">My account</a> : <><a href="/login">Sign in</a><a href="/register">Create account</a></>}<a href="/overview">Admin</a></nav><span className="discovery-live-pill"><i /> Flipkart: {catalog?.provider_statuses?.find((row) => row.provider === 'Flipkart')?.status || 'checking'} · Local AI: {aiStatus?.available ? aiStatus.model : 'unavailable'}</span></header>
    <section className="discovery-hero"><div className="discovery-hero-copy"><span className="discovery-eyebrow">PERSONALIZED PRODUCT DISCOVERY</span><h1>Find your next<br /><em>favorite thing.</em></h1><p>Search authorized marketplace listings when configured, alongside clearly labeled STREETLANE demo products. Demo activity rankings are estimates.</p><form className="discovery-search" onSubmit={submitSearch}><span aria-hidden="true">⌕</span><input list="discovery-product-suggestions" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search products, categories, brands…" aria-label="Search products"/><datalist id="discovery-product-suggestions">{catalog?.products?.slice(0, 20).map((product) => <option key={product.id} value={product.name} />)}</datalist><button type="submit">Search</button></form><div className="discovery-hero-note">No account needed <span /> Private business data stays protected <span /> Marketplace status is shown per provider below</div></div><div className="discovery-hero-orbit" aria-hidden="true"><div className="orbit-ring orbit-ring-one" /><div className="orbit-ring orbit-ring-two" /><div className="orbit-core">S<span>AI</span></div><div className="orbit-chip orbit-chip-top">BEHAVIOR</div><div className="orbit-chip orbit-chip-side">SIGNALS</div><div className="orbit-chip orbit-chip-bottom">DISCOVERY</div></div></section>
    {error && <p className="discovery-error" role="alert">{error}</p>}
    <section className="discovery-section" id="discover"><div className="discovery-section-head"><div><span className="discovery-eyebrow">THE CATALOGUE</span><h2>Explore products</h2><p>{catalog?.data_label || 'Synthetic demo catalogue. External seller data is not connected.'}</p></div><span className="discovery-result-count">{catalog?.total ?? 0} results</span></div>
      <div className="discovery-filter-bar"><label>Marketplace<select value={marketplace} onChange={(event) => setMarketplace(event.target.value)}><option value="">All sources</option>{catalog?.provider_statuses?.map((row) => <option key={row.provider} value={row.provider}>{row.provider}{row.configured ? '' : ' ? setup needed'}</option>)}<option value="STREETLANE Synthetic Catalogue">STREETLANE demo catalogue</option></select></label><label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{catalog?.categories?.map((value) => <option key={value}>{value}</option>)}</select></label><label>Brand<select value={brand} onChange={(event) => setBrand(event.target.value)}><option value="">All brands</option>{catalog?.brands?.map((value) => <option key={value}>{value}</option>)}</select></label><label>Min price<input type="number" min="0" value={minPrice} onChange={(event) => setMinPrice(event.target.value)} placeholder="0" /></label><label>Max price<input type="number" min="0" value={maxPrice} onChange={(event) => setMaxPrice(event.target.value)} placeholder="Any" /></label><label>Rating<select value={minRating} onChange={(event) => setMinRating(event.target.value)}><option value="">Any rating</option><option value="4.5">4.5+</option><option value="4">4+</option><option value="3.5">3.5+</option></select></label><label>Sort<select value={sort} onChange={(event) => setSort(event.target.value)}><option value="relevance">Relevance</option><option value="price_asc">Price: low to high</option><option value="price_desc">Price: high to low</option><option value="popularity">Popularity</option><option value="rating">Rating</option></select></label></div>
      {busy && <p className="discovery-state">Loading product catalogue…</p>}{!busy && !catalog?.products?.length && <p className="discovery-state">No products match those filters. Try a broader search.</p>}
      <div className="discovery-product-grid">{(aiProducts || catalog?.products || []).map((product) => <ProductCard key={product.id} product={product} compare={compare.some((row) => row.id === product.id)} onCompare={toggleCompare} isSaved={savedIds.has(product.id)} onSave={toggleSaved} onView={recordView} />)}</div>
    </section>
    {catalog && !catalog.external_catalogues_available && <section className="discovery-section discovery-rankings"><div className="discovery-section-head"><div><span className="discovery-eyebrow">LABELED SYNTHETIC ACTIVITY</span><h2>Catalogue activity</h2><p>Views and purchases come from synthetic behavioral events, not marketplace rankings.</p></div></div><ProductStrip title="Most purchased" rows={catalog.best_selling} onCompare={toggleCompare} /><ProductStrip title="Most viewed" rows={catalog.most_viewed} onCompare={toggleCompare} /><ProductStrip title="Popular in the sample catalogue" rows={catalog.trending} onCompare={toggleCompare} /><div className="discovery-category-cards">{catalog.top_categories?.map((item) => <article key={item.name}><span>SAMPLE CATEGORY</span><strong>{item.name}</strong><small>{item.products} products · {item.purchases} synthetic purchases</small></article>)}</div></section>}
    {compare.length > 0 && <section className="discovery-compare"><div className="discovery-section-head"><div><span className="discovery-eyebrow">SIDE BY SIDE</span><h2>Product comparison</h2></div><button onClick={() => setCompare([])}>Clear comparison</button></div><div className="discovery-compare-grid">{compare.map((item) => <article key={item.id}><ProductImage product={item} alt=""/><h3>{item.name}</h3><p>{item.brand || 'Brand unavailable'} - {item.category || 'Category unavailable'}</p><dl><div><dt>Price</dt><dd>{money(item.price, item.currency)}</dd></div><div><dt>Rating</dt><dd>{item.rating == null ? 'Unavailable' : `Rating: ${item.rating} (${item.rating_count ?? 0})`}</dd></div><div><dt>Source</dt><dd>{item.marketplace || item.seller_name || 'Synthetic demo'}</dd></div><div><dt>Availability</dt><dd>{item.availability || 'Not supplied'}</dd></div></dl>{item.seller_url ? <a href={item.seller_url} target="_blank" rel="noreferrer">Open seller listing</a> : <span className="discovery-no-seller-link">Synthetic demo item - no seller link</span>}</article>)}</div></section>}
    <section className="discovery-section discovery-personal" id="recommendations"><div className="discovery-section-head"><div><span className="discovery-eyebrow">YOUR STREETLANE ACTIVITY</span><h2>Personalized recommendations</h2><p>Recommendations use this account’s saved interests and activity. STREETLANE does not receive private Flipkart customer histories.</p></div></div>
      {recommendations?.recommendations?.length ? <><p>{recommendations.ai_available ? 'Ranked with your local Ollama model.' : 'Ranked with the local recommendation engine.'}</p><div className="discovery-product-grid">{recommendations.recommendations.map((product) => <ProductCard key={product.id} product={product} compare={compare.some((row) => row.id === product.id)} onCompare={toggleCompare} isSaved={savedIds.has(product.id)} onSave={toggleSaved} onView={recordView} />)}</div></> : <div className="discovery-state"><p>Sign in to save products and get recommendations from your own activity.</p><a href={userToken ? '/account' : '/login'}>{userToken ? 'Open your account' : 'Sign in to personalize'}</a></div>}
    </section>
    <footer className="discovery-footer"><a href="/">STREETLANE AI</a><span>Provider listings are labeled separately from synthetic catalogue data. External provider access requires credentials and successful provider verification.</span><a href="/admin/login">Admin sign in →</a></footer>
  </main>
}
