import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canAllow, flags, otherParams, shownKeys } from './permissionView.js'

test('Bash flags are shown, and running outside the sandbox is a warning', () => {
  const input = { command: 'ls', run_in_background: true, timeout: 5000, dangerouslyDisableSandbox: true }
  assert.deepEqual(flags('Bash', input), [
    { text: 'Runs in the background', warning: false },
    { text: 'Timeout: 5000 ms', warning: false },
    { text: 'Runs outside the sandbox', warning: true },
  ])
  assert.deepEqual(otherParams('Bash', 'tool', input), {})
  assert.deepEqual(flags('Bash', { command: 'ls', dangerouslyDisableSandbox: false }), [])
})

test('Edit shows replace_all', () => {
  assert.ok(shownKeys('Edit', 'tool').has('replace_all'))
  assert.deepEqual(flags('Edit', { replace_all: true }), [{ text: 'Replaces every occurrence', warning: false }])
})

test('keys the view does not show go to other parameters', () => {
  assert.deepEqual(otherParams('Bash', 'tool', { command: 'ls', sandbox: 'off' }), { sandbox: 'off' })
  assert.deepEqual(otherParams('Write', 'tool', { file_path: 'a', content: 42 }), { content: 42 })
  assert.deepEqual(otherParams('ExitPlanMode', 'plan', { plan: '# x', planFilePath: '/p.md' }), { planFilePath: '/p.md' })
  assert.deepEqual(otherParams('WebFetch', 'tool', { url: 'u' }), { url: 'u' })
  assert.deepEqual(otherParams('AskUserQuestion', 'question', { questions: [], extra: 1 }), { extra: 1 })
})

test('a cut request can be allowed only when the cut field is a Write content', () => {
  assert.equal(canAllow('Write', []), true)
  assert.equal(canAllow('Write', ['content']), true)
  assert.equal(canAllow('Write', ['file_path']), false)
  assert.equal(canAllow('Bash', ['command']), false)
  assert.equal(canAllow('Edit', ['content']), false)
})
