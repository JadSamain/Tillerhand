import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addUserMessage, answerPermission, applyEvent, isTurnOver } from './events.js'

const apply = (messages, ...events) => events.reduce(applyEvent, messages)
const start = () => addUserMessage([], 'hi')

test('addUserMessage adds the question and an empty reply', () => {
  assert.deepEqual(start(), [
    { role: 'You', parts: [{ kind: 'text', text: 'hi' }] },
    { role: 'Claude', parts: [] },
  ])
})

test('text deltas merge into one part', () => {
  const m = apply(start(), { type: 'text', text: 'Hel' }, { type: 'text', text: 'lo' })
  assert.deepEqual(m.at(-1).parts, [{ kind: 'text', text: 'Hello' }])
})

test('text after a tool starts a new text part', () => {
  const m = apply(start(),
    { type: 'text', text: 'Looking' },
    { type: 'tool', id: 't1', name: 'Bash', summary: 'ls' },
    { type: 'text', text: 'Done' })
  assert.deepEqual(m.at(-1).parts, [
    { kind: 'text', text: 'Looking' },
    { kind: 'tool', id: 't1', name: 'Bash', summary: 'ls', status: 'running', output: '' },
    { kind: 'text', text: 'Done' },
  ])
})

test('tool_result fills the tool with the same id', () => {
  const m = apply(start(),
    { type: 'tool', id: 't1', name: 'Bash', summary: 'ls' },
    { type: 'tool', id: 't2', name: 'Read', summary: 'a.py' },
    { type: 'tool_result', id: 't1', is_error: true, output: 'boom' },
    { type: 'tool_result', id: 't2', is_error: false, output: 'code' })
  assert.deepEqual(m.at(-1).parts.map((p) => [p.id, p.status, p.output]), [['t1', 'error', 'boom'], ['t2', 'done', 'code']])
})

test('a stopped result is marked stopped, without an error', () => {
  const m = apply(start(), { type: 'result', is_error: true, error: 'error_during_execution', denied: [], stopped: true })
  assert.equal(m.at(-1).stopped, true)
  assert.equal(m.at(-1).done, true)
  assert.equal(m.at(-1).error, undefined)
})

test('a result carries its error and denied tools', () => {
  const m = apply(start(), { type: 'result', is_error: true, error: 'failed', denied: ['Bash'], stopped: false })
  assert.equal(m.at(-1).error, 'failed')
  assert.deepEqual(m.at(-1).denied, ['Bash'])
})

test('an error with no Claude reply yet creates one; later errors append', () => {
  const m = apply([], { type: 'error', message: 'a' }, { type: 'error', message: 'b' })
  assert.deepEqual(m, [{ role: 'Claude', parts: [], error: 'a\nb' }])
})

test('inputs are never mutated', () => {
  const before = apply(start(), { type: 'text', text: 'a' }, { type: 'tool', id: 't1', name: 'Bash', summary: 'ls' })
  const frozen = structuredClone(before)
  apply(before,
    { type: 'text', text: 'b' },
    { type: 'tool_result', id: 't1', is_error: false, output: 'x' },
    { type: 'result', denied: [], stopped: false },
    { type: 'error', message: 'e' })
  assert.deepEqual(before, frozen)
})

test('only a result or a turn-ending error ends the turn', () => {
  assert.equal(isTurnOver({ type: 'result', denied: [], stopped: false }), true)
  assert.equal(isTurnOver({ type: 'error', message: 'Claude Code ended the turn without a result', ends_turn: true }), true)
  assert.equal(isTurnOver({ type: 'error', message: 'a reply is already running', ends_turn: false }), false)
  assert.equal(isTurnOver({ type: 'error', message: 'could not stop: x', ends_turn: false }), false)
  assert.equal(isTurnOver({ type: 'text', text: 'a' }), false)
})

const running = () => apply(start(),
  { type: 'tool', id: 't1', name: 'Bash', summary: 'ls' },
  { type: 'tool', id: 't2', name: 'Read', summary: 'a.py' },
  { type: 'tool_result', id: 't2', is_error: true, output: 'boom' })
const statuses = (m) => m.at(-1).parts.map((p) => p.status)

test('tools still running when the turn ends are closed', () => {
  assert.deepEqual(statuses(apply(running(), { type: 'result', denied: [], stopped: true })), ['stopped', 'error'])
  assert.deepEqual(statuses(apply(running(), { type: 'result', denied: [], stopped: false })), ['done', 'error'])
  assert.deepEqual(statuses(apply(running(), { type: 'error', message: 'x', ends_turn: true })), ['done', 'error'])
  assert.deepEqual(statuses(apply(running(), { type: 'error', message: 'x', ends_turn: false })), ['running', 'error'])
})

const request = (id = 'p1') => ({
  type: 'permission_request', id, tool: 'Bash', kind: 'tool', summary: 'ls', input: { command: 'ls' },
  title: null, description: null, reason: 'needs approval', blocked_path: null,
})
const permission = (id = 'p1', state = 'pending') => ({
  kind: 'permission', id, tool: 'Bash', requestKind: 'tool', summary: 'ls', input: { command: 'ls' },
  title: null, description: null, reason: 'needs approval', blocked_path: null, state,
})

test('a permission request adds a pending part after the current text', () => {
  const m = apply(start(), { type: 'text', text: 'Let me look' }, request())
  assert.deepEqual(m.at(-1).parts, [{ kind: 'text', text: 'Let me look' }, permission()])
})

test('answerPermission sets the state of that request only', () => {
  const before = apply(start(), request('p1'), request('p2'))
  const snapshot = structuredClone(before)
  const m = answerPermission(before, 'p2', 'allowed')
  assert.deepEqual(m.at(-1).parts, [permission('p1'), permission('p2', 'allowed')])
  assert.deepEqual(before, snapshot)
})

test('a request closed by timeout expires; by stop or close it is cancelled', () => {
  const m = apply(start(), request('p1'), request('p2'),
    { type: 'permission_closed', id: 'p1', reason: 'timeout' },
    { type: 'permission_closed', id: 'p2', reason: 'stopped' })
  assert.deepEqual(m.at(-1).parts.map((p) => p.state), ['expired', 'cancelled'])
})

test('the end of a turn cancels requests still pending', () => {
  const answered = answerPermission(apply(start(), request('p1'), request('p2')), 'p1', 'denied')
  const snapshot = structuredClone(answered)
  const m = apply(answered, { type: 'result', denied: [] })
  assert.deepEqual(m.at(-1).parts.map((p) => p.state), ['denied', 'cancelled'])
  const e = apply(apply(start(), request()), { type: 'error', message: 'boom', ends_turn: true })
  assert.equal(e.at(-1).parts[0].state, 'cancelled')
  const kept = apply(apply(start(), request()), { type: 'error', message: 'bad answer', ends_turn: false })
  assert.equal(kept.at(-1).parts[0].state, 'pending')
  assert.deepEqual(answered, snapshot)
})

test('a tool the user denied on a card is not listed again as blocked', () => {
  const m = apply(answerPermission(apply(start(), request()), 'p1', 'denied'), { type: 'result', denied: ['Bash', 'Write'] })
  assert.deepEqual(m.at(-1).denied, ['Write'])
})
