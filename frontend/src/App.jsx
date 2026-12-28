import { valid } from './scan.js'
import { useEffect, useRef, useState } from 'react'
import {
  Activity,
  ArrowUpFromLine,
  BookOpen,
  Check,
  ChevronDown,
  Clock3,
  Code2,
  Download,
  FlaskConical,
  FolderGit2,
  GitBranch,
  History,
  LoaderCircle,
  Moon,
  Play,
  ScanLine,
  ShieldCheck,
  Sun,
  Trash2,
  X,
} from 'lucide-react'
import { demo, scan, slug } from './scan'
import './App.css'

const api =
  import.meta.env.VITE_API_URL === '/'
    ? location.origin
    : (
        import.meta.env.VITE_API_URL ||
        (import.meta.env.MODE !== 'browser' &&
        ['localhost', '127.0.0.1'].includes(location.hostname)
          ? 'http://localhost:8000'
          : '')
      ).replace(/\/$/, '')
const labels = {
  engineering: 'Engineering',
  recruiter: 'Recruiter readiness',
  testing: 'Testing',
  security: 'Security hygiene',
}
const icons = [Code2, BookOpen, FlaskConical, ShieldCheck]
function Brand() {
  return (
    <span className="brand">
      <svg viewBox="0 0 40 40" width="37" height="37" aria-hidden="true">
        <path d="M2 19 37 3 23 38 17 24Z" fill="#6856f5" />
        <path d="M37 3 17 24l-2 11 8-9z" fill="#3128aa" />
        <path d="M37 3 11 21l6 3z" fill="#b9d7ff" />
      </svg>
      RepoPilot
    </span>
  )
}
function Art() {
  return (
    <svg className="art" viewBox="0 0 620 285" aria-hidden="true">
      <defs>
        <linearGradient id="tile" x1="0" y1="1" x2="1" y2="0">
          <stop stopColor="#5130de" />
          <stop offset="1" stopColor="#9cbaff" />
        </linearGradient>
        <linearGradient id="face">
          <stop stopColor="#2a1c94" />
          <stop offset=".5" stopColor="#7665fc" />
          <stop offset="1" stopColor="#312a9f" />
        </linearGradient>
        <pattern id="grid" width="68" height="34" patternUnits="userSpaceOnUse">
          <path
            d="M0 17 34 0 68 17 34 34Z"
            stroke="#949cff"
            strokeWidth=".7"
            opacity=".28"
            fill="none"
          />
        </pattern>
      </defs>
      <rect width="620" height="285" fill="url(#grid)" />
      {[0, 1, 2].map((i) => (
        <g
          key={i}
          transform={'translate(386 ' + (185 - i * 42) + ')'}
          opacity={0.48 + i * 0.26}
        >
          <path
            d="M-114 0v13q0 6 8 10l94 47q12 6 24 0l94-47q8-4 8-10V0"
            fill="url(#face)"
            stroke="#9caaff"
          />
          <path
            d="M-106 -8 -12 -55Q0 -61 12 -55L106 -8Q122 0 106 8L12 55Q0 61 -12 55L-106 8Q-122 0 -106 -8"
            fill="url(#tile)"
            stroke="#c4caff"
            strokeWidth="2"
          />
          {[0, 1, 2].map((j) => (
            <circle
              key={j}
              cx={65 + j * 10}
              cy={35 - j * 5}
              r="2"
              fill="white"
            />
          ))}
        </g>
      ))}
      <g
        transform="translate(385 100) scale(1 .54) rotate(-45)"
        fill="none"
        stroke="white"
        strokeWidth="9"
      >
        <path d="M-25 -33V35C-25 4 25 15 25 -32" />
        {[
          [-25, -38],
          [-25, 39],
          [25, -38],
        ].map(([x, y]) => (
          <circle key={x + '-' + y} cx={x} cy={y} r="11" fill="#7766ee" />
        ))}
      </g>
      {[
        [204, 102],
        [544, 68],
        [510, 221],
        [238, 221],
        [136, 170],
      ].map(([x, y], i) => (
        <g key={x} transform={'translate(' + x + ' ' + y + ')'}>
          <path
            d={i % 2 ? 'M0 0l-68 34' : 'M0 0l68 34'}
            stroke="#abb5ff"
            opacity=".7"
          />
          <circle r="10" fill="#938cff" opacity=".25" />
          <circle r="4" fill="#bcdfff" />
        </g>
      ))}
    </svg>
  )
}
function exportFile(r) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' }),
  )
  a.download = 'repopilot-report.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
}
function Report({ r }) {
  const [tab, setTab] = useState('Actions'),
    [filter, setFilter] = useState('All')
  const full = !!r.engineering_review,
    scope = r.inspection_scope,
    repo = slug(r.repository_url)
  const findings = full
    ? [...r.engineering_review.findings, ...r.recruiter_review.findings]
    : []
  const actions = r.recommendations.filter(
    (a) => filter === 'All' || a.priority === filter,
  )
  return (
    <section aria-label="Report">
      <div className="row reportTitle">
        <div>
          <div className="line">
            <FolderGit2 />
            <h2>{repo}</h2>
            <small>
              {r.imported
                ? 'Imported'
                : r.mode === 'sample'
                  ? 'Sample report'
                  : full
                    ? 'Full review'
                    : 'Quick scan'}
            </small>
          </div>
          <p>
            {scope.inspected} {full ? 'files inspected' : 'eligible file paths'}{' '}
            ·{' '}
            {Object.values(scope.skipped || {}).reduce(
              (a, b) => a + Number(b),
              0,
            )}{' '}
            skipped{' '}
            {Number.isInteger(r.test_candidates) && (
              <>· {r.test_candidates} possible test {r.test_candidates === 1 ? 'file' : 'files'}</>
            )}{' '}
            {r.tree && <>· Tree {String(r.tree).slice(0, 8)}</>}
            {r.limitations?.map((note, i) => (
              <span key={i}>
                <br />
                Partial scan · {note}
              </span>
            ))}
          </p>
        </div>
        <button onClick={() => exportFile(r)}>
          <Download />
          Export JSON
        </button>
      </div>
      <div className="scores">
        <div className="total">
          <div className="dial" style={{ '--score': r.overall_score + '%' }}>
            <strong>{r.overall_score}</strong>
          </div>
          <div>
            Overall score<p>Out of 100</p>
          </div>
        </div>
        {Object.entries(labels).map(([key, label], i) => {
          const I = icons[i],
            s = r[key + '_scores'].overall
          return (
            <button
              key={key}
              onClick={() => setTab('Scores')}
              className="metric"
              style={{
                '--color': ['#7560ed', '#2184ed', '#da8725', '#0baf90'][i],
              }}
            >
              <span>
                <I />
                {label}
              </span>
              <strong>
                {s}
                <em> / 100</em>
              </strong>
              <progress value={s} max="100" />
            </button>
          )
        })}
      </div>
      <div className="tabs">
        {[
          'Actions',
          'Scores',
          'Evidence',
          ...(full ? ['Reviewers', 'Trace'] : []),
        ].map((t) => (
          <button key={t} aria-pressed={t === tab} onClick={() => setTab(t)}>
            {t}
            {t === 'Actions' && <small>{r.recommendations.length}</small>}
          </button>
        ))}
      </div>
      {tab === 'Actions' && (
        <>
          <div className="row">
            <h3>Suggested improvements</h3>
            <label className="select">
              <select
                aria-label="Filter by priority"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                {['All', 'high', 'medium', 'low'].map((x) => (
                  <option key={x} value={x}>
                    {x === 'All' ? 'All priorities' : x + ' priority'}
                  </option>
                ))}
              </select>
              <ChevronDown />
            </label>
          </div>
          {!actions.length && (
            <p>{r.recommendations.length ? 'No matching actions.' : 'No actions were generated. Review the evidence and skipped files.'}</p>
          )}
          {actions.map((a, i) => (
            <article key={i}>
              <small className={String(a.priority)}>{String(a.priority)}</small>
              <div>
                <b>{String(a.title)}</b>
                <p>{String(a.action)}</p>
                <details>
                  <summary>Why this matters</summary>
                  <p>{String(a.rationale)}</p>
                  {a.finding_ids.map((id) => (
                    <div key={String(id)}>
                      <b>{String(id)}</b>
                      <pre>
                        {JSON.stringify(
                          findings.find((f) => f.id === id)?.evidence,
                          null,
                          2,
                        )}
                      </pre>
                    </div>
                  ))}
                </details>
              </div>
            </article>
          ))}
        </>
      )}
      {tab === 'Scores' && (
        <>
          <p>
            Overall averages engineering and recruiter readiness, rounded to the
            nearest integer. Testing and security are separate indicators.{' '}
            {full
              ? 'Full review uses inspected content. Quick scan uses separate testing and security checklists, so compare those scores within the same mode.'
              : r.rubric === 'weighted-v2'
                ? 'Weighted estimates use file paths, README headings and CI command markers. Full reviews inspect more content and can differ.'
                : 'Each matched signal adds 25 points per category. Only paths and root README headings are checked.'}{' '}
            Scores cannot establish coverage, security or code quality.
          </p>
          {Object.entries(labels).map(([k, l]) => (
            <div className="box" key={k}>
              <h3>{l}</h3>
              {Object.entries(r[k + '_scores'].components).map(([n, c]) => (
                <div className="pair" key={n}>
                  <b>
                    {n.replaceAll('_', ' ')} · {String(c.score)} pts
                  </b>
                  <span>{String(c.rationale)}</span>
                </div>
              ))}
            </div>
          ))}
        </>
      )}
      {tab === 'Evidence' && (
        <div className="box">
          <h3>Skipped files</h3>
          <p>
            {Object.entries(scope.skipped || {})
              .map(([k, v]) => k + ' · ' + String(v))
              .join(' / ') || 'None'}
          </p>
          <h3>Observed signals</h3>
          {r.evidence.map((e, i) => (
            <div key={i} className="pair">
              <b>{String(e.metric).replaceAll('_', ' ')}</b>
              <code>{JSON.stringify(e.value)}</code>
            </div>
          ))}
        </div>
      )}
      {tab === 'Reviewers' &&
        ['engineering', 'recruiter'].map((k) => (
          <div key={k} className="box">
            <h3>{labels[k]}</h3>
            <p>{String(r[k + '_review'].summary)}</p>
            {r[k + '_review'].findings.length === 0 && (
              <p>No findings retained for this reviewer after evidence checks.</p>
            )}
            {r[k + '_review'].findings.map((f, i) => (
              <details key={i}>
                <summary>
                  {String(f.id)} · {String(f.title)}
                </summary>
                <p>{String(f.explanation)}</p>
                <p>{String(f.recommendation)}</p>
                <pre>{JSON.stringify(f.evidence, null, 2)}</pre>
              </details>
            ))}
          </div>
        ))}
      {tab === 'Trace' && (
        <div className="box">
          {r.agent_trace.map((e, i) => (
            <div className="pair" key={i}>
              <b>{String(e.step).replaceAll('_', ' ')}</b>
              <span>
                {String(e.status)} · {(Number(e.duration_ms) / 1000).toFixed(2)}{' '}
                s {String(e.reason || '')}
              </span>
            </div>
          ))}
          <h3>Reviewer usage</h3>
          <pre>{JSON.stringify(r.review_usage, null, 2)}</pre>
        </div>
      )}
    </section>
  )
}
function App() {
  const [page, go] = useState('Analyze'),
    [dark, theme] = useState(false),
    [url, edit] = useState(''),
    [report, show] = useState(demo),
    [history, save] = useState([]),
    [error, warn] = useState(''),
    [stage, progress] = useState(''),
    [mode, setMode] = useState('Quick scan'),
    [requiresCode, setRequiresCode] = useState(false),
    [fullAvailable, setFullAvailable] = useState(false),
    [checks, update] = useState(null)
  const access = useRef(),
    file = useRef(),
    active = useRef()
  useEffect(() => {
    if (!api) return
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), 15000)
    fetch(api + '/api/capabilities', {
      signal: controller.signal,
      cache: 'no-store',
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!controller.signal.aborted) {
          setRequiresCode(data?.requires_code === true)
          setFullAvailable(data?.full_review === true)
        }
      })
      .catch(() => {}) // Browser scans remain available during API outages.
      .finally(() => clearTimeout(timeout))
    return () => {
      clearTimeout(timeout)
      controller.abort()
    }
  }, [])
  function open(r) {
    show(r)
    go('Analyze')
    warn('')
    edit(r.mode === 'sample' ? '' : r.repository_url)
  }
  function record(r) {
    save((prev) => [r, ...prev].slice(0, 10))
    open(r)
  }
  function stop() {
    active.current?.abort()
    active.current = null
    progress('')
  }
  async function run(e, quick = false) {
    const selected = quick ? 'Quick scan' : mode
    e.preventDefault()
    if (active.current) return
    warn('')
    const controller = new AbortController()
    active.current = controller
    const timer = setTimeout(
      () => controller.abort(),
      selected === 'Quick scan' ? 45000 : 180000,
    )
    try {
      show(null)
      const name = slug(url)
      let r
      if (selected === 'Quick scan')
        r = await scan(name, controller.signal, progress)
      else {
        const code = requiresCode ? access.current?.value.trim() : ''
        if (requiresCode && !code)
          throw Error('Enter your review access code or choose Quick scan.')
        if (access.current) access.current.value = ''
        progress('Loading files and checking reviewer evidence')
        const res = await fetch(api + '/api/analyze', {
          method: 'POST',
          signal: controller.signal,
          redirect: 'error',
          headers: {
            'Content-Type': 'application/json',
            ...(code ? { Authorization: 'Bearer ' + code } : {}),
          },
          body: JSON.stringify({
            repository_url: 'https://github.com/' + name,
          }),
        })
        const data = await res.json()
        if (!res.ok)
          throw Error(
            typeof data.detail === 'string'
              ? data.detail
              : 'Review failed. Check the repository URL.',
          )
        r = valid(data)
      }
      if (active.current === controller) record(r)
    } catch (err) {
      if (active.current === controller)
        warn(
          controller.signal.aborted
            ? 'Request timed out. The server may still be working.'
            : err instanceof TypeError
              ? 'Unable to reach the service. Check connectivity or import a report.'
              : err.message || 'Invalid report.',
        )
    } finally {
      clearTimeout(timer)
      if (active.current === controller) stop()
    }
  }
  async function read(e) {
    const f = e.target.files[0]
    e.target.value = ''
    if (!f) return
    try {
      if (f.size > 3000000) throw Error()
      const r = valid(JSON.parse(await f.text()))
      if (
        r.engineering_review &&
        (!Array.isArray(r.engineering_review.findings) ||
          !Array.isArray(r.recruiter_review?.findings))
      )
        throw Error()
      record({ ...r, imported: true })
    } catch {
      go('Analyze')
      warn(
        'Choose a complete RepoPilot JSON export under 3 MB with valid score totals.',
      )
    }
  }
  async function evaluate() {
    update('loading')
    try {
      if (api) {
        const res = await fetch(api + '/api/evaluations', {
          signal: AbortSignal.timeout(15000),
        })
        if (!res.ok) throw Error()
        update((await res.json()).cases)
      } else {
        const r = demo()
        let rejected = false
        try {
          slug('https://github.com.example.org/a/b')
        } catch {
          rejected = true
        }
        update(
          [
            ['Lookalike hostname rejected', rejected],
            [
              'Git suffix removed',
              slug('https://github.com/a/b.git') === 'a/b',
            ],
            ['Sample engineering score', r.engineering_scores.overall === 100],
            ['Sample test signals', r.testing_scores.overall === 75],
            [
              'Export round trip',
              valid(JSON.parse(JSON.stringify(r))).overall_score === 93,
            ],
          ].map(([name, v]) => ({ name, status: v ? 'pass' : 'fail' })),
        )
      }
    } catch {
      update('error')
    }
  }
  return (
    <div className={dark ? 'app dark' : 'app'}>
      <header>
        <div className="wrap row">
          <Brand />
          <nav>
            {[
              ['Analyze', ScanLine],
              ['History', History],
              ['Evaluations', Activity],
            ].map(([n, I]) => (
              <button
                key={n}
                aria-pressed={page === n}
                onClick={() => {
                  go(n)
                  warn('')
                  if (n === 'Evaluations') evaluate()
                }}
              >
                <I />
                {n}
              </button>
            ))}
          </nav>
          <div className="line">
            <input
              ref={file}
              type="file"
              accept=".json"
              hidden
              onChange={read}
            />
            <button disabled={!!stage} onClick={() => file.current.click()}>
              <ArrowUpFromLine />
              Import report
            </button>
            <button
              aria-label="Toggle color theme"
              onClick={() => theme(!dark)}
            >
              <span>{dark ? <Sun /> : <Moon />}</span>
            </button>
          </div>
        </div>
      </header>
      <main className="wrap">
        {error && (
          <div role="alert">
            {error}
            {page === 'Analyze' && mode === 'Full review' && url && !stage && (
              <button
                onClick={(e) => {
                  setMode('Quick scan')
                  run(e, true)
                }}
              >
                Run Quick scan instead
              </button>
            )}
            <button aria-label="Dismiss" onClick={() => warn('')}>
              <X />
            </button>
          </div>
        )}
        {page === 'Analyze' ? (
          <>
            <div className="hero">
              <Art />
              <div className="intro">
                <div className="eyebrow">
                  <GitBranch />
                  Repository intelligence
                </div>
                <h1>Analyze a repository</h1>
                <p>
                  Review engineering signals, documentation and testing
                  practices.
                </p>
              </div>
              <form onSubmit={run}>
                <FolderGit2 />
                <input
                  required
                  type="url"
                  aria-label="Public GitHub repository URL"
                  disabled={!!stage}
                  value={url}
                  placeholder="https://github.com/owner/repository"
                  maxLength={512}
                  onChange={(e) => {
                    edit(e.target.value)
                    warn('')
                    if (report?.mode !== 'sample') show(null)
                  }}
                />
                {fullAvailable && (
                  <label className="select">
                    <select
                      aria-label="Review mode"
                      disabled={!!stage}
                      onChange={(e) => setMode(e.target.value)}
                      value={mode}
                    >
                      <option>Quick scan</option>
                      <option>Full review</option>
                    </select>
                    <ChevronDown />
                  </label>
                )}
                {stage ? (
                  <button type="button" onClick={stop}>
                    <X />
                    Stop waiting
                  </button>
                ) : (
                  <button className="primary">
                    <ScanLine />
                    Analyze
                  </button>
                )}
              </form>
              {requiresCode && mode === 'Full review' && (
                <label className="review-code">
                  Review access code
                  <input
                    ref={access}
                    disabled={!!stage}
                    type="password"
                    autoComplete="off"
                    maxLength={128}
                    placeholder="Enter your code for this review"
                  />
                </label>
              )}
              <div className="foot" role="status">
                {stage ? (
                  <>
                    <LoaderCircle className="spin" />
                    {stage}…
                  </>
                ) : (
                  <>
                    <ShieldCheck />
                    {mode === 'Quick scan'
                      ? 'Quick scan · Public GitHub only · Checks paths, README headings and up to 3 CI files in your browser'
                      : 'Public repos up to 200 files · Groq receives selected facts'}{' '}
                  </>
                )}
              </div>
            </div>
            {report ? (
              <Report
                r={report}
                key={JSON.stringify(report).slice(-90) + report.repository_name}
              />
            ) : (
              !stage && (
                <div className="box">
                  <h3>Explore the dashboard</h3>
                  <button onClick={() => open(demo())}>
                    <Play />
                    Open sample report
                  </button>
                </div>
              )
            )}
          </>
        ) : page === 'History' ? (
          <>
            <div className="row">
              <h2>Recent reports</h2>
              <button
                onClick={() => {
                  save([])
                  show(null)
                }}
                disabled={!history.length}
              >
                <Trash2 />
                Clear history
              </button>
            </div>
            <p>
              Up to ten reports in this tab. Download a report before
              refreshing.
            </p>
            {!history.length && (
              <button onClick={() => go('Analyze')}>
                <ScanLine />
                Start a scan
              </button>
            )}
            {history.map((r, i) => (
              <button className="box row" key={i} onClick={() => open(r)}>
                <Clock3 />
                {slug(r.repository_url)} ·{' '}
                {r.imported
                  ? 'Imported'
                  : r.mode === 'quick'
                    ? 'Quick scan'
                    : 'Full review'}
                <b>{r.overall_score}/100</b>
              </button>
            ))}
          </>
        ) : (
          <>
            <div className="row">
              <h2>Evaluations</h2>
              <button onClick={evaluate} disabled={checks === 'loading'}>
                <Play />
                Run again
              </button>
            </div>
            <p>
              {api
                ? 'Offline backend evaluation suite'
                : 'Browser checks on fixed examples. Full AI evaluation requires the Python backend.'}
            </p>
            {Array.isArray(checks) ? (
              <div className="box">
                <h3>
                  {checks.filter((x) => x.status === 'pass').length} of{' '}
                  {checks.length} checks passed
                </h3>
                {checks.map((c) => (
                  <div className="row check" key={c.name}>
                    {c.name}
                    <small>
                      {c.status === 'pass' && <Check />}
                      {c.status}
                    </small>
                  </div>
                ))}
              </div>
            ) : (
              <p>
                {checks === 'loading' ? 'Running…' : 'Could not load checks.'}
              </p>
            )}
          </>
        )}
        <footer>
          RepoPilot · {api ? 'Backend connected mode' : 'Browser edition'} ·
          Static checks do not execute repository code.
        </footer>
      </main>
    </div>
  )
}
export default App
