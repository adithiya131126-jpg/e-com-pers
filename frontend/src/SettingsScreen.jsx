import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { loadProviderStatuses, providerStatusLabel, testProviderConnection } from './marketplaceApi.js'
import { adminHeaders, discoverAdminAccess } from './adminApi.js'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

async function readJson(response, fallback) {
  const result = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(result.detail || fallback)
  return result
}

export default function SettingsScreen() {
  const [providers, setProviders] = useState([])
  const [adminToken, setAdminToken] = useState('')
  const [smtp, setSmtp] = useState(null)
  const [ai, setAi] = useState(null)
  const [ollama, setOllama] = useState(null)
  const [selectedModel, setSelectedModel] = useState('')
  const [flipkart, setFlipkart] = useState(null)
  const [loading, setLoading] = useState(true)
  const [testing, setTesting] = useState('')
  const [confirmTest, setConfirmTest] = useState(false)
  const [testPhrase, setTestPhrase] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh() {
    setLoading(true)
    setError('')
    try {
      const [marketplaces, aiStatus, token] = await Promise.all([
        loadProviderStatuses({ apiUrl }),
        sessionFetch(`${apiUrl}/api/public/ai/status`).then((response) => readJson(response, 'Local AI status could not be loaded.')),
        discoverAdminAccess({ apiUrl }),
      ])
      setProviders(marketplaces)
      setAi(aiStatus)
      setAdminToken(token)
      if (token) {
        const headers = adminHeaders(token)
        const [smtpStatus, flipkartStatus, ollamaStatus] = await Promise.all([
          sessionFetch(`${apiUrl}/api/admin/integrations/smtp/status`, { headers }).then((response) => readJson(response, 'SMTP status could not be loaded.')),
          sessionFetch(`${apiUrl}/api/admin/integrations/flipkart/status`, { headers }).then((response) => readJson(response, 'Flipkart status could not be loaded.')),
          sessionFetch(`${apiUrl}/api/admin/integrations/ollama/status`, { headers }).then((response) => readJson(response, 'Ollama status could not be loaded.')),
        ])
        setSmtp(smtpStatus); setFlipkart(flipkartStatus); setOllama(ollamaStatus); setSelectedModel(ollamaStatus.model || '')
      } else { setSmtp(null); setFlipkart(null); setOllama(null) }
    } catch (failure) { setError(failure.message) }
    finally { setLoading(false) }
  }

  useEffect(() => { void refresh() }, [])

  async function test(provider) {
    setTesting(provider); setError(''); setNotice('')
    try {
      const result = await testProviderConnection(provider, { apiUrl })
      setNotice(`${result.provider}: ${providerStatusLabel(result.status)}. ${result.detail}`)
      setProviders(await loadProviderStatuses({ apiUrl }))
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  async function sendTestEmail(event) {
    event.preventDefault(); setTesting('smtp'); setError(''); setNotice('')
    try {
      const result = await sessionFetch(`${apiUrl}/api/admin/integrations/smtp/test`, {
        method: 'POST', headers: adminHeaders(adminToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({ confirm_send: true }),
      }).then((response) => readJson(response, 'SMTP test could not be sent.'))
      setNotice(result.detail)
      setConfirmTest(false); setTestPhrase('')
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  async function testSmtpConnection() {
    setTesting('smtp-connection'); setError(''); setNotice('')
    try {
      const result = await sessionFetch(`${apiUrl}/api/admin/integrations/smtp/connect-test`, {
        method: 'POST', headers: adminHeaders(adminToken),
      }).then((response) => readJson(response, 'SMTP connection test failed.'))
      setNotice(result.detail)
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  async function testOllamaConnection() {
    setTesting('ollama'); setError(''); setNotice('')
    try {
      const result = await sessionFetch(`${apiUrl}/api/admin/integrations/ollama/connect-test`, { method: 'POST', headers: adminHeaders(adminToken) }).then((response) => readJson(response, 'Ollama connection test failed.'))
      setOllama(result); setAi(result); setNotice(result.detail)
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  async function selectOllamaModel() {
    setTesting('ollama-model'); setError(''); setNotice('')
    try {
      const result = await sessionFetch(`${apiUrl}/api/admin/integrations/ollama/model`, { method: 'PUT', headers: adminHeaders(adminToken, { 'Content-Type': 'application/json' }), body: JSON.stringify({ model: selectedModel }) }).then((response) => readJson(response, 'Ollama model could not be selected.'))
      setOllama(result); setAi(result); setNotice(`Selected ${result.model}; ${result.available ? 'model is available locally.' : 'model is not available.'}`)
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  async function verifyFlipkart() {
    setTesting('flipkart'); setError(''); setNotice('')
    try {
      const result = await sessionFetch(`${apiUrl}/api/admin/integrations/flipkart/verify`, { method: 'POST', headers: adminHeaders(adminToken) }).then((response) => readJson(response, 'Flipkart verification failed.'))
      setFlipkart(result); setNotice(result.detail)
      setProviders(await loadProviderStatuses({ apiUrl }))
    } catch (failure) { setError(failure.message) }
    finally { setTesting('') }
  }

  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Application information</p><h1>Settings</h1><p>Connection status comes from backend checks. Provider credentials stay on the backend and are never displayed here.</p></div><button className="saas-secondary-button" onClick={refresh} disabled={loading || Boolean(testing)}>Refresh status</button></div>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}
    {notice && <p className="saas-message" role="status">{notice}</p>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Marketplace connections</h2><p>Read only checks query product listings. They do not send messages or place orders.</p></div></div>
      {loading ? <p className="saas-message" role="status">Loading provider status…</p> : providers.length === 0 ? <div className="saas-empty"><strong>No marketplace providers are available</strong><span>Check the backend connection and refresh.</span></div> : <div className="saas-provider-list">{providers.map((provider) => <article className="saas-provider-row" key={provider.provider}>
        <div className="saas-provider-copy"><div><h3>{provider.provider}</h3><span className={`saas-provider-status status-${provider.status}`}>{providerStatusLabel(provider.status)}</span></div><p>{provider.detail}</p></div>
        <button className="saas-secondary-button" onClick={() => test(provider.provider)} disabled={!provider.configured || Boolean(testing)}>{testing === provider.provider ? 'Checking…' : 'Test connection'}</button>
      </article>)}</div>}
      <p className="saas-provider-note">Flipkart requires FLIPKART_AFFILIATE_ID and FLIPKART_AFFILIATE_TOKEN in backend configuration. Shopify credentials remain scoped to their authorized shop.</p>
    </section>
    {adminToken && <section className="saas-card"><div className="saas-section-heading"><div><h2>Flipkart Affiliate API verification</h2><p>Runs a read-only product search using server-side credentials. Affiliate tokens are never returned to the browser.</p></div><button className="saas-secondary-button" onClick={verifyFlipkart} disabled={Boolean(testing)}>{testing === 'flipkart' ? 'Verifying…' : 'Verify Flipkart API'}</button></div><p><strong>Status:</strong> {flipkart?.status || 'Not checked'}</p><p>{flipkart?.detail || 'Configure FLIPKART_AFFILIATE_ID and FLIPKART_AFFILIATE_TOKEN in the project root .env, then restart the backend.'}</p><p><strong>Last successful request:</strong> {flipkart?.last_success ? new Date(flipkart.last_success).toLocaleString() : 'No successful request recorded in this backend session.'}</p>{flipkart?.status === 'verified' && <p><strong>Products returned:</strong> {flipkart.products_available}</p>}</section>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Local Ollama AI</h2><p>AI features run only on the configured local Ollama service. Catalogue ranking remains available when Ollama is offline.</p></div></div>
      <div className="saas-provider-row"><div className="saas-provider-copy"><div><h3>{ai?.model || 'Model not configured'}</h3><span className={`saas-provider-status status-${ai?.available ? 'verified' : 'credentials_missing'}`}>{ai?.available ? 'Available' : ai?.status === 'model_not_found' ? 'Model not found' : ai?.status === 'service_unavailable' ? 'Service unavailable' : ai?.status === 'model_required' && ai?.service_available ? 'Service detected · choose model' : 'Configuration required'}</span></div><p>Configure OLLAMA_BASE_URL=http://localhost:11434 in the root .env. Selecting an installed model below saves OLLAMA_MODEL there for the next backend start.</p><p>{ai?.available ? 'Local ranking, explanation, and natural-language discovery are available.' : ai?.service_available ? `Ollama is responding and reports ${ai.installed_model_count} installed model(s). Recommendations remain available through the local catalogue engine.` : 'Start Ollama locally, then use Test Ollama connection. Recommendations remain available through the local catalogue engine.'}</p>{ollama?.installed_models?.length ? <p>Installed models: {ollama.installed_models.join(', ')}</p> : <p>No installed models were reported by the local service.</p>}</div></div>
      {adminToken && <div className="saas-inline-form"><label htmlFor="ollama-model-select">Installed Ollama model<select id="ollama-model-select" value={selectedModel} onChange={(event) => setSelectedModel(event.target.value)}><option value="">Choose an installed model</option>{(ollama?.installed_models || []).map((model) => <option key={model} value={model}>{model}</option>)}</select></label><button className="saas-secondary-button" onClick={testOllamaConnection} disabled={Boolean(testing)}>{testing === 'ollama' ? 'Testing…' : 'Test Ollama connection'}</button><button className="saas-primary-button" onClick={selectOllamaModel} disabled={!selectedModel || Boolean(testing)}>{testing === 'ollama-model' ? 'Saving…' : 'Select model'}</button></div>}
    </section>
    {adminToken && <section className="saas-card"><div className="saas-section-heading"><div><h2>SMTP email delivery</h2><p>SMTP credentials are read from backend environment settings and cannot be viewed or changed in this page.</p></div></div>
      <div className="saas-provider-row"><div className="saas-provider-copy"><div><h3>SMTP connection</h3><span className={`saas-provider-status status-${smtp?.configured ? 'verified' : 'credentials_missing'}`}>{smtp?.configured ? 'Configured' : smtp?.status === 'secure_tls_required' ? 'Secure TLS required' : smtp?.status === 'invalid_tls_configuration' ? 'Invalid TLS settings' : 'Configuration required'}</span></div><p>{smtp?.configured ? `Host ${smtp.host_set ? 'configured' : 'missing'} · authentication ${smtp.authentication_configured ? 'configured' : 'not configured'}` : 'Set SMTP_HOST, SMTP_PORT, SMTP_FROM_EMAIL, and either SMTP_USE_TLS=true or SMTP_USE_SSL=true. Set SMTP_USERNAME and SMTP_PASSWORD together when authentication is required.'}</p></div>
        <button className="saas-secondary-button" onClick={testSmtpConnection} disabled={!smtp?.configured || Boolean(testing)}>{testing === 'smtp-connection' ? 'Checking SMTP…' : 'Test secure SMTP connection'}</button>
        <button className="saas-secondary-button" onClick={() => { setConfirmTest((current) => !current); setTestPhrase('') }} disabled={!smtp?.configured || !smtp?.test_recipient_configured || Boolean(testing)}>{confirmTest ? 'Cancel test email' : 'Send confirmed test email'}</button>
      </div>
      {!smtp?.test_recipient_configured && <p className="saas-provider-note">Set TEST_EMAIL on the backend to enable the one-recipient test.</p>}
      {confirmTest && <form className="campaign-confirm-panel" onSubmit={sendTestEmail}><div><p className="admin-eyebrow">Explicit email confirmation</p><h3>Send one SMTP test email?</h3><p>This sends only to the backend’s configured TEST_EMAIL address. Type SEND TEST to continue.</p><label>Confirmation<input value={testPhrase} onChange={(event) => setTestPhrase(event.target.value)} autoComplete="off" required /></label></div><button className="campaign-confirm-button" disabled={testPhrase !== 'SEND TEST' || testing === 'smtp'}>{testing === 'smtp' ? 'Sending…' : 'Send test email'}</button></form>}
    </section>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Data boundary</h2><p>Public demo requests use synthetic records. Admin customer analytics use records supplied by STREETLANE workspaces.</p></div></div><div className="saas-metric-grid"><article className="saas-metric-card"><span>Customer records</span><strong className="saas-metric-label">Workspace and demo are separate</strong></article><article className="saas-metric-card"><span>Marketplace products</span><strong className="saas-metric-label">Provider listing data</strong></article><article className="saas-metric-card"><span>Email campaigns</span><strong className="saas-metric-label">Simulation by default</strong></article></div></section>
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Available tools</h2><p>Use these pages to explore the local application workflows.</p></div></div><div className="saas-settings-links"><a href="/shops">Shop demo records</a><a href="/campaigns">Campaign management</a><a href="/api-integration">Integration API documentation</a><a href="/import">Import synthetic demo data</a></div></section>
  </>
}
