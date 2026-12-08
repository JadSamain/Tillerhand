import assert from 'node:assert/strict'
import { test } from 'node:test'
import { formatUsage } from './usage.js'

const usage = { input_tokens: 1200, cache_read_input_tokens: 3000, output_tokens: 450 }

test('formatUsage counts cached input and labels the cost estimated', () => {
  assert.equal(formatUsage(usage, 0.01234), '4,200 tokens in · 450 out · $0.0123 estimated')
  assert.equal(formatUsage({ ...usage, cache_creation_input_tokens: 800 }, 0), '5,000 tokens in · 450 out · $0.0000 estimated')
})

test('formatUsage without a cost or usage', () => {
  assert.equal(formatUsage(usage, null), '4,200 tokens in · 450 out')
  assert.equal(formatUsage(null, null), null)
})
