// The server's limits (server/conversation.py), checked here first so the user sees the problem before sending.
export const MAX_ATTACHMENTS = 10
export const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp']
export const MAX_IMAGE_BASE64 = 5 * 1024 * 1024 // the API's limit, on the base64 data
const MAX_IMAGE_BYTES = MAX_IMAGE_BASE64 / 4 * 3 // 3 932 160
export const MAX_TOTAL_BYTES = 8_000_000
export const MAX_TEXT_CHARS = 200_000

function toBase64(bytes) {
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(binary)
}

// An image ({type: 'image', name, media_type, data}) or a text file ({type: 'text', name, text}).
export async function readAttachment(file) {
  const name = file.name.slice(0, 255) || 'attachment'
  if (file.type.startsWith('image/')) {
    if (!IMAGE_TYPES.includes(file.type)) throw new Error(`${file.name}: images must be PNG, JPEG, GIF or WebP`)
    if (file.size > MAX_IMAGE_BYTES) throw new Error(`${file.name}: an image must be at most 3.9 MB (5 MB once encoded)`)
    return { type: 'image', name, media_type: file.type, data: toBase64(new Uint8Array(await file.arrayBuffer())) }
  }
  // A character is at most 4 bytes in UTF-8: a larger file is never read whole.
  const text = file.size <= MAX_TEXT_CHARS * 4 ? await file.text() : null
  if (text?.includes('\u0000')) throw new Error(`${file.name}: only images and text files can be attached`)
  if (text === null || text.length > MAX_TEXT_CHARS) throw new Error(`${file.name}: a text file must be at most 200,000 characters`)
  return { type: 'text', name, text }
}

const decodedSize = (data) => data.length / 4 * 3 - (data.endsWith('==') ? 2 : data.endsWith('=') ? 1 : 0)

// The error for the whole list, or null.
export function checkTotal(list) {
  if (list.length > MAX_ATTACHMENTS) return `At most ${MAX_ATTACHMENTS} files per message`
  const bytes = list.reduce((sum, a) => sum + (a.type === 'image' ? decodedSize(a.data) : 0), 0)
  return bytes > MAX_TOTAL_BYTES ? 'Images must be at most 8 MB in total' : null
}
