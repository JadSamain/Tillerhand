import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addUserMessage, applyEvent, isTurnOver } from './events.js'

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
