import { useEffect, useState } from 'react'
import { lastUsed } from './ProjectPicker.jsx'
import { loadError } from './launch.js'

export default function History({ cwd, onPick }) {
  const [sessions, setSessions] = useState(null)

  useEffect(() => {
    fetch(`/api/sessions?cwd=${encodeURIComponent(cwd)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setSessions, (status) => setSessions({ error: loadError(status, 'Past conversations could not be loaded.') }))
  }, [cwd])

  return (
    <section className="history" aria-label="Past conversations">
      {sessions === null ? (
        <p>Loading…</p>
      ) : sessions.error ? (
        <p className="error">{sessions.error}</p>
      ) : sessions.length === 0 ? (
        <p>No past conversations in this folder.</p>
      ) : (
        <ul>
          {sessions.map((s) => (
            <li key={s.id}>
              <button type="button" onClick={() => onPick(s.id)}>
                <span>{s.title}</span>
                <small>{lastUsed(s.last_used)}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
