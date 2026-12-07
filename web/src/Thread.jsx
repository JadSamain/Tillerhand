import Markdown from './markdown.js'

const MARKERS = { running: '…', done: '✓', error: '✗', stopped: '■' }

function Part({ part, role }) {
  if (part.kind === 'tool') {
    return (
      <details className={`tool ${part.status}`}>
        <summary>
          <span aria-label={part.status}>{MARKERS[part.status]}</span> {part.name}
          {part.summary && <> · <code>{part.summary}</code></>}
        </summary>
        <pre>{part.output || (part.status === 'running' ? 'Running…' : 'No output.')}</pre>
      </details>
    )
  }
  return role === 'Claude' ? <Markdown text={part.text} /> : <p>{part.text}</p>
}

export default function Thread({ messages, busy }) {
  return (
    <section aria-live="polite">
      {messages.map((m, i) => (
        <article key={i} className={m.role}>
          <strong>{m.role}</strong>
          {m.parts.map((part, j) => <Part key={j} part={part} role={m.role} />)}
          {m.parts.length === 0 && busy && i === messages.length - 1 && !m.error && <p>…</p>}
          {m.stopped && <p className="muted">Stopped.</p>}
          {m.error && <p className="error">{m.error}</p>}
          {m.denied?.length > 0 && <p className="error">Blocked (no permission): {m.denied.join(', ')}</p>}
        </article>
      ))}
    </section>
  )
}
