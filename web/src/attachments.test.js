import assert from 'node:assert/strict'
import { test } from 'node:test'
import { checkTotal, readAttachment } from './attachments.js'

test('readAttachment reads an image as base64', async () => {
  const file = new File([new Uint8Array([137, 80, 78, 71])], 'a.png', { type: 'image/png' })
  assert.deepEqual(await readAttachment(file), { type: 'image', name: 'a.png', media_type: 'image/png', data: 'iVBORw==' })
})

test('readAttachment reads a text file as text', async () => {
  const file = new File(['# hi'], 'notes.md', { type: 'text/markdown' })
  assert.deepEqual(await readAttachment(file), { type: 'text', name: 'notes.md', text: '# hi' })
})

test('readAttachment refuses SVG, large images and binary files', async () => {
  const files = [
    new File(['<svg/>'], 'a.svg', { type: 'image/svg+xml' }),
    new File([new Uint8Array(6_000_000)], 'big.png', { type: 'image/png' }),
    // The API's 5 MB is on the base64 data: 3 932 160 bytes at most.
    new File([new Uint8Array(3_932_161)], 'just-over.png', { type: 'image/png' }),
    new File(['a\u0000b'], 'a.bin', { type: '' }),
  ]
  for (const file of files) await assert.rejects(readAttachment(file), (e) => e.message.startsWith(`${file.name}: `))
})

test('checkTotal limits the count and the total image size', () => {
  const image = (bytes) => ({ type: 'image', name: 'a.png', media_type: 'image/png', data: 'A'.repeat(bytes / 3 * 4) })
  assert.equal(checkTotal([image(3)]), null)
  assert.match(checkTotal(Array(11).fill(image(3))), /at most 10/i)
  assert.match(checkTotal([image(4_500_000), image(4_500_000)]), /8 MB/)
})

test('readAttachment takes an image right at the limit', async () => {
  const file = new File([new Uint8Array(3_932_160)], 'max.png', { type: 'image/png' })
  assert.equal((await readAttachment(file)).data.length, 5 * 1024 * 1024)
})
