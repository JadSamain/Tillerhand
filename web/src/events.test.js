import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addUserMessage, answerPermission, applyEvent, isTurnOver, newestPendingPermission } from './events.js'

const apply = (messages, ...events) => events.reduce(applyEvent, messages)
const start = () => addUserMessage([], 'hi')

test('addUserMessage keeps the names of attached files, not their content', () => {
  assert.deepEqual(addUserMessage([], 'look', ['a.png'])[0], { role: 'You', parts: [{ kind: 'text', text: 'look' }, { kind: 'file', name: 'a.png' }] })
  assert.deepEqual(addUserMessage([], '', ['a.png'])[0].parts, [{ kind: 'file', name: 'a.png' }])
})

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

test('an API error shown as reply text is not repeated as the error', () => {
  const text = { type: 'text', text: 'API Error: 529 Overloaded' }
  const m = apply(start(), text, { type: 'result', is_error: true, error: 'API Error: 529 Overloaded\n', denied: [] })
  assert.deepEqual(m.at(-1).parts, [{ kind: 'text', text: 'API Error: 529 Overloaded' }])
  assert.equal(m.at(-1).error, undefined)
  const other = apply(start(), text, { type: 'result', is_error: true, error: 'error_max_turns', denied: [] })
  assert.equal(other.at(-1).error, 'error_max_turns')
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
  title: null, description: null, reason: 'needs approval', blocked_path: null, truncated: [], tool_use_id: `t-${id}`,
})
const permission = (id = 'p1', state = 'pending', extra = {}) => ({
  kind: 'permission', id, tool: 'Bash', requestKind: 'tool', summary: 'ls', input: { command: 'ls' },
  title: null, description: null, reason: 'needs approval', blocked_path: null, truncated: [], tool_use_id: `t-${id}`,
  session_rules: [], state, ...extra,
})
const closed = (id, reason) => ({ type: 'permission_closed', id, reason })

test('a permission request keeps the rules it can be allowed with for the chat', () => {
  const m = apply(start(), { ...request(), session_rules: ['Bash(npm test:*)'] })
  assert.deepEqual(m.at(-1).parts[0].session_rules, ['Bash(npm test:*)'])
})

test('a permission request adds a pending part after the current text', () => {
  const m = apply(start(), { type: 'text', text: 'Let me look' }, request())
  assert.deepEqual(m.at(-1).parts, [{ kind: 'text', text: 'Let me look' }, permission()])
})

test('answering marks that request sending; answered makes it final as sent', () => {
  const before = apply(start(), request('p1'), request('p2'))
  const snapshot = structuredClone(before)
  const m = answerPermission(before, 'p2', 'allowed')
  assert.deepEqual(m.at(-1).parts, [permission('p1'), permission('p2', 'sending', { sent: 'allowed' })])
  assert.deepEqual(before, snapshot)
  const done = apply(answerPermission(m, 'p1', 'denied'), closed('p1', 'answered'), closed('p2', 'answered'))
  assert.deepEqual(done.at(-1).parts.map((p) => p.state), ['denied', 'allowed'])
})

test('an error about a sent answer puts the card back to pending with the error', () => {
  const sent = answerPermission(apply(start(), request()), 'p1', 'allowed')
  const m = apply(sent, { type: 'error', message: 'answers must answer the questions', ends_turn: false, permission_id: 'p1' })
  assert.equal(m.at(-1).parts[0].state, 'pending')
  assert.equal(m.at(-1).parts[0].error, 'answers must answer the questions')
  assert.equal(m.at(-1).error, undefined)
  const again = answerPermission(m, 'p1', 'allowed')
  assert.equal(again.at(-1).parts[0].error, undefined)
})

test('a close that arrives before its request is remembered', () => {
  const m = apply(start(), closed('p1', 'timeout'), request('p1'))
  assert.equal(m.at(-1).parts[0].state, 'expired')
})

test('a request closed by timeout expires; by stop or close it is cancelled', () => {
  const m = apply(start(), request('p1'), request('p2'), request('p3'), request('p4'),
    closed('p1', 'timeout'), closed('p2', 'stopped'), closed('p3', 'closed'), closed('p4', 'cancelled'))
  assert.deepEqual(m.at(-1).parts.map((p) => p.state), ['expired', 'cancelled', 'cancelled', 'cancelled'])
})

