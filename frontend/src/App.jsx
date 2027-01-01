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
import AccountAccessScreen from './AccountAccessScreen.jsx'
import UserAccountScreen from './UserAccountScreen.jsx'
import AdminUsersScreen from './AdminUsersScreen.jsx'
import AdminProductsScreen from './AdminProductsScreen.jsx'

const navigation = [
  { label: 'Dashboard', href: '/admin/dashboard', legacy: '/overview', icon: 'OV' },
  { label: 'Users', href: '/admin/users', legacy: '/customers', icon: 'US' },
  { label: 'Customers', href: '/admin/customers', legacy: '/customers', icon: 'CU' },
  { label: 'Products', href: '/admin/products', legacy: '/import', icon: 'PD' },
  { label: 'Recommendations', href: '/admin/recommendations', legacy: '/recommendations', icon: 'AI' },
  { label: 'Analytics', href: '/admin/analytics', legacy: '/analytics', icon: 'AR' },
  { label: 'Campaigns', href: '/admin/campaigns', legacy: '/campaigns', icon: 'CM' },
  { label: 'Email activity', href: '/admin/emails', legacy: '/send-log', icon: 'EM' },
  { label: 'Integrations', href: '/admin/integrations', legacy: '/settings', icon: 'IN' },
  { label: 'Settings', href: '/admin/settings', legacy: '/api-integration', icon: 'ST' },
  { label: 'Shops', href: '/admin/shops', legacy: '/shops', icon: 'SH' },
  { label: 'Segmentation', href: '/admin/segments', legacy: '/segments', icon: 'SG' },
  { label: 'Automation', href: '/admin/automation', legacy: '/automation', icon: 'MA' },
  { label: 'Import data', href: '/admin/import', legacy: '/import', icon: 'DD' },
]

const route = window.location.pathname.replace(/\/$/, '') || '/'

export default function App() {
  if (route === '/login') return <AccountAccessScreen mode="login" />
  if (route === '/register') return <AccountAccessScreen mode="register" />
  if (route === '/account') { window.location.replace('/user/dashboard'); return null }
  if (route === '/user' || route.startsWith('/user/')) return <UserAccountScreen route={route} />
  if (route === '/' || route === '/discover') return <ProductDiscoveryScreen />
  const adminRoute = route.startsWith('/admin/') || route === '/admin' || ['/overview', '/shops', '/customers', '/segments', '/recommendations', '/automation', '/campaigns', '/analytics', '/send-log', '/api-integration', '/settings', '/import'].includes(route)
  if (!adminRoute) return <ProductDiscoveryScreen />
  const legacyToAdmin = { '/overview': '/admin/dashboard', '/shops': '/admin/shops', '/customers': '/admin/customers', '/segments': '/admin/segments', '/recommendations': '/admin/recommendations', '/automation': '/admin/automation', '/campaigns': '/admin/campaigns', '/analytics': '/admin/analytics', '/send-log': '/admin/emails', '/api-integration': '/admin/settings', '/settings': '/admin/integrations', '/import': '/admin/import' }
  if (legacyToAdmin[route]) { window.location.replace(legacyToAdmin[route]); return null }
  if (route === '/admin' || route === '/admin/login') {
    if (route !== '/admin/login') { window.location.replace('/admin/login'); return null }
  }
  const pageRoute = route === '/admin/dashboard' ? 'dashboard' : route === '/admin/users' ? 'users' : route === '/admin/customers' ? 'customers' : route === '/admin/products' ? 'products' : route === '/admin/recommendations' ? 'recommendations' : route === '/admin/analytics' ? 'analytics' : route === '/admin/campaigns' ? 'campaigns' : route === '/admin/emails' ? 'emails' : route === '/admin/integrations' ? 'integrations' : route === '/admin/settings' ? 'settings' : route === '/admin/shops' ? 'shops' : route === '/admin/segments' ? 'segments' : route === '/admin/automation' ? 'automation' : route === '/admin/import' ? 'import' : 'dashboard'
  const page = pageRoute === 'dashboard' ? <OverviewScreen /> : pageRoute === 'users' ? <AdminUsersScreen /> : pageRoute === 'customers' ? <CustomerProfileScreen /> : pageRoute === 'products' ? <AdminProductsScreen /> : pageRoute === 'import' ? <CsvUploadScreen /> : pageRoute === 'recommendations' ? <RecommendationsScreen /> : pageRoute === 'analytics' ? <OverviewScreen analytics /> : pageRoute === 'campaigns' ? <CampaignsScreen /> : pageRoute === 'emails' ? <SendLogScreen /> : pageRoute === 'integrations' ? <SettingsScreen /> : pageRoute === 'settings' ? <ApiIntegrationScreen /> : pageRoute === 'shops' ? <ShopConnectionsScreen /> : pageRoute === 'segments' ? <SegmentsScreen /> : <AutomationScreen />
  const active = `/admin/${pageRoute}`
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
      if (account && window.location.pathname === '/admin/login') window.location.replace('/admin/dashboard')
    }).catch(() => { if (active) { setError('The backend could not verify the saved admin session. Check the local backend and retry.'); setUser(null) } })
      .finally(() => { if (active) setChecking(false) })
    return () => { active = false }
  }, [])

  async function login(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const result = await signInAdmin({ apiUrl, email, password })
      localStorage.setItem(ADMIN_SESSION_KEY, result.access_token)
      setToken(result.access_token); setUser(result.user); window.location.assign('/admin/dashboard')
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
      <p className="saas-nav-label">ADMIN CONTROL ROOM</p>
      <nav className="saas-navigation" aria-label="Main navigation">
        {navigation.map((item) => <a key={item.href} href={item.href} className={active === item.href ? 'is-active' : ''} aria-current={active === item.href ? 'page' : undefined}>
          <span className="saas-nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span>
        </a>)}
      </nav>
      <div className="saas-sidebar-footer"><span className="saas-status-dot" /> PRIVATE ADMIN AREA <small>Local STREETLANE workspace</small></div>
    </aside>
    <main className="saas-main"><header className="saas-topbar"><div><span>STREETLANE AI</span><b>/</b><strong>{navigation.find((item) => item.href === active)?.label || 'Overview'}</strong></div><div className="saas-top-actions"><span>{user.email}</span><button onClick={logout}>Log out</button></div></header><div className="saas-page">{page}</div></main>
  </div>
}
