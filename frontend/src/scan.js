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
  const readme = files.find((f) => /^readme\.md$/i.test(f.path))
  let text = null
  if (readme && readme.size <= 102400 && /^[a-f0-9]{40}$/.test(readme.sha)) {
    stage('Checking README headings')
    const blob = await github(repo + '/git/blobs/' + readme.sha, signal, 200000)
    if (blob.sha !== readme.sha || blob.encoding !== 'base64')
      throw Error('Could not verify the README revision.')
    text = new TextDecoder().decode(
      Uint8Array.from(atob(blob.content), (ch) => ch.charCodeAt(0)),
    )
  }
  if (!files.length) throw Error('No eligible files found.')
  return score(
    repo,
    files.map((f) => f.path),
    text,
    entries.length - files.length,
    data.sha,
  )
}

export function score(repo, files, text, skipped = 0, tree = null) {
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
      const label = line.trim().replace(/^[^\p{L}\p{N}]+/u, '')
        .replace(/^\d+[.)]\s*/, '').replace(/[ #:*_]+$/, '').replaceAll(' & ', ' and ')
      headings.push(label)
    }
  }
  const match = (re) => files.find((name) => re.test(name))
  const tests = match(
    /(?:^|\/)(?:test_[^/]+\.py|[^/]+_test\.(?:py|go)|[^/]+\.(?:test|spec)\.[cm]?[jt]sx?)$/i,
  )
  const ci = match(/^\.github\/workflows\/[^/]+\.ya?ml$/i)
  const guide = match(/^readme\.md$/i)
  const groups = {
    engineering: [
      [
        'Dependency manifest',
        match(
          /(^|\/)(requirements\.txt|package\.json|pyproject\.toml|go\.mod|pom\.xml|cargo\.toml)$/i,
        ),
      ],
      ['Workflow file', ci],
      ['Test file', tests],
      ['Container recipe', match(/(^|\/)dockerfile$/i)],
    ],
    recruiter: [
      ['Root README', guide && text?.trim() ? guide : null],
      [
        'Setup heading',
        headings.find((h) =>
          /^(setup|installation|installation and setup|getting started|run locally|try it locally|setup and usage|installation and usage)$/.test(
            h,
          ),
        ),
      ],
      [
        'Usage heading',
        headings.find((h) =>
          /^(usage|examples?|how to use|quick ?start|setup and usage|installation and usage)$/.test(
            h,
          ),
        ),
      ],
      [
        'Supporting guide',
        match(/^(contributing\.md|changelog\.md|docs\/.+\.md)$/i),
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
  const actions = [],
    seen = new Set(),
    result = {
      mode: 'quick',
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
    for (const [label, value] of checks) {
      const rationale = value
        ? 'Detected · ' + value
        : 'No match in the inspected sample'
      components[label] = { score: value ? 25 : 0, rationale }
      if (value) result.evidence.push({ category: group, metric: label, value })
      if (!value && !seen.has(label)) {
        seen.add(label)
        actions.push({
          title: label,
          priority: [
            'Test file',
            'Root README',
            'Dependency manifest',
          ].includes(label)
            ? 'medium'
            : 'low',
          action: guidance[label],
          rationale:
            'No match in the selected paths or README headings. Check for an equivalent before making changes.',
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
  actions.sort((a, b) =>
    a.priority === b.priority ? 0 : a.priority === 'medium' ? -1 : 1,
  )
  return result
}
const guidance = {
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
  for (const a of r.recommendations)
    if (!a || !Array.isArray(a.finding_ids)) throw Error()
  for (const e of [
    ...r.evidence,
    ...r.agent_trace,
    ...(r.engineering_review?.findings || []),
    ...(r.recruiter_review?.findings || []),
  ])
    if (!e || typeof e !== 'object') throw Error()
  return r
}
