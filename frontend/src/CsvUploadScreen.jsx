import { useEffect, useState } from 'react'
import { fetchDemoStatus, loadDemoData, resetDemoData } from './demoDataApi.js'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export default function CsvUploadScreen() {
  const [status, setStatus] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh() {
    setError('')
    try { setStatus(await fetchDemoStatus(apiUrl)) } catch (failure) { setError(failure.message || 'Demo data status is unavailable.') }
  }

  useEffect(() => { void refresh() }, [])

  async function run(action) {
    if (action === 'reset' && !window.confirm('Reset the isolated synthetic demo data? Private tenant records are not affected.')) return
    setBusy(true); setError(''); setNotice('')
    try {
      const result = action === 'load' ? await loadDemoData(apiUrl) : await resetDemoData(apiUrl)
      setStatus({ loaded: result.loaded, customers: result.customers || 0 })
      setNotice(action === 'load' ? `Synthetic demo data loaded: ${result.customers} customers, ${result.products} products, ${result.orders} orders.` : 'Synthetic demo data reset.')
    } catch (failure) { setError(failure.message || 'Demo data action failed.') }
    finally { setBusy(false) }
  }

  return <>
    <div className="saas-page-heading"><div><p className="saas-eyebrow">Synthetic demo data</p><h1>Demo Data</h1><p>Load or reset fictional profiles and activity kept in isolated demo collections.</p></div><button className="saas-secondary-button" onClick={refresh} disabled={busy}>Refresh status</button></div>
    {error && <p className="saas-message is-error" role="alert">{error}</p>}{notice && <p className="saas-message" role="status">{notice}</p>}
    <section className="saas-card"><div className="saas-section-heading"><div><h2>Local demo workspace</h2><p>All records are synthetic. This tool does not import or display private tenant customer files.</p></div></div>
      <div className="saas-metric-grid"><article className="saas-metric-card"><span>Demo data</span><strong>{status?.loaded ? 'Loaded' : status ? 'Not loaded' : 'Checking'}</strong></article><article className="saas-metric-card"><span>Fictional customers</span><strong>{status?.customers ?? '—'}</strong></article></div>
      <div className="saas-shop-actions"><button className="saas-primary-button" onClick={() => run('load')} disabled={busy}>{busy ? 'Working…' : 'Load synthetic demo data'}</button><button className="saas-secondary-button" onClick={() => run('reset')} disabled={busy}>Reset demo data</button></div>
    </section>
  </>
}
