export default function DemoUnavailable({ title = 'Local demo data unavailable', detail = '' }) {
  return <section className="saas-card saas-empty" role="status">
    <p className="saas-eyebrow">Public local demo</p>
    <h1>{title}</h1>
    <p>{detail || 'Start STREETLANE AI with the local JSON demo configuration to use synthetic data. Private tenant data is not available in public mode.'}</p>
    <a className="saas-secondary-link" href="/">Open public product discovery</a>
  </section>
}
