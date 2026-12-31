import { useState } from 'react'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const fragment = new URLSearchParams(window.location.hash.slice(1))
const resetToken = fragment.get('password-reset') || ''
const verificationToken = fragment.get('verify-email') || ''

export default function AccountRecoveryScreen() {
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function verifyEmail() {
    setBusy(true)
    try {
      const response = await fetch(`${apiUrl}/api/auth/verify-email/complete`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: verificationToken }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Verification link is invalid or expired.')
      setMessage(result.detail || 'Email verified. You can sign in now.')
      history.replaceState(null, '', window.location.pathname)
    } catch (requestError) { setError(requestError.message || 'Could not verify this email.') }
    finally { setBusy(false) }
  }

  async function resetPassword(event) {
    event.preventDefault(); setError(''); setMessage('')
    if (password !== confirmation) { setError('Passwords do not match.'); return }
    setBusy(true)
    try {
      const response = await fetch(`${apiUrl}/api/auth/password-reset/complete`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: resetToken, new_password: password }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Reset link is invalid or expired.')
      setMessage(result.detail || 'Password updated. You can sign in now.')
      history.replaceState(null, '', window.location.pathname)
      setPassword(''); setConfirmation('')
    } catch (requestError) { setError(requestError.message || 'Could not update the password.') }
    finally { setBusy(false) }
  }

  if (verificationToken) {
    return <section className="saas-card saas-auth-card"><div className="saas-page-heading"><div><p className="saas-eyebrow">Account security</p><h1>Verify email</h1><p>Confirm the workspace owner address with this signed one-use link.</p></div></div><button className="saas-primary-button" onClick={verifyEmail} disabled={busy}>{busy ? 'Verifying…' : 'Verify email'}</button>{message && <p className="saas-message" role="status">{message}</p>}{error && <p className="saas-message is-error" role="alert">{error}</p>}</section>
  }

  if (!resetToken) return <section className="saas-card saas-auth-card"><div className="saas-page-heading"><div><p className="saas-eyebrow">Account security</p><h1>Recovery link missing</h1><p>Email-based recovery and verification are disabled. Contact an authorized workspace administrator.</p></div></div><a className="saas-primary-link" href="/settings">Open Settings</a></section>

  return <section className="saas-card saas-auth-card"><div className="saas-page-heading"><div><p className="saas-eyebrow">Account security</p><h1>Reset password</h1><p>Choose a new password with at least 12 characters.</p></div></div><form className="saas-form" onSubmit={resetPassword}><label>New password<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} maxLength={256} required /></label><label>Confirm password<input type="password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} minLength={12} maxLength={256} required /></label><button className="saas-primary-button" disabled={busy}>{busy ? 'Saving…' : 'Update password'}</button></form>{message && <p className="saas-message" role="status">{message}</p>}{error && <p className="saas-message is-error" role="alert">{error}</p>}</section>
}
