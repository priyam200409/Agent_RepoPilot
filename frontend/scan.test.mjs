import test from 'node:test'
import assert from 'node:assert/strict'
import { hasTestCommand, slug, scan, score, valid, demo } from './src/scan.js'
test('accept only GitHub repository roots', () => {
  assert.equal(slug('https://github.com/a/b.git'), 'a/b')
  for (const url of [
    'https://github.com.evil.org/a/b',
    'https://github.com/a/b/tree/main',
    'https://github.com/a/..',
  ])
    assert.throws(() => slug(url))
})
test('ignore example headings in code fences', () => {
  const r = score('a/b', ['README.md'], '# Demo\n~~~\n## Setup\n## Usage\n~~~')
  assert.equal(r.recruiter_scores.overall, 15)
})
test('round-trip and reject corrupt scores', () => {
  const r = valid(JSON.parse(JSON.stringify(demo())))
  assert.equal(r.overall_score, 93)
  r.overall_score = 99
  assert.throws(() => valid(r))
})
test('reject invalid scope', () => {
  const r = demo()
  r.inspection_scope.inspected = -1
  assert.throws(() => valid(r))
})
test('reject private and incomplete responses and skip symlinks', async (t) => {
  const meta = { private: false, visibility: 'public', default_branch: 'main' }
  const file = { type: 'blob', mode: '100644', size: 5, path: 'main.py' }
  const queue = [
    { private: true },
    meta,
    { truncated: true, tree: [] },
    meta,
    { tree: [file, { ...file, mode: '120000', path: 'Dockerfile' }] },
  ]
  t.mock.method(globalThis, 'fetch', async () => Response.json(queue.shift()))
  const run = () => scan('a/b', undefined, () => {})
  await assert.rejects(run(), /public/)
  await assert.rejects(run(), /incomplete/)
  const result = valid(await run())
  assert.equal(result.inspection_scope.inspected, 1)
  assert.equal(result.engineering_scores.overall, 0)
})

test('decorated labels count but examples and prose do not', () => {
  const check = (text) =>
    score('a/b', ['README.md'], text).recruiter_scores.overall
  assert.equal(check('🚀 Installation & Setup\r\n💻 Usage'), 35)
  assert.equal(check('Usage varies by platform\n~~~\n💻 Usage\n~~~'), 15)
})

test('weighted Python fixture matches backend rubric and prioritizes automation', () => {
  const paths = [
    'README.md',
    'requirements.txt',
    'app.py',
    'tests/test_app.py',
    'pytest.ini',
  ]
  const r = valid(score('a/b', paths, '# Demo\n## Local setup'))
  assert.deepEqual(
    [r.engineering_scores.overall, r.recruiter_scores.overall, r.overall_score],
    [45, 65, 55],
  )
  assert.equal(r.test_candidates, 1)
  assert.equal(r.recommendations[0].title, 'Automate your existing tests')
  assert.equal(r.recommendations[0].priority, 'medium')
  assert.equal(
    score(
      'a/b',
      ['tests/__init__.py', 'tests/conftest.py', 'tests/data.json'],
      '',
    ).test_candidates,
    0,
  )
})
test('workflow presence alone is insufficient evidence for test automation', () => {
  assert.equal(hasTestCommand('# run: pytest\n- run: echo pytest'), false)
  assert.equal(hasTestCommand('- run: python -m pytest backend/tests'), true)
  const ci = '.github/workflows/test.yml'
  const paths = [ci, 'test_api.py']
  assert.equal(score('a/b', paths, '').engineering_scores.overall, 40)
  assert.equal(
    score('a/b', paths, '', 0, null, ci).engineering_scores.overall,
    55,
  )
})
test('reject forged source links, bad priorities and unsafe limitation shapes', () => {
  for (const change of [
    (r) => (r.recommendations[0].finding_ids = ['fake']),
    (r) => (r.recommendations[0].priority = 'urgent'),
    (r) => (r.limitations = [{}]),
  ]) {
    const r = demo()
    change(r)
    assert.throws(() => valid(r))
  }
})

test('import rejects an altered finding citation even with correct score totals', () => {
  const r = demo()
  const finding = (id) => ({ id, evidence: [structuredClone(r.evidence[0])] })
  r.engineering_review = { summary: 'Engineering', findings: [finding('e1')] }
  r.recruiter_review = { summary: 'Recruiter', findings: [finding('r1')] }
  r.recommendations.forEach((a) => (a.finding_ids = ['e1']))
  valid(r)
  r.engineering_review.findings[0].evidence[0].value = 'made-up'
  assert.throws(() => valid(r))
})
test('oversized README is disclosed and does not trigger a missing README action', async (t) => {
  const queue = [
    { private: false, visibility: 'public', default_branch: 'main' },
    {
      tree: [{ type: 'blob', path: 'README.md', size: 110000, mode: '100644' }],
    },
  ]
  t.mock.method(globalThis, 'fetch', async () => Response.json(queue.shift()))
  const result = valid(await scan('a/b', undefined, () => {}))
  assert.match(result.limitations[0], /README/)
  assert.ok(!result.recommendations.some((a) => a.title === 'Root README'))
})

test('filtered reviews keep summaries without accepting orphan actions', () => {
  const r = demo()
  delete r.mode
  r.engineering_review = { summary: 'Inspected CI', findings: [] }
  r.recruiter_review = { summary: 'Inspected README', findings: [] }
  assert.throws(() => valid(r))
  r.recommendations = []
  valid(r)
  delete r.engineering_review.findings
  assert.throws(() => valid(r))
})