test('the end of a turn cancels requests still pending', () => {
  const answered = apply(answerPermission(apply(start(), request('p1'), request('p2'), request('p3')), 'p1', 'denied'),
    closed('p1', 'answered'))
  const sending = answerPermission(answered, 'p3', 'allowed')
  const snapshot = structuredClone(sending)
  const m = apply(sending, { type: 'result', denied: [] })
  assert.deepEqual(m.at(-1).parts.map((p) => p.state), ['denied', 'cancelled', 'cancelled'])
  const e = apply(apply(start(), request()), { type: 'error', message: 'boom', ends_turn: true })
  assert.equal(e.at(-1).parts[0].state, 'cancelled')
  const kept = apply(apply(start(), request()), { type: 'error', message: 'bad answer', ends_turn: false })
  assert.equal(kept.at(-1).parts[0].state, 'pending')
  assert.deepEqual(sending, snapshot)
})

test('only the denials the user made on a card are left out of the blocked list', () => {
  const denied = apply(answerPermission(apply(start(), request('p1'), request('p2')), 'p1', 'denied'),
    closed('p1', 'answered'), closed('p2', 'stopped'))
  const m = apply(denied, { type: 'result', denied: ['Bash', 'Write'], denied_ids: { 't-p1': 'Bash', 'w1': 'Write' } })
  assert.deepEqual(m.at(-1).denied, ['Write'])
  // Another Bash call blocked by a settings rule still shows.
  const other = apply(denied, { type: 'result', denied: ['Bash'], denied_ids: { 't-p1': 'Bash', 'b2': 'Bash' } })
  assert.deepEqual(other.at(-1).denied, ['Bash'])
  // A denial without an id is always shown.
  assert.deepEqual(apply(denied, { type: 'result', denied: ['Bash'] }).at(-1).denied, ['Bash'])
})

test('a reply Claude Code starts on its own after a finished one gets its own block', () => {
  const done = apply(start(), { type: 'text', text: 'first' }, { type: 'result' })
  const after = apply(done, { type: 'reply_started' }, { type: 'text', text: 'second' }, { type: 'result' })
  assert.equal(after.length, 3)
  assert.deepEqual(after[1].parts, [{ kind: 'text', text: 'first' }])
  assert.deepEqual(after[2].parts, [{ kind: 'text', text: 'second' }])
  assert.equal(after[2].done, true)
})

test('a result with no reply running changes nothing', () => {
  const done = apply(start(), { type: 'text', text: 'first' }, { type: 'result' })
  assert.equal(apply(done, { type: 'result', error: 'late' }), done)
})

test('a result keeps its usage and cost on the reply', () => {
  const usage = { input_tokens: 5, output_tokens: 7 }
  const m = apply(start(), { type: 'result', denied: [], usage, cost_usd: 0.002 })
  assert.deepEqual([m.at(-1).usage, m.at(-1).cost], [usage, 0.002])
})

test('an edit tool keeps its path and edit', () => {
  const edit = { file_path: '/a.py', old_string: 'x', new_string: 'y' }
  const m = apply(start(), { type: 'tool', id: 't1', name: 'Edit', summary: '/a.py', file_path: '/a.py', edit })
  assert.deepEqual([m.at(-1).parts[0].file_path, m.at(-1).parts[0].edit], ['/a.py', edit])
})

test('a refused message ends the turn, with the error on that exchange', () => {
  const refused = { type: 'error', message: 'a.png: not a PNG, JPEG, GIF or WebP image', ends_turn: false, refused_message: true }
  assert.equal(isTurnOver(refused), true)
  assert.equal(apply(start(), refused).at(-1).error, refused.message)
  assert.equal(isTurnOver({ type: 'error', message: 'a reply is already running', ends_turn: false }), false)
})

test('newestPendingPermission: the id of the last request still waiting for an answer', () => {
  assert.equal(newestPendingPermission(start()), null)
  const two = apply(start(), request('p1'), request('p2'))
  assert.equal(newestPendingPermission(two), 'p2')
  assert.equal(newestPendingPermission(apply(two, closed('p2', 'answered'))), 'p1')
})
