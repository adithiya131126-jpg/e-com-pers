import { useCallback, useEffect, useState } from 'react'
import { apiFetch } from './api.js'
import { clearCustomerSessionOnUnauthorized, CUSTOMER_SESSION_KEY, loadCustomerAccount } from './customerSession.js'
const links = [
  ['/user/dashboard', 'Dashboard'], ['/user/profile', 'Profile'],
  ['/user/recommendations', 'Recommendations'], ['/user/wishlist', 'Wishlist'],
  ['/user/activity', 'Activity'], ['/user/settings', 'Settings'],
]

export default function UserAccountScreen({ route = '/user/dashboard' }) {
  const token = localStorage.getItem(CUSTOMER_SESSION_KEY) || ''
  const [account, setAccount] = useState(null)
  const [recommendationData, setRecommendationData] = useState(null)
  const [name, setName] = useState('')
  const [interests, setInterests] = useState('')
  const [consent, setConsent] = useState(false)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const current = links.some(([href]) => href === route) ? route : '/user/dashboard'

  const refresh = useCallback(async () => {
    if (!token) { window.location.replace('/login'); return }
    setBusy(true)
    setError('')
    try {
      await loadCustomerAccount({
        apiFetch,
        token,
        includeRecommendations: ['/user/dashboard', '/user/recommendations'].includes(current),
        onAccount: (overview) => {
          setAccount(overview)
          setName(overview.user.name || '')
          setInterests((overview.user.interests || []).join(', '))
          setConsent(Boolean(overview.user.marketing_consent))
        },
        onRecommendations: setRecommendationData,
        onAccountReady: () => setBusy(false),
      })
    } catch (failure) {
      if (clearCustomerSessionOnUnauthorized(failure)) {
        window.location.replace('/login')
        return
      }
      setError(failure.message)
    } finally { setBusy(false) }
  }, [token, current])

  useEffect(() => { refresh() }, [refresh])

  async function logout() {
    try { await apiFetch('/api/auth/logout', { method: 'POST', sessionRole: 'customer', headers: { Authorization: `Bearer ${token}` } }) }
    catch (failure) { setNotice(`Signed out locally. ${failure.message}`) }
    finally { localStorage.removeItem(CUSTOMER_SESSION_KEY); window.location.assign('/') }
  }

  async function saveSettings(event) {
    event.preventDefault()
    setSaving(true); setNotice(''); setError('')
    try {
      const user = await apiFetch('/api/account', { method: 'PATCH', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: JSON.stringify({ name, interests: interests.split(',').map((value) => value.trim()).filter(Boolean), marketing_consent: consent }) })
      setAccount((currentAccount) => ({ ...currentAccount, user }))
      setNotice('Account settings saved. Recommendations refreshed from your profile.')
      const recs = await apiFetch('/api/account/recommendations', { headers: { Authorization: `Bearer ${token}` } })
      setRecommendationData(recs)
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }

  async function removeSaved(product) {
    setNotice(''); setError('')
    try {
      await apiFetch('/api/account/activity', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: JSON.stringify({ event_type: 'wishlist_remove', product_id: product.id }) })
      await refresh()
      setNotice('Product removed from your wishlist.')
    } catch (failure) { setError(failure.message) }
  }

  const recommendations = recommendationData?.recommendations || []
  const heading = links.find(([href]) => href === current)?.[1] || 'Dashboard'
  const profile = recommendationData?.profile
  const productCard = (item, action = null) => <article className="discovery-product-card" key={item.id}>
    {item.image_url ? <img src={item.image_url} alt="" loading="lazy" /> : <div className="discovery-product-placeholder">{item.category || 'STREETLANE'}</div>}
    <h3>{item.name}</h3><p>{item.category || 'Category unavailable'}{item.brand ? ` · ${item.brand}` : ''}</p>
    {item.price != null && <p>{item.currency || 'INR'} {Number(item.price).toLocaleString()}</p>}
    {item.reason && <p>{item.reason}</p>}
    {item.seller_url && <a href={item.seller_url} target="_blank" rel="noreferrer">View seller listing</a>}
    {action}
  </article>

  if (busy && !account) return <main className="user-shell"><p className="discovery-state" role="status">Loading your account…</p></main>
  if (error && !account) return <main className="user-shell"><a href="/">STREETLANE AI</a><section className="discovery-section"><h1>Account unavailable</h1><p className="discovery-error" role="alert">{error}</p><button onClick={refresh}>Retry</button><a href="/login">Sign in again</a></section></main>
  if (!account) return null

  return <main className="user-shell">
    <header className="user-topbar"><a className="user-brand" href="/">STREETLANE <span>AI</span></a><nav><a href="/">Shop</a><a href="/admin/login">Admin sign in</a><button onClick={logout}>Log out</button></nav></header>
    <div className="user-layout"><aside className="user-sidebar"><p>YOUR ACCOUNT</p><nav aria-label="Account navigation">{links.map(([href, label]) => <a key={href} href={href} aria-current={current === href ? 'page' : undefined} className={current === href ? 'is-active' : ''}>{label}</a>)}</nav></aside>
      <section className="user-content"><span className="discovery-eyebrow">STREETLANE / MY ACCOUNT</span><h1>{current === '/user/dashboard' ? `Welcome back, ${account.user.name}` : heading}</h1><p className="user-account-email">{account.user.email}</p>
        {(notice || error) && <p className={error ? 'discovery-error' : 'user-notice'} role={error ? 'alert' : 'status'}>{error || notice}</p>}
        {current === '/user/dashboard' && <>
          <div className="user-summary-grid"><article><span>Saved products</span><strong>{account.wishlist.length}</strong></article><article><span>Recent product views</span><strong>{account.recently_viewed.length}</strong></article><article><span>Recorded actions</span><strong>{account.activity.length}</strong></article></div>
          <section><h2>Recommended for you</h2><p>{profile?.learning ? 'Your profile is still learning. These are useful category and popular picks while activity builds.' : `Based on ${profile?.activity_count || 0} of your recorded actions, saved interests, and searches.`}</p>{recommendations.length ? <div className="discovery-product-grid">{recommendations.slice(0, 4).map((item) => productCard(item))}</div> : <p>No recommendations are available yet. Browse the catalogue and save products to build your profile.</p>}<a href="/user/recommendations">See all recommendations</a></section>
          <section><h2>Recently viewed</h2>{account.recently_viewed.length ? <div className="discovery-product-grid">{account.recently_viewed.slice(0, 4).map((item) => productCard(item))}</div> : <p>Your product views will appear here.</p>}</section>
          <section><h2>Wishlist</h2>{account.wishlist.length ? <div className="discovery-product-grid">{account.wishlist.slice(0, 4).map((item) => productCard(item))}</div> : <p>No saved products yet.</p>}<a href="/user/wishlist">Open wishlist</a></section>
          <section><h2>Your interests</h2>{account.user.interests?.length ? <div className="user-interest-list">{account.user.interests.map((interest) => <span key={interest}>{interest}</span>)}</div> : <p>Add interests in your profile to guide recommendations.</p>}</section>
        </>}
        {current === '/user/profile' && <section><h2>Profile details</h2><form className="user-profile-form" onSubmit={saveSettings}><label>Name<input value={name} onChange={(event) => setName(event.target.value)} required maxLength={160} /></label><label>Interests, separated by commas<input value={interests} onChange={(event) => setInterests(event.target.value)} maxLength={1200} placeholder="Sneakers, jackets" /></label><button disabled={saving}>{saving ? 'Saving…' : 'Save profile'}</button></form></section>}
        {current === '/user/settings' && <section><h2>Account and email preferences</h2><form className="user-profile-form" onSubmit={saveSettings}><label>Name<input value={name} onChange={(event) => setName(event.target.value)} required maxLength={160} /></label><label>Interests<input value={interests} onChange={(event) => setInterests(event.target.value)} maxLength={1200} /></label><label className="account-consent"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I consent to receive marketing email. You can change this at any time.</label><button disabled={saving}>{saving ? 'Saving…' : 'Save settings'}</button></form></section>}
        {current === '/user/recommendations' && <section><h2>Personalised product picks</h2><p>{profile?.learning ? 'Your profile is still learning. These fallback recommendations use available catalogue data.' : `Profile uses ${profile?.activity_count || 0} recorded actions and ${profile?.search_count || 0} searches.`}</p>{profile?.preferred_categories?.length > 0 && <p>Categories: {profile.preferred_categories.join(', ')}</p>}{recommendations.length ? <div className="discovery-product-grid">{recommendations.map((item) => productCard(item))}</div> : <p>No matching catalogue products. Try saving interests or searching products.</p>}</section>}
        {current === '/user/wishlist' && <section><h2>Saved products</h2>{account.wishlist.length ? <div className="discovery-product-grid">{account.wishlist.map((item) => productCard(item, <button onClick={() => removeSaved(item)}>Remove from wishlist</button>))}</div> : <p>Your wishlist is empty. Browse products and use Save to add items.</p>}</section>}
        {current === '/user/activity' && <section><h2>Recent activity</h2>{account.activity.length ? <ol className="user-activity-list">{account.activity.map((event, index) => <li key={`${event.timestamp}-${index}`}><strong>{event.event_type.replaceAll('_', ' ')}</strong><time>{event.timestamp ? new Date(event.timestamp).toLocaleString() : 'Time unavailable'}</time>{event.query && <span>Search: {event.query}</span>}</li>)}</ol> : <p>No activity recorded yet.</p>}<h2>Recently viewed products</h2>{account.recently_viewed.length ? <div className="discovery-product-grid">{account.recently_viewed.map((item) => productCard(item))}</div> : <p>No product views yet.</p>}</section>}
        {busy && <p role="status">Refreshing account…</p>}
      </section>
    </div>
  </main>
}
