export function slug(input) {
  const m = input
    .trim()
    .match(
      /^https:\/\/(?:www\.)?github\.com\/([a-z\d][a-z\d-]{0,38})\/([a-z\d_.-]{1,104})\/?$/i,
    )
  const name = m?.[2].replace(/\.git$/i, '')
  if (!name || name.length > 100 || /^\.+$/.test(name))
    throw Error(
      'Use a public repository URL like https://github.com/owner/project',
    )
  return m[1] + '/' + name
}

async function github(path, signal, limit = 2500000) {
  const r = await fetch('https://api.github.com/repos/' + path, {
    credentials: 'omit',
    redirect: 'error',
    signal,
  })
  if (!r.ok)
    throw Error(
      [429, 403].includes(r.status)
        ? 'GitHub limited this request. Wait before trying again.'
        : r.status === 404
          ? 'Repository unavailable. Check the name and public visibility.'
          : 'GitHub could not load this repository (' + r.status + ').',
    )
  const reader = r.body.getReader(),
    decoder = new TextDecoder()
  let text = '',
    size = 0
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    if ((size += value.length) > limit) {
      await reader.cancel()
      throw Error('GitHub response exceeded the inspection limit.')
    }
    text += decoder.decode(value, { stream: true })
  }
  return JSON.parse(text + decoder.decode())
}

export async function scan(repo, signal, stage) {
  stage('Checking public visibility')
  const meta = await github(repo, signal, 128000)
  if (meta.private !== false || meta.visibility !== 'public')
    throw Error('Only public repositories are supported.')
  stage('Reading the default branch')
  const data = await github(
    repo +
      '/git/trees/' +
      encodeURIComponent(meta.default_branch) +
      '?recursive=1',
    signal,
  )
  if (data.truncated || !Array.isArray(data.tree))
    throw Error(
      'GitHub returned an incomplete file tree. Try a smaller repository.',
    )
  const entries = data.tree.filter((f) => f.type === 'blob')
  if (entries.length > 2000)
    throw Error('Quick scan supports up to 2,000 files.')
  const files = entries.filter(
    (f) =>
      /^100(644|755)$/.test(f.mode) &&
      f.size > 0 &&
      !/(^|\/)(node_modules|dist|build|vendor|\.venv|coverage|__pycache__)(\/|$)/i.test(
        f.path,
      ),
  )
  async function read(file) {
    if (!file || file.size > 102400 || !/^[a-f0-9]{40}$/.test(file.sha))
      return null
    const blob = await github(repo + '/git/blobs/' + file.sha, signal, 200000)
    if (
      blob.sha !== file.sha ||
      blob.encoding !== 'base64' ||
      typeof blob.content !== 'string'
    )
      throw Error('Could not verify file revision.')
    const bytes = Uint8Array.from(atob(blob.content), (ch) => ch.charCodeAt(0))
    if (bytes.length !== file.size) throw Error('Incomplete file content.')
    return new TextDecoder().decode(bytes)
  }
  if (!files.length) throw Error('No eligible files found.')
  stage('Checking README and CI signals')
  const readme = files.find((f) => /^readme\.md$/i.test(f.path))
  const text = await read(readme)
  const workflows = files.filter((f) => workflow.test(f.path))
  const limits = []
  if (readme && text === null)
    limits.push(
      'README outside scan limits. Documentation points may be incomplete.',
    )
  if (text?.length > 20000)
    limits.push('Only the first 20,000 README characters were checked.')
  let automation = null,
    checked = 0
  for (const f of workflows.slice(0, 3)) {
    const content = await read(f)
    if (content === null) continue
    checked++
    if (hasTestCommand(content)) {
      automation = f.path
      break
    }
  }
  if (!automation && workflows.length > checked)
    limits.push('Some workflows were outside scan limits.')
  return score(
    repo,
    files.map((f) => f.path),
    text,
    entries.length - files.length,
    data.sha,
    automation,
    limits,
  )
}

const workflow =
  /^(?:\.github\/workflows\/[^/]+\.ya?ml|\.gitlab-ci\.yml|\.circleci\/config\.yml)$/
export function hasTestCommand(content) {
  return content
    .split('\n')
    .some((line) =>
      /^(?:-\s+)?(?:run:\s*)?(?:(?:python3? -m )?(?:pytest|unittest)|(?:npm|pnpm|yarn) (?:run )?test|(?:npx )?(?:vitest|jest)|node --test|go test)(?:\s|$)/.test(
        line.trim(),
      ),
    )
}

