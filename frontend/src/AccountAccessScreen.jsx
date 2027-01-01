import { useState } from 'react'
import { apiFetch } from './api.js'

export default function AccountAccessScreen({ mode = 'login' }) {
  const registering = mode === 'register'
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [consent, setConsent] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const result = await apiFetch(`/api/auth/${registering ? 'register' : 'login'}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(registering ? { name, email, password, marketing_consent: consent } : { email, password }) })
      localStorage.setItem('streetlane-user-session', result.access_token)
      window.location.assign('/user/dashboard')
    } catch (failure) { setError(failure.message || 'Backend is unavailable.') }
    finally { setBusy(false) }
  }
  return <main className="admin-login-page"><section className="admin-login-card">
    <a className="admin-login-brand" href="/"><span>S</span><b>STREETLANE <small>AI / SHOP</small></b></a>
    <p className="admin-login-kicker">YOUR PERSONAL SHOPPING SPACE</p><h1>{registering ? 'Create your account.' : 'Welcome back.'}</h1>
    <form onSubmit={submit} className="admin-login-form">
      {registering && <><label htmlFor="account-name">Name</label><input id="account-name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required /></>}
      <label htmlFor="account-email">Email</label><input id="account-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
      <label htmlFor="account-password">Password</label><input id="account-password" type="password" autoComplete={registering ? 'new-password' : 'current-password'} minLength={registering ? 12 : 1} value={password} onChange={(event) => setPassword(event.target.value)} required />
      {registering && <label className="account-consent"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I agree to receive product and marketing emails. This is optional.</label>}
      {error && <p className="admin-login-error" role="alert">{error}</p>}
      <button className="admin-login-submit" disabled={busy}>{busy ? 'Please wait…' : registering ? 'Create account' : 'Sign in'}</button>
    </form>
    <p>{registering ? 'Already have an account?' : 'New to STREETLANE?'} <a href={registering ? '/login' : '/register'}>{registering ? 'Sign in' : 'Create account'}</a></p>
    <a href="/">Continue browsing products</a>
  </section></main>
}
