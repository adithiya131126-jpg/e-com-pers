import { useEffect, useMemo, useState } from 'react'
import { discoverAdminAccess, LOCAL_ADMIN_ACCESS } from './adminApi.js'
import { fetchSendLog } from './sendLogApi.js'
import { fetchUnknownDeliveries, resolveUnknownDelivery } from './deliveryUnknownApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const statusLabel = { preview: 'Preview', sent: 'Sent', failed: 'Failed', skipped: 'Skipped', sending: 'Sending' }
const timeLabel = (value) => {
  if (!value) return 'Time not recorded'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Time not recorded' : date.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export default function SendLogScreen() {
  const [accessToken, setAccessToken] = useState('')
  const [entries, setEntries] = useState([])
  const [unknownAttempts, setUnknownAttempts] = useState([])
  const [resolutionNotes, setResolutionNotes] = useState({})
  const [resolutionBusy, setResolutionBusy] = useState('')
  const [resolutionMessage, setResolutionMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [campaignFilter, setCampaignFilter] = useState('all')
  const [refreshCount, setRefreshCount] = useState(0)

  useEffect(() => {
    let active = true
    discoverAdminAccess({ apiUrl })
      .then((access) => { if (active && access) setAccessToken(access) })
      .catch(() => { if (active) setError('Backend is not reachable. Start the backend and refresh this page.') })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!accessToken) return
    let active = true
    setLoading(true)
    setError('')
    Promise.all([
      fetchSendLog({ apiUrl, accessToken }),
      fetchUnknownDeliveries({ apiUrl, accessToken }),
    ])
      .then(([rows, unknownRows]) => {
        if (active) {
          setEntries(rows)
          setUnknownAttempts(unknownRows)
        }
      })
      .catch((requestError) => { if (active) setError(requestError.message || 'Campaign logs could not be loaded.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [accessToken, refreshCount])

  useEffect(() => {
    const onFocus = () => setRefreshCount((value) => value + 1)
    const onStorage = (event) => {
      if (event.key === 'personalise-data-updated-at') setRefreshCount((value) => value + 1)
    }
    window.addEventListener('focus', onFocus)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener('focus', onFocus)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const campaigns = useMemo(() => {
    const unique = new Map()
    for (const entry of entries) {
      const key = entry.campaign_id || entry.campaign_name || 'unknown'
      if (!unique.has(key)) unique.set(key, entry.campaign_name || key)
    }
    return [...unique.entries()].sort((first, second) => first[1].localeCompare(second[1]))
  }, [entries])

  const filteredEntries = useMemo(() => entries.filter((entry) =>
    (statusFilter === 'all' || entry.status === statusFilter)
    && (campaignFilter === 'all' || entry.campaign_id === campaignFilter),
  ), [entries, statusFilter, campaignFilter])

  async function resolveAttempt(attempt, state) {
    const note = String(resolutionNotes[attempt.id] || '').trim()
    if (note.length < 3) {
      setError('Add a short operator note before recording a delivery decision.')
      return
    }
    const confirmNoDelivery = state === 'confirmed_not_delivered'
      && window.confirm('Confirm provider evidence shows this message was not delivered? This records a decision and does not send or retry email.')
    if (state === 'confirmed_not_delivered' && !confirmNoDelivery) return
    setResolutionBusy(attempt.id)
    setError('')
    setResolutionMessage('')
    try {
      await resolveUnknownDelivery({
        apiUrl, accessToken, attemptId: attempt.id, state, note, confirmNoDelivery,
      })
      setResolutionMessage('Decision recorded. This attempt remains blocked from automatic resend.')
      setRefreshCount((value) => value + 1)
    } catch (requestError) {
      setError(requestError.message || 'Delivery decision could not be recorded.')
    } finally {
      setResolutionBusy('')
    }
  }

  const navigation = <>
    <nav className="platform-nav" aria-label="Platform screens"><a href="/overview">Overview</a><a href="/segments">Segments</a><a href="/customers">Customers</a><a href="/campaigns">Campaigns</a><a className="is-current" href="/send-log">Send log</a><a href="/">Upload data</a></nav>
    <div className="admin-session"><span>{accessToken === LOCAL_ADMIN_ACCESS ? 'Local synthetic demo' : 'Demo data unavailable'}</span></div>
  </>

  if (!accessToken) return <DemoUnavailable title="Local campaign activity unavailable" detail={error} />

  return <div className="admin-shell csv-shell">
    <header className="admin-header"><a className="admin-shop-name" href="/">PERSONALISE</a><div className="platform-header-actions">{navigation}</div></header>
    <main className="csv-content send-log-content">
      <div className="csv-title send-log-title"><div><p className="admin-eyebrow">Campaign activity</p><h1>Send log</h1><p>Preview, send, failure, and skip history for recent campaigns.</p></div>
        <button className="overview-refresh" onClick={() => setRefreshCount((value) => value + 1)} disabled={loading}>{loading ? 'Refreshing…' : '↻ Refresh log'}</button>
      </div>
      <section className="send-log-safety"><strong>Private admin log</strong><span>Only campaign status and safe message details are shown. Passwords, app keys, and authorization tokens are excluded.</span></section>
      <section className="send-log-filters" aria-label="Filter send log">
        <label>Status<select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
          <option value="all">All statuses</option><option value="preview">Preview</option><option value="sent">Sent</option><option value="failed">Failed</option><option value="skipped">Skipped</option><option value="sending">Sending</option>
        </select></label>
        <label>Campaign<select value={campaignFilter} onChange={(event) => setCampaignFilter(event.target.value)}>
          <option value="all">All campaigns</option>{campaigns.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
        </select></label>
        {(statusFilter !== 'all' || campaignFilter !== 'all') && <button className="send-log-clear" onClick={() => { setStatusFilter('all'); setCampaignFilter('all') }}>Clear filters</button>}
        <span className="send-log-count">{filteredEntries.length} record(s) · latest 200 loaded</span>
      </section>

      {error && <p className="campaign-screen-error" role="alert">{error}</p>}
      {resolutionMessage && <p className="saas-message" role="status">{resolutionMessage}</p>}
      <section className="saas-card delivery-review-panel" aria-labelledby="delivery-review-title">
        <div className="saas-section-heading"><div><h2 id="delivery-review-title">Unknown delivery review</h2><p>SMTP outcomes marked unknown are never resent automatically. Recording a decision does not send email.</p></div><span className="send-log-count">{unknownAttempts.length} unresolved attempt(s)</span></div>
        {!unknownAttempts.length && <div className="saas-empty"><strong>No unknown delivery attempts</strong><span>Interrupted SMTP attempts will appear here for owner review.</span></div>}
        {unknownAttempts.map((attempt) => {
          const latest = attempt.resolution_history?.at(-1)
          return <article className="delivery-review-item" key={attempt.id}>
            <div className="delivery-review-heading"><div><strong>{attempt.campaign_name}</strong><span>{attempt.customer_name} · {timeLabel(attempt.timestamp)}</span></div><span className="send-log-status status-unknown">Delivery unknown</span></div>
            <p>Attempt ID: <code>{attempt.id}</code>{attempt.scheduled_run_id ? <> · Run: <code>{attempt.scheduled_run_id}</code></> : null}</p>
            <label>Operator note<textarea value={resolutionNotes[attempt.id] || ''} onChange={(event) => setResolutionNotes((current) => ({ ...current, [attempt.id]: event.target.value }))} maxLength="500" placeholder="Record the provider evidence reviewed." /></label>
            <div className="delivery-review-actions">
              <button className="saas-secondary-button" disabled={resolutionBusy === attempt.id || (resolutionNotes[attempt.id] || '').trim().length < 3} onClick={() => resolveAttempt(attempt, 'confirmed_delivered')}>Confirm delivered</button>
              <button className="saas-secondary-button" disabled={resolutionBusy === attempt.id || (resolutionNotes[attempt.id] || '').trim().length < 3} onClick={() => resolveAttempt(attempt, 'confirmed_not_delivered')}>Confirm not delivered</button>
              <button className="saas-secondary-button" disabled={resolutionBusy === attempt.id || (resolutionNotes[attempt.id] || '').trim().length < 3} onClick={() => resolveAttempt(attempt, 'unresolved')}>Keep unresolved</button>
            </div>
            {latest && <div className="delivery-resolution-history"><strong>Latest decision: {latest.state}</strong><span>By {latest.actor_id} · {timeLabel(latest.created_at)} · {latest.note}</span></div>}
          </article>
        })}
      </section>
      {loading && !entries.length && <div className="overview-loading" role="status">Loading send log…</div>}
      {!loading && !error && !entries.length && <section className="overview-empty send-log-empty"><span className="overview-empty-mark" aria-hidden="true">≡</span><p className="admin-eyebrow">Campaign activity</p><h2>No log entries yet</h2><p>Preview or run a campaign to create a record here.</p><a className="overview-upload-link" href="/campaigns">Open campaigns</a></section>}
      {entries.length > 0 && !filteredEntries.length && <div className="send-log-no-match">No records match these filters. Change or clear the filters to see more.</div>}
      {filteredEntries.length > 0 && <div className="send-log-table-wrap"><table className="send-log-table">
        <thead><tr><th>Time</th><th>Campaign</th><th>Segment</th><th>Customer</th><th>Status</th><th>Reason / detail</th></tr></thead>
        <tbody>{filteredEntries.map((entry) => <tr key={entry.id || `${entry.timestamp}-${entry.campaign_id}-${entry.customer_name}`}>
          <td>{timeLabel(entry.timestamp)}</td><td>{entry.campaign_name || entry.campaign_id || 'Campaign'}</td>
          <td>{entry.segment || (entry.target_type === 'rule' ? 'Rule-based' : '—')}</td><td>{entry.customer_name || 'Customer'}</td>
          <td><span className={`send-log-status status-${entry.status || 'unknown'}`}>{statusLabel[entry.status] || entry.status || 'Unknown'}</span></td>
          <td className={entry.status === 'failed' ? 'send-log-error-detail' : ''}>{entry.detail || '—'}</td>
        </tr>)}</tbody>
      </table></div>}
      <footer className="csv-footer">Filters apply to the latest 200 campaign log entries.</footer>
    </main>
  </div>
}
