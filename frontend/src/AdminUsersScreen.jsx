import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { adminHeaders } from './adminApi.js'
import { ADMIN_SESSION_KEY } from './adminAuth.js'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
async function readJson(response, fallback) {
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || fallback)
  return result
}

export default function AdminUsersScreen() {
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selected, setSelected] = useState(null)
  const [profile, setProfile] = useState(null)
  const [name, setName] = useState('')
  const [interests, setInterests] = useState('')
  const [saving, setSaving] = useState(false)
  const token = () => localStorage.getItem(ADMIN_SESSION_KEY) || ''

  async function load(search = query) {
    setLoading(true); setError('')
    try {
      const result = await readJson(await sessionFetch(`${apiUrl}/api/admin/users?q=${encodeURIComponent(search)}`, { headers: adminHeaders(token()) }), 'Registered user directory could not be loaded.')
      setRows(result.users || []); setTotal(result.total || 0)
    } catch (failure) { setError(failure.message) }
    finally { setLoading(false) }
  }
  async function openProfile(user) {
    setSelected(user.id); setProfile(null); setError(''); setNotice('')
    try {
      const result = await readJson(await sessionFetch(`${apiUrl}/api/admin/users/${encodeURIComponent(user.id)}`, { headers: adminHeaders(token()) }), 'User profile could not be loaded.')
      setProfile(result); setName(result.user.name || ''); setInterests((result.user.interests || []).join(', '))
    } catch (failure) { setError(failure.message) }
  }
  async function saveProfile(event) {
    event.preventDefault(); setSaving(true); setError(''); setNotice('')
    try {
      const updated = await readJson(await sessionFetch(`${apiUrl}/api/admin/users/${encodeURIComponent(selected)}`, { method: 'PATCH', headers: adminHeaders(token(), { 'Content-Type': 'application/json' }), body: JSON.stringify({ name, interests: interests.split(',').map((part) => part.trim()).filter(Boolean) }) }), 'User profile could not be updated.')
      setProfile((current) => ({ ...current, user: updated })); setNotice('User profile updated and audit logged.'); await load()
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }
  async function setActive(user) {
    const active = !user.active
    if (!active && !window.confirm(`Deactivate ${user.name || user.email}? Their current sessions will be revoked.`)) return
    setError(''); setNotice('')
    try {
      await readJson(await sessionFetch(`${apiUrl}/api/admin/users/${encodeURIComponent(user.id)}/status`, { method: 'PATCH', headers: adminHeaders(token(), { 'Content-Type': 'application/json' }), body: JSON.stringify({ active }) }), 'Account status could not be updated.')
      setNotice(`Account ${active ? 'activated' : 'deactivated'}; existing sessions were revoked and the action was audit logged.`)
      if (profile?.user.id === user.id) setProfile((current) => ({ ...current, user: { ...current.user, active } }))
      await load()
    } catch (failure) { setError(failure.message) }
  }
  useEffect(() => { void load('') }, [])
  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Account administration</p><h1>Registered users</h1><p>Customer accounts only. Passwords and authentication secrets are never shown.</p></div><button className="saas-secondary-button" onClick={() => load()} disabled={loading}>Refresh</button></div>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}{notice && <p className="saas-message" role="status">{notice}</p>}
    <section className="saas-card"><form className="saas-inline-form" onSubmit={(event) => { event.preventDefault(); void load(query) }}><label htmlFor="admin-user-search">Find users by name or email</label><input id="admin-user-search" value={query} onChange={(event) => setQuery(event.target.value)} /><button className="saas-primary-button" disabled={loading}>Search users</button></form>
      {loading && <p role="status">Loading registered users…</p>}
      {!loading && !error && rows.length === 0 && <div className="saas-empty"><strong>No registered users found</strong><span>{query ? 'Try another name or email.' : 'New customer accounts will appear here.'}</span></div>}
      {rows.length > 0 && <><p>{total} registered customer account{total === 1 ? '' : 's'}</p><div className="admin-user-table-wrap"><table className="admin-user-table"><thead><tr><th>Name</th><th>Email</th><th>Registered</th><th>Marketing consent</th><th>Verified</th><th>Status</th><th>Actions</th></tr></thead><tbody>{rows.map((user) => <tr key={user.id}><td>{user.name || 'Name unavailable'}</td><td>{user.email}</td><td>{user.created_at ? new Date(user.created_at).toLocaleString() : 'Unavailable'}</td><td>{user.marketing_consent ? 'Yes' : 'No'}</td><td>{user.email_verified === false ? 'No' : 'Yes'}</td><td>{user.active ? 'Active' : 'Inactive'}</td><td><button className="saas-secondary-button" onClick={() => openProfile(user)}>View profile</button> <button className="saas-secondary-button" onClick={() => setActive(user)}>{user.active ? 'Deactivate' : 'Activate'}</button></td></tr>)}</tbody></table></div></>}
    </section>
    {selected && <section className="saas-card" aria-live="polite"><div className="saas-section-heading"><div><h2>User profile</h2><p>{profile?.user.email || 'Loading profile…'}</p></div><button className="saas-secondary-button" onClick={() => { setSelected(null); setProfile(null) }}>Close</button></div>
      {profile && <><form className="saas-inline-form" onSubmit={saveProfile}><label>Name<input value={name} onChange={(event) => setName(event.target.value)} maxLength={160} required /></label><label>Interests (comma separated)<input value={interests} onChange={(event) => setInterests(event.target.value)} placeholder="Footwear, bags" /></label><button className="saas-primary-button" disabled={saving}>{saving ? 'Saving…' : 'Save profile'}</button></form><p>Registered {profile.user.created_at ? new Date(profile.user.created_at).toLocaleString() : 'date unavailable'} · {profile.user.active ? 'Active' : 'Inactive'} · Email consent: {profile.user.marketing_consent ? 'Yes' : 'No'}</p>
        <h3>Interests</h3><p>{profile.user.interests?.length ? profile.user.interests.join(', ') : 'No interests saved.'}</p>
        <h3>Recommendation history</h3>{profile.recommendation_history?.length ? <ul>{profile.recommendation_history.map((item) => <li key={item.id}>{new Date(item.created_at).toLocaleString()} · {(item.product_ids || []).join(', ') || 'No products recorded'}</li>)}</ul> : <p>No recommendation requests recorded.</p>}
        <h3>Wishlist</h3>{profile.wishlist?.length ? <ul>{profile.wishlist.map((item) => <li key={item.id}>{item.name}</li>)}</ul> : <p>No saved products.</p>}
        <h3>Activity history</h3>{profile.activity?.length ? <ul>{profile.activity.map((item) => <li key={item.id}>{item.timestamp ? new Date(item.timestamp).toLocaleString() : 'Date unavailable'} · {item.event_type}{item.product?.name ? ` · ${item.product.name}` : item.query ? ` · “${item.query}”` : ''}</li>)}</ul> : <p>No activity recorded.</p>}
        <h3>Search history</h3>{profile.search_history?.length ? <ul>{profile.search_history.map((item) => <li key={item.id}>{item.timestamp ? new Date(item.timestamp).toLocaleString() : 'Date unavailable'} · {item.query}</li>)}</ul> : <p>No searches recorded.</p>}
      </>}
    </section>}
  </>
}
