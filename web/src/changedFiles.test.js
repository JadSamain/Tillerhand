import assert from 'node:assert/strict'
import { test } from 'node:test'
import { changedFiles } from './changedFiles.js'

const tool = (name, file_path, status = 'done') => ({ kind: 'tool', id: name + file_path, name, file_path, edit: { file_path }, status })

test('changedFiles groups the edits by path, in first-seen order', () => {
  const messages = [
    { role: 'You', parts: [{ kind: 'text', text: 'go' }] },
    { role: 'Claude', parts: [tool('Edit', 'a.py'), { kind: 'tool', name: 'Bash', summary: 'ls', status: 'done' }, tool('Write', 'b.py')] },
    { role: 'Claude', parts: [{ kind: 'text', text: 'more' }, tool('Edit', 'a.py', 'running')] },
  ]
  assert.deepEqual(changedFiles(messages), [
    { path: 'a.py', edits: [{ tool: 'Edit', edit: { file_path: 'a.py' }, status: 'done' }, { tool: 'Edit', edit: { file_path: 'a.py' }, status: 'running' }] },
    { path: 'b.py', edits: [{ tool: 'Write', edit: { file_path: 'b.py' }, status: 'done' }] },
  ])
})

test('changedFiles leaves out failed edits and replies without edits', () => {
  assert.deepEqual(changedFiles([{ role: 'Claude', parts: [tool('Edit', 'a.py', 'error')] }]), [])
  assert.deepEqual(changedFiles([{ role: 'Claude', parts: [{ kind: 'text', text: 'hi' }] }]), [])
})
