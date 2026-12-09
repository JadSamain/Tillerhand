// The @ menu: mentions of the conversation folder's files, which Claude Code reads itself.

// The @word the caret is in, if any: an @ at the start or after whitespace, and no space up to the caret.
export function mentionAt(text, caret) {
  const m = /(^|\s)@(\S*)$/.exec(text.slice(0, caret))
  return m ? { start: m.index + m[1].length, query: m[2] } : null
}

// Files whose name starts with the query first, then those whose path contains it; shorter paths first.
export function matchFiles(files, query) {
  const q = query.toLowerCase()
  const rank = (path) => {
    const lower = path.toLowerCase()
    return lower.slice(lower.lastIndexOf('/') + 1).startsWith(q) ? 0 : lower.includes(q) ? 1 : 2
  }
  return files.map((path) => [rank(path), path]).filter(([r]) => r < 2)
    .sort(([ra, a], [rb, b]) => ra - rb || a.length - b.length || a.localeCompare(b))
    .slice(0, 8).map(([, path]) => path)
}

// Replaces text[start, caret) with the mention; Claude Code reads @"…" for a path with spaces.
export function completeMention(text, start, caret, path) {
  const mention = /\s/.test(path) ? `@"${path}" ` : `@${path} `
  return { text: text.slice(0, start) + mention + text.slice(caret), caret: start + mention.length }
}
