import test from 'node:test'
import assert from 'node:assert/strict'
import { slug, scan, score, valid, demo } from './src/scan.js'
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
  assert.equal(r.recruiter_scores.overall, 25)
})
test('round-trip and reject corrupt scores', () => {
  const r = valid(JSON.parse(JSON.stringify(demo())))
  assert.equal(r.overall_score, 88)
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
  const check = text => score('a/b', ['README.md'], text).recruiter_scores.overall
  assert.equal(check('🚀 Installation & Setup\r\n💻 Usage'), 75)
  assert.equal(check('Usage varies by platform\n~~~\n💻 Usage\n~~~'), 25)
})
