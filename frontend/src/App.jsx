import OverviewScreen from './OverviewScreen.jsx'
import CustomerProfileScreen from './CustomerProfileScreen.jsx'
import SegmentsScreen from './SegmentsScreen.jsx'
import CampaignsScreen from './CampaignsScreen.jsx'
import SendLogScreen from './SendLogScreen.jsx'
import ShopConnectionsScreen from './ShopConnectionsScreen.jsx'
import RecommendationsScreen from './RecommendationsScreen.jsx'
import ApiIntegrationScreen from './ApiIntegrationScreen.jsx'
import SettingsScreen from './SettingsScreen.jsx'
import AutomationScreen from './AutomationScreen.jsx'
import CsvUploadScreen from './CsvUploadScreen.jsx'
import ProductDiscoveryScreen from './ProductDiscoveryScreen.jsx'
import { useEffect, useState } from 'react'
import { ADMIN_SESSION_KEY, signInAdmin, signOutAdmin, validateAdminSession } from './adminAuth.js'

const navigation = [
  { label: 'Product Discovery', href: '/', icon: 'PD' },
  { label: 'Demo Overview', href: '/overview', icon: 'OV' },
  { label: 'Shop Records', href: '/shops', icon: 'SH' },
  { label: 'Customers', href: '/customers', icon: 'CU' },
  { label: 'Customer Segmentation', href: '/segments', icon: 'SG' },
  { label: 'AI Recommendations', href: '/recommendations', icon: 'AI' },
  { label: 'Marketing Automation', href: '/automation', icon: 'MA' },
  { label: 'Campaign Management', href: '/campaigns', icon: 'CM' },
  { label: 'Campaign Activity', href: '/send-log', icon: 'DR' },
  { label: 'Analytics & Reports', href: '/analytics', icon: 'AR' },
  { label: 'API Integration', href: '/api-integration', icon: 'API' },
  { label: 'App Information', href: '/settings', icon: 'ST' },
  { label: 'Demo Data', href: '/import', icon: 'DD' },
]

const route = window.location.pathname.replace(/\/$/, '') || '/'
const page = route === '/' || route === '/discover' ? <ProductDiscoveryScreen /> : route === '/shops' ? <ShopConnectionsScreen />
  : route === '/customers' ? <CustomerProfileScreen />
    : route === '/segments' ? <SegmentsScreen />
      : route === '/recommendations' ? <RecommendationsScreen />
        : route === '/automation' ? <AutomationScreen />
          : route === '/campaigns' ? <CampaignsScreen />
        : route === '/analytics' ? <OverviewScreen analytics />
            : route === '/send-log' ? <SendLogScreen />
              : route === '/api-integration' ? <ApiIntegrationScreen />
                  : route === '/settings' ? <SettingsScreen />
                    : route === '/import' ? <CsvUploadScreen />
                  : route === '/overview' ? <OverviewScreen /> : <ProductDiscoveryScreen />

export default function App() {
const active = route
  const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
  const [token, setToken] = useState(() => localStorage.getItem(ADMIN_SESSION_KEY) || '')
  const [user, setUser] = useState(null)
  const [checking, setChecking] = useState(true)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    validateAdminSession({ apiUrl, token }).then((account) => {
      if (!active) return
      if (!account) { localStorage.removeItem(ADMIN_SESSION_KEY); setToken('') }
      setUser(account)
    }).catch(() => { if (active) { localStorage.removeItem(ADMIN_SESSION_KEY); setToken(''); setUser(null) } })
      .finally(() => { if (active) setChecking(false) })
    return () => { active = false }
  }, [])

  async function login(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const result = await signInAdmin({ apiUrl, email, password })
      localStorage.setItem(ADMIN_SESSION_KEY, result.access_token)
      setToken(result.access_token); setUser(result.user); window.location.assign('/overview')
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }

  async function logout() {
    try { await signOutAdmin({ apiUrl, token }) } catch { /* Clear the local session even if the backend is offline. */ }
    localStorage.removeItem(ADMIN_SESSION_KEY); setToken(''); setUser(null)
  }

  if (checking) return <div className="auth-loading" role="status">Checking admin session…</div>
  if (!user || !token) return <main className="admin-login-page"><section className="admin-login-card">
    <a className="admin-login-brand" href="/" aria-label="STREETLANE AI"><span>S</span><b>STREETLANE <small>AI / ADMIN</small></b></a>
    <p className="admin-login-kicker">LOCAL CONTROL ROOM</p><h1>Welcome back.</h1><p className="admin-login-copy">Sign in to manage your STREETLANE workspace.</p>
    <form onSubmit={login} className="admin-login-form">
      <label htmlFor="admin-email">Admin email</label><input id="admin-email" type="email" autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} required />
      <label htmlFor="admin-password">Password</label><div className="admin-password-field"><input id="admin-password" type={showPassword ? 'text' : 'password'} autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /><button type="button" onClick={() => setShowPassword((shown) => !shown)}>{showPassword ? 'Hide' : 'Show'}</button></div>
      {error && <p className="admin-login-error" role="alert">{error}</p>}
      <button className="admin-login-submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in to Dashboard'}</button>
    </form><p className="admin-login-local">PRIVATE LOCAL ADMIN ACCESS <span>●</span></p>
  </section></main>

  return <div className="saas-layout">
    <aside className="saas-sidebar">
      <a className="saas-brand" href="/" aria-label="STREETLANE AI home"><span className="saas-brand-mark">S</span><span>STREETLANE <small>PERSONALISATION CLOUD</small></span></a>
      <p className="saas-nav-label">LOCAL DEMO</p>
      <nav className="saas-navigation" aria-label="Main navigation">
        {navigation.map((item) => <a key={item.href} href={item.href} className={active === item.href ? 'is-active' : ''} aria-current={active === item.href ? 'page' : undefined}>
          <span className="saas-nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span>
        </a>)}
      </nav>
      <div className="saas-sidebar-footer"><span className="saas-status-dot" /> SYNTHETIC DATA <small>Local demo application</small></div>
    </aside>
    <main className="saas-main"><header className="saas-topbar"><div><span>STREETLANE AI</span><b>/</b><strong>{navigation.find((item) => item.href === active)?.label || 'Overview'}</strong></div><div className="saas-top-actions"><span>{user.email}</span><button onClick={logout}>Log out</button></div></header><div className="saas-page">{page}</div></main>
  </div>
}