export function score(
  repo,
  files,
  text,
  skipped = 0,
  tree = null,
  automation = null,
  limits = [],
) {
  let fence = ''
  const headings = []
  for (const line of (text || '').slice(0, 20000).toLowerCase().split('\n')) {
    const f = line.trim().match(/^`{3,}|^~{3,}/)?.[0]
    if (f) {
      if (!fence) fence = f
      else if (f[0] === fence[0] && f.length >= fence.length) fence = ''
      continue
    }
    if (!fence) {
      const label = line
        .trim()
        .replace(/^[^\p{L}\p{N}]+/u, '')
        .replace(/^\d+[.)]\s*/, '')
        .replace(/[ #:*_]+$/, '')
        .replaceAll(' & ', ' and ')
      headings.push(label)
    }
  }
  const match = (re) => files.find((name) => re.test(name))
  const candidates = files.filter(
    (path) =>
      !/(^|\/)(__init__|conftest)\.py$/i.test(path) &&
      /\.(py|[cm]?[jt]sx?|go|java|kt|rs|cpp|c|cs|php|rb|swift)$/i.test(path) &&
      /(?:^|\/)(?:test_[^/]+|(?:tests?|__tests__)\/.+)$|_test\.(?:py|go)$|\.(?:test|spec)\.[cm]?[jt]sx?$/i.test(
        path,
      ),
  )
  const tests = candidates[0]
  const ci = match(workflow)
  const guide = match(/^readme\.md$/i)
  const count = files.filter(
    (f) =>
      /\.(py|[cm]?js|jsx|tsx?|java|cpp|c|h|cs|go|rs|php|rb|swift|kt|html|s?css|json|ya?ml|toml|xml|md|txt|sql|sh|ini|cfg)$/i.test(
        f,
      ) || /(^|\/)dockerfile$/i.test(f),
  ).length
  const common = [
    [
      'Dependency manifest',
      match(
        /(^|\/)(requirements\.txt|package\.json|pyproject\.toml|go\.mod|pom\.xml|cargo\.toml|build\.gradle(?:\.kts)?)$/i,
      ),
    ],
    ['Workflow file', ci],
    ['Test file', tests],
    ['Repository size', count >= 5 ? count + ' candidate text paths' : null],
  ]
  const groups = {
    engineering: [
      ...common,
      ['Container recipe', match(/(^|\/)(dockerfile|docker-compose\.ya?ml)$/i)],
      ['CI test command', tests && automation],
    ],
    recruiter: [
      ...common,
      ['Root README', guide && text?.trim() ? guide : null],
      [
        'Setup heading',
        headings.find((h) =>
          /^(setup|installation|installation and setup|local setup|local development|install|installation guide|set up|getting started|run locally|try it locally|setup and usage|installation and usage)$/.test(
            h,
          ),
        ),
      ],
      [
        'Usage heading',
        headings.find((h) =>
          /^(usage|examples?|how to use|how to run|usage examples|running the app|quick ?start|setup and usage|installation and usage)$/.test(
            h,
          ),
        ),
      ],
      [
        'Supporting guide',
        match(/^(contributing\.md|changelog\.md|docs\/architecture\.md)$/i),
      ],
    ],
    security: [
      ['Ignore rules', match(/^\.gitignore$/i)],
      ['Disclosure policy', match(/^(?:\.github\/|docs\/)?security\.md$/i)],
      [
        'Dependency lock',
        match(
          /(^|\/)(package-lock\.json|requirements\.lock|poetry\.lock|uv\.lock|pnpm-lock\.yaml|yarn\.lock|cargo\.lock)$/i,
        ),
      ],
      ['Update automation', match(/^\.github\/dependabot\.ya?ml$/i)],
    ],
    testing: [
      ['Test file', tests],
      [
        'Test configuration',
        match(
          /(^|\/)(\.?pytest\.ini|tox\.ini|jest\.config\.[jt]s|vitest\.config\.[jt]s)$/i,
        ),
      ],
      ['Test directory', match(/(^|\/)(__tests__|tests?)\//i)],
      [
        'Coverage configuration',
        match(/(^|\/)(\.coveragerc|codecov\.ya?ml|\.nycrc)$/i),
      ],
    ],
  }
  const weights = {
    engineering: [20, 25, 15, 10, 15, 15],
    recruiter: [15, 10, 15, 10, 15, 10, 10, 15],
  }
  const actions = [],
    seen = new Set(),
    result = {
      mode: 'quick',
      rubric: 'weighted-v2',
      limitations: limits,
      test_candidates: candidates.length,
      tree,
      repository_name: repo.split('/')[1],
      repository_url: 'https://github.com/' + repo,
      inspection_scope: {
        inspected: files.length,
        skipped: { excluded: skipped },
      },
      evidence: [],
      agent_trace: [],
      recommendations: actions,
      status: 'completed',
    }
  for (const [group, checks] of Object.entries(groups)) {
    const components = {}
    for (const [index, [label, value]] of checks.entries()) {
      const points = weights[group]?.[index] ?? 25
      const rationale = value
        ? 'Detected · ' + value
        : 'No match in the inspected sample'
      components[label] = {
        score: value ? points : 0,
        rationale: rationale + ' · ' + points + ' available',
      }
      if (value) result.evidence.push({ category: group, metric: label, value })
      if (!value && !seen.has(label)) {
        if (
          [
            'Repository size',
            'Test directory',
            'Update automation',
            'Coverage configuration',
          ].includes(label)
        )
          continue
        if (label === 'Container recipe' && !ci) continue
        if (
          label === 'CI test command' &&
          (!tests || !ci || limits.some((v) => v.includes('workflows')))
        )
          continue
        if (label === 'Root README' && guide && text === null) continue
        if (
          ['Usage heading', 'Setup heading'].includes(label) &&
          (!text?.trim() || text.length > 20000)
        )
          continue
        if (label === 'Test configuration' && !tests) continue
        if (label === 'Dependency lock' && !common[0][1]) continue
        seen.add(label)
        const priority = ['Root README', 'Test file'].includes(label)
          ? 'high'
          : [
                'Workflow file',
                'CI test command',
                'Dependency manifest',
                'Dependency lock',
                'Setup heading',
                'Usage heading',
              ].includes(label)
            ? 'medium'
            : 'low'
        const automate = label === 'Workflow file' && tests
        actions.push({
          title: automate ? 'Automate your existing tests' : label,
          priority,
          action: automate
            ? 'Verify the local test command and run it on pull requests.'
            : guidance[label],
          rationale: automate
            ? candidates.length +
              (candidates.length === 1 ? ' possible test file' : ' possible test files') +
              ' found without a supported CI workflow.'
            : 'No match in inspected paths or headings. Check existing equivalents first.',
          finding_ids: [],
        })
      }
    }
    result[group + '_scores'] = {
      components,
      overall: Object.values(components).reduce((a, c) => a + c.score, 0),
    }
  }
  result.overall_score = Math.round(
    (result.engineering_scores.overall + result.recruiter_scores.overall) / 2,
  )
  actions.sort(
    (a, b) =>
      ['high', 'medium', 'low'].indexOf(a.priority) -
      ['high', 'medium', 'low'].indexOf(b.priority),
  )
  return result
}
const guidance = {
  'CI test command': 'Check scripts invoked by CI before adding a test step.',
  'Test file':
    'Check test discovery. Add a smoke test for the core workflow if needed.',
  'Root README':
    'Check that a readable README.md at the root explains the project.',
  'Dependency manifest':
    'Document dependencies and the command used to install them.',
  'Supporting guide':
    'Link to a contributor guide, changelog or architecture note.',
  'Workflow file':
    'Check how automated checks run on changes. Workflows outside GitHub Actions may be missed.',
  'Container recipe':
    'Consider a Dockerfile if a reproducible container would help.',
  'Setup heading': 'Make setup instructions easy to find with a clear heading.',
  'Usage heading': 'Link to an example showing how to use the project.',
  'Ignore rules': 'Review which local files should stay out of Git.',
  'Disclosure policy':
    'Document how to report issues privately in SECURITY.md.',
  'Dependency lock': 'Check how the project pins dependency versions.',
  'Update automation':
    'Check for automated dependency updates or document the manual process.',
  'Test configuration': 'Document the test runner and its configuration.',
  'Test directory':
    'Confirm tests are easy to locate, including colocated tests.',
  'Coverage configuration':
    'If you measure coverage, document the command and exclusions.',
}
export function demo() {
  return {
    ...score(
      'sample/atlas-api',
      [
        'README.md',
        'requirements.txt',
        'src/api.py',
        'tests/test_api.py',
        'pytest.ini',
        '.github/workflows/test.yml',
        '.gitignore',
        'requirements.lock',
        'SECURITY.md',
        'Dockerfile',
      ],
      '# Atlas\n## Setup\n## Usage',
      0,
      null,
      '.github/workflows/test.yml',
    ),
    mode: 'sample',
  }
}

export function valid(r) {
  if (
    typeof r?.repository_url !== 'string' ||
    r?.status !== 'completed' ||
    !Array.isArray(r.recommendations) ||
    !Array.isArray(r.evidence) ||
    !Array.isArray(r.agent_trace) ||
    !Number.isInteger(r.inspection_scope?.inspected)
  )
    throw Error()
  slug(r.repository_url)
  if (
    r.inspection_scope.inspected < 0 ||
    Object.values(r.inspection_scope.skipped || {}).some(
      (n) => !Number.isInteger(n) || n < 0,
    )
  )
    throw Error()
  if (
    (r.engineering_review || r.recruiter_review) &&
    (!Array.isArray(r.engineering_review?.findings) ||
      !Array.isArray(r.recruiter_review?.findings))
  )
    throw Error()
  if (
    r.recommendations.length > 500 ||
    r.evidence.length > 5000 ||
    r.agent_trace.length > 500
  )
    throw Error()
  JSON.stringify(r, (key, value) => {
    if (key === 'toString' || key === 'valueOf') throw Error()
    return value
  })
  for (const k of ['engineering', 'recruiter', 'testing', 'security']) {
    const s = r[k + '_scores']
    if (
      !s.components ||
      !Object.keys(s.components).length ||
      Object.values(s.components).some(
        (c) => !Number.isInteger(c.score) || c.score < 0,
      ) ||
      !Number.isInteger(s.overall) ||
      s.overall < 0 ||
      s.overall > 100 ||
      Object.values(s.components).reduce((n, c) => n + c.score, 0) !== s.overall
    )
      throw Error()
  }
  if (
    Math.round(
      (r.engineering_scores.overall + r.recruiter_scores.overall) / 2,
    ) !== r.overall_score
  )
    throw Error()
  if (
    r.limitations !== undefined &&
    (!Array.isArray(r.limitations) ||
      r.limitations.length > 10 ||
      r.limitations.some((v) => typeof v !== 'string' || v.length > 500))
  )
    throw Error()
  if (
    r.test_candidates !== undefined &&
    (!Number.isInteger(r.test_candidates) ||
      r.test_candidates < 0 ||
      r.test_candidates > r.inspection_scope.inspected)
  )
    throw Error()
  const findings = [
    ...(r.engineering_review?.findings || []),
    ...(r.recruiter_review?.findings || []),
  ]
  const evidenceKey = (e) => {
    if (
      typeof e?.category !== 'string' ||
      typeof e.metric !== 'string' ||
      !Object.hasOwn(e, 'value')
    )
      throw Error()
    return JSON.stringify([e.category, e.metric, e.value], (_, value) =>
      value && typeof value === 'object' && !Array.isArray(value)
        ? Object.fromEntries(
            Object.keys(value)
              .sort()
              .map((key) => [key, value[key]]),
          )
        : value,
    )
  }
  const facts = new Set(r.evidence.map(evidenceKey))
  // The backend can remove every unsupported finding for one reviewer.
  if (r.engineering_review) {
    for (const review of [r.engineering_review, r.recruiter_review]) {
      if (typeof review.summary !== 'string' || !review.summary.trim() ||
          review.findings.length > 3) throw Error()
    }
  }
  for (const f of findings) {
    if (
      !Array.isArray(f.evidence) ||
      !f.evidence.length ||
      f.evidence.some((e) => !facts.has(evidenceKey(e)))
    )
      throw Error()
  }
  const ids = new Set(findings.map((f) => f.id))
  if (
    ids.size !== findings.length ||
    findings.some((f) => typeof f.id !== 'string' || !f.id.trim())
  )
    throw Error()
  for (const a of r.recommendations)
    if (
      !a ||
      !Array.isArray(a.finding_ids) ||
      (r.engineering_review && !a.finding_ids.length) ||
      a.finding_ids.some((id) => !ids.has(id)) ||
      !['high', 'medium', 'low'].includes(a.priority) ||
      [a.title, a.action, a.rationale].some(
        (v) => typeof v !== 'string' || !v.trim(),
      )
    )
      throw Error()
  for (const e of [
    ...r.evidence,
    ...r.agent_trace,
    ...(r.engineering_review?.findings || []),
    ...(r.recruiter_review?.findings || []),
  ])
    if (!e || typeof e !== 'object') throw Error()
  return r
}
