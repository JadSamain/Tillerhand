import assert from 'node:assert/strict'
import { test } from 'node:test'
import { completeCommand, matchCommands, withoutTerminal } from './commands.js'

const commands = ['review', 'release', 'compact']

test('matchCommands lists the commands that start with what follows /', () => {
  assert.deepEqual(matchCommands(commands, '/re'), ['release', 'review'])
  assert.deepEqual(matchCommands(commands, '/RE'), ['release', 'review'])
  assert.deepEqual(matchCommands(commands, '/'), ['compact', 'release', 'review'])
  assert.deepEqual(matchCommands(['/review'], '/rev'), ['review'])
})

test('matchCommands is empty once the command is typed or outside a leading /', () => {
  assert.deepEqual(matchCommands(commands, '/review now'), [])
  assert.deepEqual(matchCommands(commands, 'hello /re'), [])
  assert.deepEqual(matchCommands(commands, ''), [])
})

test('matchCommands shows at most 8', () => {
  assert.equal(matchCommands(Array.from({ length: 20 }, (_, i) => `c${i}`), '/c').length, 8)
})

test('completeCommand', () => {
  assert.equal(completeCommand('review'), '/review ')
})

test('withoutTerminal drops terminal-only commands, with or without their /', () => {
  assert.deepEqual(withoutTerminal(['review', 'exit', '/config'], ['exit', 'config']), ['review'])
})
