import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

function App() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [sessionId, setSessionId] = useState(null)
  const [busy, setBusy] = useState(false)

  const updateReply = (change) =>
    setMessages((list) => [...list.slice(0, -1), change(list.at(-1))])

  function handle(line) {
    let event
    try {
      event = JSON.parse(line)
    } catch {
      return updateReply((m) => ({ ...m, error: `${m.error ?? ''}${line}\n` }))
    }
    if (event.session_id) setSessionId(event.session_id)
    const delta = event.type === 'stream_event' && event.event.delta
    if (delta?.type === 'text_delta') updateReply((m) => ({ ...m, text: m.text + delta.text }))
    if (event.type === 'result') {
      const denied = [...new Set(event.permission_denials?.map((d) => d.tool_name))]
      updateReply((m) => ({
        ...m,
        done: true,
        text: m.text || (event.is_error ? '' : event.result),
        error: event.is_error ? event.result || event.subtype : m.error,
        denied: denied.join(', '),
      }))
    }
  }

  async function send(e) {
    e.preventDefault()
    const message = input.trim()
    if (!message || busy) return
    setInput('')
    setBusy(true)
    setMessages((list) => [...list, { role: 'You', text: message }, { role: 'Claude', text: '' }])
    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, session_id: sessionId }),
      })
      if (!response.ok) throw new Error(`Server error ${response.status}`)
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        const lines = (buffer + value).split('\n')
        buffer = lines.pop()
        lines.filter(Boolean).forEach(handle)
      }
      if (buffer) handle(buffer)
    } catch (error) {
      updateReply((m) => ({ ...m, error: error.message }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main>
      <header>
        <h1>Tillerhand</h1>
        <button type="button" disabled={busy} onClick={() => { setMessages([]); setSessionId(null) }}>
          New chat
        </button>
      </header>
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
      <form onSubmit={send}>
        <textarea
          aria-label="Message"
          placeholder="Ask Claude Code… (Enter to send)"
          rows={3}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) send(e)
          }}
        />
        <button disabled={busy || !input.trim()}>Send</button>
      </form>
    </main>
  )
}

createRoot(document.getElementById('root')).render(<App />)
