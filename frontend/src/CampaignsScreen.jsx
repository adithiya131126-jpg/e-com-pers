import { sessionFetch } from './api.js'
import { useEffect, useState } from 'react'
import { adminHeaders, discoverAdminAccess, LOCAL_ADMIN_ACCESS } from './adminApi.js'
import { fetchCampaignSegments, fetchCampaignSettings, previewCampaignTarget, runCampaignTarget } from './campaignApi.js'
import DemoUnavailable from './DemoUnavailable.jsx'

const apiUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

function splitTarget(value) {
  const separator = value.indexOf(':')
  return { type: value.slice(0, separator), id: value.slice(separator + 1) }
}

function CampaignEmailPreview({ email }) {
  return <article className="campaign-email-preview">
    <div className="campaign-email-meta"><div><span>Personalized for</span><strong>{email.customer_name}</strong></div><div><span>Subject</span><strong>{email.subject}</strong></div></div>
    <p className="campaign-email-recipient">Delivery disabled · private recipient withheld</p>
    <iframe title={`Personalized email preview for ${email.customer_name}`} srcDoc={email.html} sandbox="" />
    <details><summary>Plain-text version</summary><pre>{email.text}</pre></details>
  </article>
}

export default function CampaignsScreen() {
  const [accessToken, setAccessToken] = useState('')
  const [config, setConfig] = useState(null)
  const [segments, setSegments] = useState([])
  const [setupLoading, setSetupLoading] = useState(false)
  const [setupError, setSetupError] = useState('')
  const [selectedTarget, setSelectedTarget] = useState('rule:inactive_customer')
  const [preview, setPreview] = useState(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const [refreshCount, setRefreshCount] = useState(0)
  const [confirming, setConfirming] = useState(false)
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  const [runResult, setRunResult] = useState(null)
  const [campaignToggleError, setCampaignToggleError] = useState('')
  const [campaignToggleBusy, setCampaignToggleBusy] = useState('')
  const [drafts, setDrafts] = useState([])
  const [draftForm, setDraftForm] = useState({ name: '', subject: '', content: '', audience_segment: 'all', audience_source: 'synthetic_demo', scheduled_at: '' })
  const [draftBusy, setDraftBusy] = useState(false)
  const [draftMessage, setDraftMessage] = useState('')
  const [editingDraftId, setEditingDraftId] = useState('')
  const [generatingContent, setGeneratingContent] = useState(false)
  const [liveDraftId, setLiveDraftId] = useState('')
  const [liveConfirmation, setLiveConfirmation] = useState('')
  const [liveSending, setLiveSending] = useState(false)

  useEffect(() => {
    let active = true
    discoverAdminAccess({ apiUrl })
      .then((access) => { if (active && access) setAccessToken(access) })
      .catch(() => { if (active) setSetupError('Backend is not reachable. Start the backend and refresh this page.') })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!accessToken) return
    let active = true
    setSetupLoading(true)
    setSetupError('')
    Promise.all([
      fetchCampaignSettings({ apiUrl, accessToken }),
      fetchCampaignSegments({ apiUrl, accessToken }),
      sessionFetch(`${apiUrl}/api/admin/campaign-drafts`, { headers: adminHeaders(accessToken) }).then(async (response) => { const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Campaign drafts could not be loaded.'); return result }),
    ]).then(([campaignConfig, segmentData, draftData]) => {
      if (!active) return
      setConfig(campaignConfig)
      setSegments(segmentData.segments || [])
      setDrafts(draftData.campaigns || [])
    }).catch((error) => {
      if (active) setSetupError(error.message || 'Campaign setup could not be loaded.')
    }).finally(() => { if (active) setSetupLoading(false) })
    return () => { active = false }
  }, [accessToken, refreshCount])

  useEffect(() => {
    if (!accessToken || !config) return
    let active = true
    const target = splitTarget(selectedTarget)
    setPreviewLoading(true)
    setPreviewError('')
    setRunResult(null)
    setConfirming(false)
    previewCampaignTarget({
      apiUrl, accessToken, targetType: target.type, targetId: target.id,
    }).then((result) => { if (active) setPreview(result) })
      .catch((error) => { if (active) { setPreview(null); setPreviewError(error.message || 'Campaign preview could not be loaded.') } })
      .finally(() => { if (active) setPreviewLoading(false) })
    return () => { active = false }
  }, [accessToken, config, selectedTarget, refreshCount])

  async function confirmSend() {
    const target = splitTarget(selectedTarget)
    setRunning(true)
    setRunError('')
    setRunResult(null)
    try {
      const result = await runCampaignTarget({
        apiUrl, accessToken, targetType: target.type, targetId: target.id,
      })
      setRunResult(result)
      setConfirming(false)
      setConfig((current) => current ? { ...current, send_log: result.send_log } : current)
      setRefreshCount((value) => value + 1)
    } catch (error) {
      setRunError(error.message || 'Campaign test run failed.')
    } finally {
      setRunning(false)
    }
  }

  async function setCampaignEnabled(campaign, enabled) {
    setCampaignToggleBusy(campaign.id)
    setCampaignToggleError('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/campaigns/${encodeURIComponent(campaign.id)}/enabled`, {
        method: 'PATCH',
        headers: adminHeaders(accessToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({ enabled }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Campaign status could not be updated.')
      setConfig((current) => current ? {
        ...current,
        campaigns: current.campaigns.map((item) => item.id === campaign.id ? { ...item, enabled: result.enabled } : item),
      } : current)
      setRefreshCount((value) => value + 1)
    } catch (error) {
      setCampaignToggleError(error.message || 'Campaign status could not be updated.')
    } finally {
      setCampaignToggleBusy('')
    }
  }

  async function createDraft(event) {
    event.preventDefault(); setDraftBusy(true); setDraftMessage('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/campaign-drafts${editingDraftId ? `/${encodeURIComponent(editingDraftId)}` : ''}`, { method: editingDraftId ? 'PATCH' : 'POST', headers: adminHeaders(accessToken, { 'Content-Type': 'application/json' }), body: JSON.stringify({ ...draftForm, scheduled_at: draftForm.scheduled_at ? new Date(draftForm.scheduled_at).toISOString() : null }) })
      const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Draft could not be saved.')
      setDrafts((current) => editingDraftId ? current.map((draft) => draft.id === result.id ? result : draft) : [result, ...current]); setEditingDraftId(''); setDraftForm({ name: '', subject: '', content: '', audience_segment: 'all', audience_source: 'synthetic_demo', scheduled_at: '' }); setDraftMessage('Draft saved. Delivery remains disabled.')
    } catch (error) { setDraftMessage(error.message || 'Draft could not be saved.') }
    finally { setDraftBusy(false) }
  }

  async function generateCampaignContent() {
    const brief = [draftForm.name && `Campaign: ${draftForm.name}`, draftForm.subject && `Subject: ${draftForm.subject}`, draftForm.content && `Brief or current draft: ${draftForm.content}`].filter(Boolean).join('\n')
    if (!brief.trim()) { setDraftMessage('Enter a campaign name or brief before requesting AI content.'); return }
    setGeneratingContent(true); setDraftMessage('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/ai/generate`, {
        method: 'POST', headers: adminHeaders(accessToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({ task: 'campaign', text: brief }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Local AI campaign generation is unavailable.')
      setDraftForm((current) => ({ ...current, content: result.text }))
      setDraftMessage(`Draft generated with local Ollama model ${result.model}. Review it before saving or sending.`)
    } catch (failure) { setDraftMessage(failure.message || 'Local AI campaign generation is unavailable.') }
    finally { setGeneratingContent(false) }
  }

  function editDraft(draft) {
    setEditingDraftId(draft.id)
    setDraftForm({ name: draft.name, subject: draft.subject, content: draft.content, audience_segment: draft.audience_segment, audience_source: draft.audience_source, scheduled_at: draft.scheduled_at ? new Date(draft.scheduled_at).toISOString().slice(0, 16) : '' })
    setDraftMessage('Editing saved draft.')
  }

  async function deleteDraft(draft) {
    if (!window.confirm(`Delete campaign draft “${draft.name}”? This cannot be undone.`)) return
    setDraftBusy(true); setDraftMessage('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/campaign-drafts/${encodeURIComponent(draft.id)}`, { method: 'DELETE', headers: adminHeaders(accessToken) })
      const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Draft could not be deleted.')
      setDrafts((current) => current.filter((item) => item.id !== draft.id))
      if (editingDraftId === draft.id) { setEditingDraftId(''); setDraftForm({ name: '', subject: '', content: '', audience_segment: 'all', audience_source: 'synthetic_demo', scheduled_at: '' }) }
      setDraftMessage('Draft deleted.')
    } catch (error) { setDraftMessage(error.message || 'Draft could not be deleted.') }
    finally { setDraftBusy(false) }
  }

  async function simulateDraft(draft) {
    setDraftBusy(true); setDraftMessage('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/campaign-drafts/${encodeURIComponent(draft.id)}/simulate`, { method: 'POST', headers: adminHeaders(accessToken) })
      const result = await response.json().catch(() => ({})); if (!response.ok) throw new Error(result.detail || 'Simulation failed.')
      setDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, last_simulation: { matched_customers: result.matched_customers, sent: result.sent, simulated_at: result.simulated_at } } : item))
      setDraftMessage(`${result.matched_customers} customers matched · 0 sent · delivery disabled.`)
    } catch (error) { setDraftMessage(error.message || 'Simulation failed.') }
    finally { setDraftBusy(false) }
  }

  async function sendLiveDraft(event) {
    event.preventDefault()
    if (liveConfirmation !== 'SEND') return
    const draft = drafts.find((item) => item.id === liveDraftId)
    if (!draft) return
    setLiveSending(true); setDraftMessage('')
    try {
      const response = await sessionFetch(`${apiUrl}/api/admin/campaign-drafts/${encodeURIComponent(draft.id)}/send`, {
        method: 'POST',
        headers: adminHeaders(accessToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({ confirm_send: true, confirmation_text: 'SEND' }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || 'Campaign could not be sent.')
      setDraftMessage(`Campaign send finished: ${result.accepted} accepted, ${result.failed} failed, ${result.delivery_unknown} need delivery review. Recipient delivery is not confirmed.`)
      setLiveDraftId(''); setLiveConfirmation(''); setRefreshCount((value) => value + 1)
    } catch (failure) { setDraftMessage(failure.message || 'Campaign could not be sent.') }
    finally { setLiveSending(false) }
  }

  const navigation = <>
    <nav className="platform-nav" aria-label="Platform screens"><a href="/overview">Overview</a><a href="/segments">Segments</a><a href="/customers">Customers</a><a className="is-current" href="/campaigns">Campaigns</a><a href="/send-log">Send log</a><a href="/">Upload data</a></nav>
    <div className="admin-session"><span>{accessToken === LOCAL_ADMIN_ACCESS ? 'Local synthetic demo' : 'Demo data unavailable'}</span></div>
  </>

  if (!accessToken) return <DemoUnavailable title="Local demo campaigns unavailable" detail={setupError} />

  return <div className="admin-shell csv-shell">
    <header className="admin-header"><a className="admin-shop-name" href="/">PERSONALISE</a><div className="platform-header-actions">{navigation}</div></header>
    <main className="csv-content campaigns-content">
      <div className="csv-title campaigns-page-title"><div><p className="admin-eyebrow">Marketing automation</p><h1>Campaigns</h1><p>Compose campaigns, review audience eligibility, and simulate safely. Live sending requires explicit backend configuration and confirmation.</p></div>
        <span className={`campaign-mode-pill ${config?.delivery_enabled ? '' : 'is-test'}`}>{config?.delivery_enabled ? 'LIVE DELIVERY CONFIGURED' : 'SIMULATION ONLY · DELIVERY OFF'}</span>
      </div>

      {setupError && <p className="campaign-screen-error" role="alert">{setupError}</p>}
      {setupLoading && <div className="overview-loading" role="status">Loading campaign rules and segments…</div>}
      {config && <>
        <section className="campaign-safety-banner">
          <strong>{config.delivery_enabled ? 'Live delivery is enabled by backend configuration' : 'Campaign simulation is active'}</strong>
          <span>{config.delivery_enabled ? 'Live send requires a workspace audience, recorded email consent, and confirmation. Synthetic audiences are never eligible.' : 'Audience previews and simulation are available. Live sending requires SMTP, CAMPAIGN_TEST_MODE=false, and ALLOW_LIVE_CAMPAIGNS=true.'}</span>
        </section>

        <section className="campaign-target-panel" aria-labelledby="campaign-automation-heading">
          <div className="campaign-target-head"><div><p className="admin-eyebrow">Tenant automation</p><h2 id="campaign-automation-heading">Scheduled campaigns</h2></div></div>
          <p className="campaign-automation-note">Scheduled campaigns remain simulations. Live sending is a separate, manually confirmed draft action.</p>
          <div className="campaign-automation-list">{(config.campaigns || []).map((campaign) => <div className="campaign-automation-row" key={campaign.id}>
            <div><strong>{campaign.name}</strong><span>{campaign.enabled ? 'Simulation schedule listed · no delivery' : 'Draft · delivery disabled'}</span></div>
            <button className="overview-refresh" onClick={() => campaign.enabled && setCampaignEnabled(campaign, false)} disabled={!campaign.enabled || campaignToggleBusy === campaign.id} aria-pressed={Boolean(campaign.enabled)}>{campaignToggleBusy === campaign.id ? 'Saving…' : campaign.enabled ? 'Pause simulation schedule' : 'Draft · delivery off'}</button>
          </div>)}</div>
          {campaignToggleError && <p className="campaign-screen-error" role="alert">{campaignToggleError}</p>}
        </section>

        <section className="campaign-target-panel" aria-labelledby="campaign-target-heading">
          <div className="campaign-target-head"><div><p className="admin-eyebrow">Draft studio</p><h2>Create a campaign draft</h2></div><button className="overview-refresh" type="button" onClick={() => setRefreshCount((value) => value + 1)} disabled={setupLoading}>{setupLoading ? 'Refreshing…' : 'Refresh campaigns'}</button></div>
          <form className="campaign-draft-form" onSubmit={createDraft}>
            {editingDraftId && <p className="campaign-data-note">Editing an existing draft. <button type="button" className="saas-link-button" onClick={() => { setEditingDraftId(''); setDraftForm({ name: '', subject: '', content: '', audience_segment: 'all', audience_source: 'synthetic_demo', scheduled_at: '' }) }}>Cancel edit</button></p>}
            <label>Campaign name<input value={draftForm.name} onChange={(event) => setDraftForm((current) => ({ ...current, name: event.target.value }))} required maxLength={120} /></label>
            <label>Subject<input value={draftForm.subject} onChange={(event) => setDraftForm((current) => ({ ...current, subject: event.target.value }))} required maxLength={200} /></label>
            <label>Data source<select value={draftForm.audience_source} onChange={(event) => setDraftForm((current) => ({ ...current, audience_source: event.target.value, audience_segment: 'all' }))}><option value="synthetic_demo">Synthetic demo customers</option><option value="workspace">Private workspace customers</option></select></label>
            <label>Audience<select value={draftForm.audience_segment} onChange={(event) => setDraftForm((current) => ({ ...current, audience_segment: event.target.value }))}><option value="all">All {draftForm.audience_source === 'synthetic_demo' ? 'demo' : 'workspace'} customers</option>{(draftForm.audience_source === 'synthetic_demo' ? ['high_value', 'regular', 'new', 'inactive', 'at_risk'] : segments.map((segment) => segment.name)).map((name) => <option key={name} value={name}>{name}</option>)}</select></label>
            <label>Simulation schedule (optional)<input type="datetime-local" value={draftForm.scheduled_at} onChange={(event) => setDraftForm((current) => ({ ...current, scheduled_at: event.target.value }))} /></label>
            <label className="campaign-draft-content">Personalized content<textarea value={draftForm.content} onChange={(event) => setDraftForm((current) => ({ ...current, content: event.target.value }))} required maxLength={5000} placeholder="Write the draft content. No message will be delivered." /></label>
            <button className="overview-refresh" type="button" onClick={generateCampaignContent} disabled={generatingContent || draftBusy}>{generatingContent ? 'Generating with local Ollama…' : 'Generate draft with local AI'}</button>
            <button className="campaign-run-button" disabled={draftBusy}>{draftBusy ? 'Working…' : editingDraftId ? 'Update draft' : 'Save draft'}</button>
          </form>
          {draftMessage && <p className="campaign-screen-error" role="status">{draftMessage}</p>}
          {drafts.length > 0 && <div className="campaign-draft-list">{drafts.map((draft) => <article key={draft.id}><div><strong>{draft.name}</strong><span>{draft.audience_source === 'synthetic_demo' ? 'Synthetic demo' : 'Workspace'} · {draft.audience_segment} · {draft.scheduled_at ? `simulation schedule ${new Date(draft.scheduled_at).toLocaleString()}` : 'unscheduled draft'} · {draft.status || 'draft'}</span><p>{draft.subject}</p>{draft.last_simulation && <small>Last simulation: {draft.last_simulation.matched_customers} matched · {draft.last_simulation.sent} sent · {new Date(draft.last_simulation.simulated_at).toLocaleString()}</small>}</div><button className="overview-refresh" disabled={draftBusy || liveSending} onClick={() => editDraft(draft)}>Edit</button><button className="overview-refresh" disabled={draftBusy || liveSending} onClick={() => simulateDraft(draft)}>Simulate audience</button>{config.delivery_enabled && draft.audience_source === 'workspace' && <button className="campaign-confirm-button" disabled={draftBusy || liveSending} onClick={() => { setLiveDraftId(draft.id); setLiveConfirmation('') }}>Send to consented users</button>}<button className="saas-link-button" disabled={draftBusy || liveSending} onClick={() => deleteDraft(draft)}>Delete</button></article>)}</div>}
          {liveDraftId && <form className="campaign-confirm-panel" onSubmit={sendLiveDraft}><div><p className="admin-eyebrow">Confirmed live delivery</p><h3>Send this campaign to eligible workspace users?</h3><p>The backend selects only enabled STREETLANE customer accounts with recorded email marketing consent. Synthetic audiences and previously sent recipients are excluded. Some SMTP failures may need manual review.</p><label>Type SEND to authorize delivery<input value={liveConfirmation} onChange={(event) => setLiveConfirmation(event.target.value)} autoComplete="off" required /></label></div><div className="campaign-confirm-actions"><button type="button" className="campaign-cancel-button" onClick={() => { setLiveDraftId(''); setLiveConfirmation('') }}>Cancel</button><button className="campaign-confirm-button" disabled={liveConfirmation !== 'SEND' || liveSending}>{liveSending ? 'Sending…' : 'Send campaign now'}</button></div></form>}
        </section>

        <section className="campaign-target-panel" aria-labelledby="campaign-target-heading">
          <div className="campaign-target-head"><div><p className="admin-eyebrow">Audience</p><h2 id="campaign-target-heading">Choose a segment or rule</h2></div><button className="overview-refresh" onClick={() => setRefreshCount((value) => value + 1)} disabled={previewLoading}>{previewLoading ? 'Refreshing…' : '↻ Refresh preview'}</button></div>
          <label className="campaign-target-select">Campaign audience
            <select value={selectedTarget} onChange={(event) => setSelectedTarget(event.target.value)}>
              <optgroup label="Customer segments">
                {segments.map((segment) => <option key={segment.name} value={`segment:${segment.name}`}>{segment.name} · {segment.customer_count}</option>)}
                {!segments.length && <option value="segment:No purchases yet" disabled>No segments available</option>}
              </optgroup>
              <optgroup label="Rules">
                {(config.campaigns || []).map((campaign) => <option key={campaign.id} value={`rule:${campaign.id}`}>{campaign.name}</option>)}
              </optgroup>
            </select>
          </label>

          {previewLoading && <div className="campaign-preview-loading" role="status">Finding recipients and building exact email previews…</div>}
          {previewError && <p className="campaign-screen-error" role="alert">{previewError}</p>}
          {preview && <>
            <div className="campaign-recipient-summary"><div><span>Matching recipients</span><strong>{preview.candidate_count}</strong></div><div><span>Not previously sent</span><strong>{preview.eligible_count}</strong></div><div><span>Run limit</span><strong>3 emails</strong></div></div>
            {preview.already_sent_count > 0 && <p className="campaign-dedupe-note">{preview.already_sent_count} matching customer(s) have already received this target and will be skipped.</p>}
            {preview.data_note && <p className="campaign-data-note">{preview.data_note}</p>}
            {preview.candidate_count > preview.previews.length && <p className="campaign-preview-limit-note">Showing {preview.previews.length} of {preview.candidate_count} personalized previews. A test run sends to at most 3 eligible customers.</p>}
            {!preview.candidate_count && !preview.data_note && <p className="campaign-empty-audience">No customers currently match this audience.</p>}
            {preview.previews.length > 0 && <div className="campaign-email-preview-list">{preview.previews.map((email, index) => <CampaignEmailPreview key={`${email.customer_name}-${index}`} email={email} />)}</div>}
            {!preview.previews.length && preview.candidate_count > 0 && <p className="campaign-empty-audience">An email preview is not available for this audience yet.</p>}
          </>}
        </section>

        {confirming && <section className="campaign-confirm-panel" aria-labelledby="campaign-confirm-heading">
          <div><p className="admin-eyebrow">Simulation preview</p><h2 id="campaign-confirm-heading">Simulate this audience?</h2>
            <p>STREETLANE AI will calculate audience eligibility and preview content. No email or SMS will be sent.</p>
          </div>
          <div className="campaign-confirm-actions"><button className="campaign-cancel-button" onClick={() => setConfirming(false)}>Cancel</button><button className="campaign-confirm-button" onClick={confirmSend} disabled={running}>{running ? 'Simulating…' : 'Run simulation'}</button></div>
        </section>}
        {runError && <p className="campaign-screen-error" role="alert">{runError}</p>}
        {runResult && <section className="campaign-run-result" role="status"><strong>Simulation finished · no delivery</strong>
          <span>{runResult.matched_customers ?? 0} matched · 0 sent · open/click metrics unavailable for simulations</span>
        </section>}
        <div className="campaign-send-action"><p>Review the personalized content and matched audience. This action only simulates campaign eligibility.</p>
          <button className="campaign-confirm-button" onClick={() => { setConfirming(true); setRunError(''); setRunResult(null) }} disabled={!preview || !preview.eligible_count || previewLoading}>Simulate campaign</button>
        </div>
      </>}
      <footer className="csv-footer">Campaign previews use the same personalized recommendations as the customer profile.</footer>
    </main>
  </div>
}
