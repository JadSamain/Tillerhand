import { useEffect, useState } from 'react'
import { loadError } from './launch.js'

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

export function lastUsed(ms) {
  const minutes = Math.round((ms - Date.now()) / 60000)
  if (minutes > -60) return relative.format(minutes, 'minute')
  if (minutes > -60 * 24) return relative.format(Math.round(minutes / 60), 'hour')
  return relative.format(Math.round(minutes / (60 * 24)), 'day')
}

export default function ProjectPicker({ onPick }) {
  const [projects, setProjects] = useState([])
  const [path, setPath] = useState('')
  const [error, setError] = useState(null)

  useEffect(() => {
    fetch('/api/projects')
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setProjects, (status) => setError(loadError(status, null)))
  }, [])

  return (
    <section className="picker">
      <h2>Open a folder</h2>
      <form onSubmit={(e) => { e.preventDefault(); if (path.trim()) onPick(path.trim()) }}>
        <input
          aria-label="Folder path"
          placeholder="/path/to/project or ~/project"
          value={path}
          onChange={(e) => setPath(e.target.value)}
        />
        <button disabled={!path.trim()}>Open</button>
      </form>
      {error && <p className="error">{error}</p>}
      {projects.length > 0 && (
        <ul>
          {projects.map((p) => (
            <li key={p.path}>
              <button type="button" onClick={() => onPick(p.path)}>
                {/* Cut at the start, so the folder's own name stays visible; bdi keeps the path left to right. */}
                <span title={p.path}><bdi>{p.path}</bdi></span>
                <small>{lastUsed(p.last_used)}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
