import { useEffect, useState } from 'react'
import { ToolBody } from './PermissionCard.jsx'

const isInside = (path, cwd) => !path.startsWith('/') || path === cwd || path.startsWith(cwd.endsWith('/') ? cwd : `${cwd}/`)
const relative = (path, cwd) => (path.startsWith(`${cwd}/`) ? path.slice(cwd.length + 1) : path)

function Diff({ text }) {
  return (
    <pre className="diff">
      {text.split('\n').map((line, i) => (
        <span key={i} className={line.startsWith('+') ? 'add' : line.startsWith('-') ? 'del' : undefined}>{line}{'\n'}</span>
      ))}
    </pre>
  )
}

function Edits({ edits, why }) {
  return (
    <>
      <p className="muted">{why}: showing Claude's edits.</p>
      {edits.map(({ tool, edit }, i) => (
        <div key={i}>
          {tool === 'NotebookEdit' ? <pre>{JSON.stringify(edit, null, 2)}</pre> : <ToolBody tool={tool} input={edit ?? {}} />}
        </div>
      ))}
    </>
  )
}

// Mounted each time the file is opened, so the diff is fetched again: it changes as Claude works.
function FileView({ file, cwd, git }) {
  const inside = isInside(file.path, cwd)
  const [diff, setDiff] = useState(null) // {diff, truncated}; null while loading, false if the request failed
  useEffect(() => {
    if (!git || !inside) return
    fetch(`/api/diff?cwd=${encodeURIComponent(cwd)}&path=${encodeURIComponent(file.path)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then(setDiff, () => setDiff(false))
  }, [])

  if (!git) return <Edits edits={file.edits} why="Not a git repository" />
  if (!inside) return <Edits edits={file.edits} why="Outside this folder" />
  if (diff === null) return <p>Loading…</p>
  if (diff === false) return <Edits edits={file.edits} why="The diff could not be loaded" />
  if (!diff.diff) return <p className="muted">No uncommitted changes.</p>
  return (
    <>
      {diff.truncated && <p className="muted">This diff is too large to show in full: only its beginning is shown.</p>}
      <Diff text={diff.diff} />
    </>
  )
}

export default function ChangedFiles({ files, cwd, git }) {
  const [open, setOpen] = useState(null)
  return (
    <section className="files" aria-label="Files changed">
      <ul>
        {files.map((file) => (
          <li key={file.path}>
            <button type="button" aria-expanded={open === file.path} onClick={() => setOpen(open === file.path ? null : file.path)}>
              <code>{relative(file.path, cwd)}</code>
            </button>
            {open === file.path && <FileView file={file} cwd={cwd} git={git} />}
          </li>
        ))}
      </ul>
    </section>
  )
}
