// The files Claude changed in this conversation, one entry per path in first-seen order; failed edits changed nothing.
export function changedFiles(messages) {
  const files = new Map()
  for (const m of messages) {
    if (m.role !== 'Claude') continue
    for (const p of m.parts) {
      if (p.kind !== 'tool' || !p.file_path || p.status === 'error') continue
      if (!files.has(p.file_path)) files.set(p.file_path, { path: p.file_path, edits: [] })
      files.get(p.file_path).edits.push({ tool: p.name, edit: p.edit, status: p.status })
    }
  }
  return [...files.values()]
}
