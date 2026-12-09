import assert from 'node:assert/strict'
import { test } from 'node:test'
import { EARLIER_LAUNCH, closedMessage, loadError } from './launch.js'

test('a socket closed with 1008 before any event means an earlier launch', () => {
  assert.equal(closedMessage(1008, false, false), EARLIER_LAUNCH)
  assert.match(EARLIER_LAUNCH, /\.\/tillerhand/)
})

test('other closes keep their messages', () => {
  assert.equal(closedMessage(1008, true, false), 'This folder could not be opened.')
  assert.equal(closedMessage(1006, false, false), 'This folder could not be opened.')
  assert.equal(closedMessage(1000, true, true), 'Connection to Claude Code closed. Start a new chat to continue.')
})

test('a 401 from the API means an earlier launch', () => {
  assert.equal(loadError(401, 'Could not load.'), EARLIER_LAUNCH)
  assert.equal(loadError(500, 'Could not load.'), 'Could not load.')
  assert.equal(loadError(undefined, 'Could not load.'), 'Could not load.')
})
