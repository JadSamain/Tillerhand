import assert from 'node:assert/strict'
import { test } from 'node:test'
import { completeMention, matchFiles, mentionAt } from './mentions.js'

test('mentionAt finds the @ word the caret is in', () => {
  assert.deepEqual(mentionAt('see @src/ma', 11), { start: 4, query: 'src/ma' })
  assert.deepEqual(mentionAt('@', 1), { start: 0, query: '' })
  assert.equal(mentionAt('mail a@b.c', 10), null) // @ only after start or whitespace
  assert.equal(mentionAt('@a b', 4), null) // the caret left the mention
})

test('matchFiles ranks basename matches first, then shorter paths', () => {
  assert.deepEqual(matchFiles(['web/src/main.jsx', 'server/main.py', 'README.md'], 'main'), ['server/main.py', 'web/src/main.jsx'])
  assert.deepEqual(matchFiles(['domain/x.py', 'MAIN.md'], 'main'), ['MAIN.md', 'domain/x.py'])
  assert.equal(matchFiles(Array.from({ length: 20 }, (_, i) => `f${i}`), '').length, 8)
})

test('completeMention inserts the path, quoted when it has a space', () => {
  assert.deepEqual(completeMention('see @ma now', 4, 7, 'server/main.py'), { text: 'see @server/main.py  now', caret: 20 })
  assert.equal(completeMention('@x', 0, 2, 'my file.txt').text, '@"my file.txt" ')
})
