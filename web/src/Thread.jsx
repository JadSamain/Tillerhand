export default function Thread({ messages, busy }) {
  return (
    <section aria-live="polite">
      {messages.map((m, i) => (
        <article key={i} className={m.role}>
          <strong>{m.role}</strong>
          <p>{m.text || (busy && i === messages.length - 1 && !m.error ? '…' : '')}</p>
          {m.error && <p className="error">{m.error}</p>}
          {m.denied && <p className="error">Blocked (no permission): {m.denied}</p>}
        </article>
      ))}
    </section>
  )
}
