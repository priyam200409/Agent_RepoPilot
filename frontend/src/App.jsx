import { useEffect, useState } from 'react'

import './App.css'

const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/+$/, '')

const navigation = [

  { label: 'Overview', icon: '◫' },

  { label: 'Repository Analysis', icon: '⌘' },

  { label: 'Evaluations', icon: '◎' },

]

const stepLabels = {
  load_repository: 'Load repository',
  plan_analysis: 'Inspect structure and plan checks',
  python_metrics: 'Parse Python structure',
  hygiene: 'Check repository hygiene',
  readme: 'Inspect root README',
  test_content: 'Check for nonempty test files',
  engineering_review: 'Engineering review',
  recruiter_review: 'Recruiter review',
  calculate_scores: 'Calculate scores',
  build_recommendations: 'Prioritize recommendations',
  build_analysis_report: 'Validate report',
}

const skipLabels = {
  generated: 'Generated files and excluded folders',
  sensitive: 'Potentially sensitive filenames',
  oversized: 'Above the file size limit',
  unsupported: 'Unsupported file type',
  symlink: 'Symbolic links',
  invalid: 'Invalid path or metadata',
  budget: 'Total content limit reached',
}

function InspectionScope({ scope }) {
  if (!scope) return null
  const reasons = Object.entries(scope.skipped)
  const total = reasons.reduce((sum, [, count]) => sum + count, scope.inspected)
  return (
    <details className="agent-trace">
      <summary>Files inspected · {scope.inspected} of {total}</summary>
      <p>Scores reflect the inspected snapshot. Repository code and tests were not run.</p>
      {reasons.length > 0 && (
        <ul>
          {reasons.map(([reason, count]) => (
            <li key={reason}>
              <span>{skipLabels[reason] ?? reason}</span>
              <span className="skipped">{count} skipped</span>
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}

function AgentTrace({ events }) {
  if (!Array.isArray(events) || !events.length) return null
  const skipped = events.filter(event => event.status === 'skipped').length
  return (
    <details className="agent-trace">
      <summary>Analysis trace · {events.length - skipped} completed · {skipped} skipped</summary>
      <ol>
        {events.map(({ step, status, duration_ms, reason }) => (
          <li key={step}>
            <span>{stepLabels[step] ?? step}</span>
            <span className={status}>
              {status === 'skipped' ? `Skipped · ${reason}` : `Completed · ${duration_ms} ms`}
            </span>
          </li>
        ))}
      </ol>
    </details>
  )
}

function Icon({ children }) {

  return <span className="nav-icon" aria-hidden="true">{children}</span>

}

function ScoreDetails({ report }) {
  const metrics = report.evidence?.find(item => item.metric === 'python_ast')?.value
  const groups = [
    ['Engineering', report.engineering_scores],
    ['Recruiter readiness', report.recruiter_scores],
    ['Testing practices', report.testing_scores],
    ['Security hygiene', report.security_scores],
  ]
  return (
    <section className="section-block report-meta">
      <div className="section-kicker">HOW YOUR SCORES WORK</div>
      <p className="score-note">
        Overall is the rounded average of engineering and recruiter readiness.
        Testing and hygiene are separate checklists. They measure visible signals,
        not test coverage or a guarantee of security.
      </p>
      {groups.map(([name, scores]) => scores?.components && (
        <details className="agent-trace" key={name}>
          <summary>{name} · {scores.overall}/100</summary>
          <ul>
            {Object.entries(scores.components).map(([key, item]) => (
              <li key={key}>
                <span className={item.score ? 'completed' : 'skipped'}>
                  {key.replaceAll('_', ' ')}
                </span>
                <span>{item.rationale}</span>
              </li>
            ))}
          </ul>
        </details>
      ))}
      {metrics && (
        <details className="agent-trace">
          <summary>Python structure · {metrics.unavailable ? 'Unavailable' : metrics.parsed + ' parsed'}</summary>
          <p className="score-note">
            {metrics.unavailable
              ? 'The parser could not finish. No code metrics were inferred.'
              : `${metrics.unparsed} unparsed · Functions: ${metrics.functions} · ${metrics.over_50_lines} over 50 lines · ${metrics.bare_except} bare except clauses`}
          </p>
        </details>
      )}
    </section>
  )
}

function ScoreCard({ label, score, description }) {

  const available = typeof score === 'number'

  return (

    <article className="score-card">

      <div className="score-card-top">

        <span>{label}</span>

        <span className="score-dot" />

      </div>

      <div className="score-value">

        {available ? score : '—'}

        {available && <small>/100</small>}

      </div>

      <p>{description}</p>

      <div className="score-track">

        <div

          className="score-progress"

          style={{ width: `${available ? Math.min(100, Math.max(0, score)) : 0}%` }}

        />

      </div>

    </article>

  )

}

function evidenceText(value) {
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (value && typeof value === 'object') {
    return Object.entries(value).map(([key, item]) =>
      key.replaceAll('_', ' ') + ' — ' + evidenceText(item)
    ).join(' · ')
  }
  return String(value)
}

function FindingCard({ finding }) {

  return (

    <article className="finding-card" id={`finding-${finding.id}`} tabIndex={-1}>

      <div className="finding-heading">

        <span className={`severity severity-${finding.severity}`}>

          {finding.severity}

        </span>

        <span className="finding-category">{finding.category.replaceAll('_', ' ')} · {finding.id}</span>

      </div>

      <h3>{finding.title}</h3>

      <p>{finding.explanation}</p>

      {finding.evidence?.length > 0 && (

        <div className="evidence-box">

          <span className="evidence-label">EVIDENCE</span>

          {finding.evidence.map((item, index) => (

            <div className="evidence-item" key={`${item.category}-${item.metric}-${index}`}>

              <code>{item.metric.replaceAll('_', ' ')}</code>
              <span>{evidenceText(item.value)}</span>
            </div>

          ))}

        </div>

      )}

      <div className="finding-fix">

        <span>Suggested fix</span>

        <p>{finding.recommendation}</p>

      </div>

    </article>

  )

}

function Evaluations() {
  const [result, setResult] = useState(null)
  const [attempt, retry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 10000)
    let active = true
    async function load() {
      try {
        const response = await fetch(`${API_URL}/api/evaluations`, { signal: controller.signal })
        const data = await response.json()
        if (!response.ok || !Array.isArray(data?.cases) || !data.cases.length ||
            data.cases.length !== data.total ||
            !data.cases.every(c => typeof c?.name === 'string' && ['pass', 'fail', 'error'].includes(c.status)) ||
            data.passed !== data.cases.filter(c => c.status === 'pass').length) {
          throw new Error()
        }
        if (active) setResult(data)
      } catch {
        if (active) setResult(false)
      } finally {
        clearTimeout(timer)
      }
    }
    load()
    return () => {
      active = false
      clearTimeout(timer)
      controller.abort()
    }
  }, [attempt])

  return (
    <section className="section-block checks" aria-live="polite">
      <div className="section-kicker">OFFLINE EVALUATIONS</div>
      <h1>Agent checks</h1>
      <p>Fixed examples test this build’s rules and scoring. These checks do not measure live AI accuracy or assess your repository.</p>
      {result === null && <p role="status">Loading results…</p>}
      {result === false && (
        <p role="alert">Results unavailable. <button onClick={() => { setResult(null); retry(attempt + 1) }}>Retry</button></p>
      )}
      {result && <>
        <h2>{result.passed} of {result.total} checks passed</h2>
        <progress value={result.passed} max={result.total} aria-label="Passed checks" />
        <ul>{result.cases.map(item => (
          <li key={item.name}>
            <span>{item.name}</span>
            <strong data-status={item.status}>{item.status}</strong>
          </li>
        ))}</ul>
      </>}
    </section>
  )
}

function downloadReport(report) {
  const file = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(file)
  link.download = 'repopilot-report.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10000)
}

function ReviewUsage({ usage }) {
  if (!usage || !Object.keys(usage).length) return null
  return <details className="usage">
    <summary>AI usage by reviewer</summary>
    {Object.entries(usage).map(([role, stats]) => (
      <p key={role}><b>{role}</b> · {stats.evidence_items} facts · attempts {stats.attempts} ·
        input tokens {stats.prompt_tokens ?? 'unknown'} · output tokens {stats.completion_tokens ?? 'unknown'}</p>
    ))}
  </details>
}

function App() {

  const [repositoryUrl, setRepositoryUrl] = useState('')

  const [report, setReport] = useState(null)

  const [error, setError] = useState('')

  const [loading, setLoading] = useState(false)

  const [activeNav, setActiveNav] = useState('Overview')
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem('repopilot-theme') === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem('repopilot-theme', theme)
    } catch {
      // Theme still works for the current session if storage is unavailable.
    }
  }, [theme])

  async function analyzeRepository(event) {

    event.preventDefault()

    setError('')

    setReport(null)

    if (loading) return
    setLoading(true)
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 180000)

    try {

      const response = await fetch(`${API_URL}/api/analyze`, {

        method: 'POST',
        signal: controller.signal,

        headers: { 'Content-Type': 'application/json' },

        body: JSON.stringify({ repository_url: repositoryUrl.trim() }),

      })

      const data = await response.json().catch(() => ({}))

      if (!response.ok) {

        const detail = data?.detail

        throw new Error(

          typeof detail === 'string'

            ? detail

            : 'Unable to analyze this repository. Check the URL and backend.',

        )

      }

      if (

        !data ||

        typeof data !== 'object' ||

        typeof data.overall_score !== 'number' ||

        !data.engineering_scores ||

        !data.recruiter_scores ||
        !Array.isArray(data.engineering_review?.findings) ||
        !Array.isArray(data.recruiter_review?.findings) ||
        !Array.isArray(data.recommendations) ||
        typeof data.repository_url !== 'string' ||
        !/^https?:\/\/(?:www\.)?github\.com\/[\w.-]+\/[\w.-]+$/i.test(data.repository_url)

      ) {

        throw new Error('The API returned a report in an unexpected format.')

      }

      setReport(data)
      requestAnimationFrame(() => document.getElementById('review-results')?.focus())

    } catch (err) {

      setError(

        controller.signal.aborted
          ? 'The browser stopped waiting after three minutes. The server may still be working.'
          : err instanceof TypeError

          ? 'Could not connect to the RepoPilot API. Make sure the backend is running and CORS permits this frontend.'

          : err.message || 'An unexpected error occurred.',

      )

    } finally {

      clearTimeout(timer)
      setLoading(false)

    }

  }

  const engineeringScore = report?.engineering_scores?.overall

  const recruiterScore = report?.recruiter_scores?.overall

  const findings = report

    ? [

        ...(report.engineering_review?.findings || []),

        ...(report.recruiter_review?.findings || []),

      ]

    : []

  const recommendations = report?.recommendations || []

  return (

    <div className="app-shell">

      <aside className="sidebar">

        <a className="brand" href="#" onClick={() => setActiveNav('Overview')}>

          <img className="brand-logo" src="/repopilot-logo.png" alt="RepoPilot logo" />

          <span>

            <strong>RepoPilot</strong>

            <small>REPOSITORY INTELLIGENCE</small>

          </span>

        </a>

        <div className="sidebar-label">WORKSPACE</div>

        <nav className="sidebar-nav" aria-label="Main navigation">

          {navigation.map((item) => (

            <button

              key={item.label}

              className={`nav-item ${activeNav === item.label ? 'active' : ''}`}

              onClick={() => {

                setActiveNav(item.label)
                if (item.label !== 'Repository Analysis') window.scrollTo(0, 0)

                if (item.label === 'Repository Analysis') {

                  requestAnimationFrame(() => document.getElementById('repository-form')?.scrollIntoView({

                    behavior: 'smooth',

                    block: 'center',

                  }))

                }

              }}

              type="button"

            >

              <Icon>{item.icon}</Icon>

              {item.label}

              {item.label === 'Repository Analysis' && (

                <span className="nav-arrow">↗</span>

              )}

            </button>

          ))}

        </nav>

        <div className="sidebar-bottom">

          <div className="security-note">

            <span className="security-symbol">◇</span>

            <strong>Built for safe analysis</strong>

            <p>Repository content is treated as untrusted input.</p>

          </div>

          <div className="profile-row">

            <div className="profile-avatar">RP</div>

            <div>

              <strong>RepoPilot</strong>

              <small>AI repository reviewer</small>

            </div>

            <span className="online-dot" title="Interface loaded" />

          </div>

        </div>

      </aside>

      <main className="main-content">

        <header className="topbar">

          <div className="breadcrumb">

            Workspace <span>/</span> <strong>{activeNav}</strong>

          </div>

          <div className="topbar-right">

            <button
              className="theme-toggle"
              type="button"
              onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')}
              aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
              title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
            >
              <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
              <span>{theme === 'dark' ? 'Light mode' : 'Dark mode'}</span>
            </button>

            <span className="status-pill">

              <span className="online-dot" />

              Analysis workspace

            </span>

            <a

              className="github-link"

              href="https://github.com/priyam200409/Agent_RepoPilot"

              target="_blank"

              rel="noreferrer"

            >

              GitHub ↗

            </a>

          </div>

        </header>

        <div className="page-content">

          {activeNav === 'Evaluations' ? <Evaluations /> : <>
          <section className="welcome-section">

            <div>

              <div className="eyebrow">

                <span className="eyebrow-line" />

                AI-POWERED REPOSITORY REVIEW

              </div>

              <h1>Build better repositories.</h1>

              <p className="welcome-copy">

                Get an engineering review and recruiter-readiness assessment

                backed by repository evidence.

              </p>

            </div>

            <div className="hero-badge">

              <span className="hero-badge-icon">✳</span>

              <div>

                <strong>Evidence first</strong>

                <small>Scores are validated</small>

              </div>

            </div>

          </section>

          <section className="analyzer-panel" id="repository-form">

            <div className="panel-heading">

              <div className="panel-icon">⌘</div>

              <div>

                <h2>Analyze a repository</h2>

                <p>Enter the URL of a public GitHub repository.</p>

              </div>

            </div>

            <form className="repository-form" onSubmit={analyzeRepository}>

              <label htmlFor="repository-url">GITHUB REPOSITORY URL</label>

              <div className="input-row">

                <span className="input-github-icon">⌘</span>

                <input

                  id="repository-url"

                  type="url"
                  maxLength={512}

                  placeholder="https://github.com/owner/repository"

                  value={repositoryUrl}

                  onChange={(event) => {
                    setRepositoryUrl(event.target.value)
                    setReport(null)
                    setError('')
                  }}

                  required

                  disabled={loading}

                />

                <button

                  className="analyze-button"

                  type="submit"

                  disabled={loading}

                >

                  {loading ? (

                    <>

                      <span className="spinner" />

                      Analyzing...

                    </>

                  ) : (

                    <>Analyze repository <span>→</span></>

                  )}

                </button>

              </div>

              <div className="form-hint">

                <span>ⓘ</span>

                Public repositories up to 200 files. Groq receives selected facts. Repository code is never executed.

              </div>

            </form>

            {error && (

              <div className="error-message" role="alert">

                <strong>Analysis failed</strong>

                <p>{error}</p>

              </div>

            )}

            {loading && (

              <div className="loading-message" role="status">

                <span className="spinner" />

                <div>

                  <strong>Reviewing your repository</strong>

                  <p>Collecting repository evidence and validating the report.</p>

                </div>

              </div>

            )}

          </section>

          <section className="section-block">

            <div className="section-heading">

              <div>

                <div className="section-kicker">YOUR RESULTS</div>

                <h2 id="review-results" tabIndex={-1}>Repository overview</h2>

              </div>

              <span className={`result-tag ${report ? 'complete' : ''}`}>

                <span className="online-dot" />

                {report ? 'Analysis complete' : loading ? 'Analyzing' : error ? 'Analysis failed' : 'Awaiting analysis'}

              </span>

            </div>

            <div className="score-grid">

              <ScoreCard

                label="Overall score"

                score={report?.overall_score}

                description="Average of engineering and recruiter scores"

              />

              <ScoreCard

                label="Engineering"

                score={engineeringScore}

                description="Engineering signals"

              />

              <ScoreCard

                label="Recruiter readiness"

                score={recruiterScore}

                description="Portfolio presentation"

              />

              <ScoreCard

                label="Security hygiene"

                score={report?.security_scores?.overall}

                description="Static indicators"
              />
              <ScoreCard
                label="Testing"
                score={report?.testing_scores?.overall}
                description="Visible practices"

              />

            </div>

          </section>

          {report && (

            <>

              <section className="section-block report-meta">

                <div className="section-heading">

                  <div>

                    <div className="section-kicker">ANALYZED REPOSITORY</div>

                    <h2>{report.repository_name}</h2>

                  </div>

                  <a

                    href={report.repository_url}

                    target="_blank"

                    rel="noreferrer"

                    className="external-link"

                  >

                    View repository ↗

                  </a>

                </div>

                <p className="repository-url">{report.repository_url}</p>
                <div className="export-row">
                  <p>Scores reflect static signals. Tests were not run and security was not verified.</p>
                  <button type="button" onClick={() => downloadReport(report)}>Download JSON ↓</button>
                </div>
                <InspectionScope scope={report.inspection_scope} />
                <ReviewUsage usage={report.review_usage} />
                <AgentTrace events={report.agent_trace} />

              </section>
              <ScoreDetails report={report} />

              <section className="section-block">

                <div className="section-heading">

                  <div>

                    <div className="section-kicker">BOTH REVIEWS</div>

                    <h2>Key findings <span className="count-badge">{findings.length}</span></h2>

                  </div>

                </div>

                {findings.length ? (

                  <div className="findings-grid">

                    {findings.map((finding) => (

                      <FindingCard key={finding.id} finding={finding} />

                    ))}

                  </div>

                ) : (

                  <div className="empty-state">

                    <span>✓</span>

                    <h3>No findings reported</h3>

                    <p>No findings were retained after validation. Check the inspection scope and skipped files.</p>

                  </div>

                )}

              </section>

              <section className="section-block">

                <div className="section-heading">

                  <div>

                    <div className="section-kicker">NEXT STEPS</div>

                    <h2>Prioritized recommendations</h2>

                  </div>

                  <span className="count-badge">{recommendations.length}</span>

                </div>

                {recommendations.length ? (

                  <div className="recommendation-list">

                    {recommendations.map((item, index) => (

                      <article className="recommendation-card" key={item.id}>

                        <span className="recommendation-number">

                          {String(index + 1).padStart(2, '0')}

                        </span>

                        <div className="recommendation-content">

                          <div className="recommendation-top">

                            <span className={`priority priority-${item.priority}`}>

                              {item.priority} priority

                            </span>

                          </div>

                          <h3>{item.title}</h3>

                          <p>{item.action}</p>

                          <div className="source-links">
                            {item.finding_ids.map(id => (
                              <a key={id} href={`#finding-${id}`}>Evidence · {id}</a>
                            ))}
                          </div>

                        </div>

                      </article>

                    ))}

                  </div>

                ) : (

                  <div className="empty-state">

                    <h3>No recommendations returned</h3>

                    <p>The report contains no prioritized actions.</p>

                  </div>

                )}

              </section>

              <section className="section-block">

                <div className="section-heading">

                  <div>

                    <div className="section-kicker">REVIEW SUMMARIES</div>

                    <h2>Snapshot summary</h2>

                  </div>

                </div>

                <div className="summary-grid">

                  <article className="summary-card">

                    <h3>Engineering reviewer</h3>

                    <p>{report.engineering_review?.summary}</p>

                  </article>

                  <article className="summary-card">

                    <h3>Recruiter reviewer</h3>

                    <p>{report.recruiter_review?.summary}</p>

                  </article>

                </div>

              </section>

            </>

          )}

          {!report && !loading && !error && (

            <section className="empty-dashboard">

              <div className="empty-illustration">

                <div className="illustration-window">

                  <span />

                  <span />

                  <span />

                  <div className="illustration-code">

                    <i />

                    <i />

                    <i />

                    <i />

                  </div>

                  <div className="illustration-check">✓</div>

                </div>

              </div>

              <h2>Your next review starts here</h2>

              <p>

                Analyze a repository to see validated scores, findings,

                evidence, and actionable improvements.

              </p>

            </section>

          )}

          </>}
          <footer className="page-footer">

            <span>RepoPilot <span className="footer-separator">/</span> AI Repository Intelligence</span>

            <span>Evidence-based reviews, not guesswork.</span>

          </footer>

        </div>

      </main>

    </div>

  )

}

export default App
