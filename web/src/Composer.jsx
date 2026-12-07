import { useEffect, useState } from 'react'

export default function Composer({ onSend, onStop, busy, disabled }) {
  const [input, setInput] = useState('')

  // Escape stops a running reply wherever the focus is.
  useEffect(() => {
    if (!busy) return
    const onKey = (e) => { if (e.key === 'Escape') onStop() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onStop])

  function send(e) {
    e.preventDefault()
    const message = input.trim()
    if (!message || disabled || busy) return
    setInput('')
    onSend(message)
  }

  return (
    <form onSubmit={send}>
      <textarea
        aria-label="Message"
        placeholder="Ask Claude Code… (Enter to send, Escape to stop)"
        rows={3}
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) send(e)
        }}
      />
      {busy ? (
        <button type="button" onClick={onStop}>Stop</button>
      ) : (
        <button disabled={disabled || !input.trim()}>Send</button>
      )}
    </form>
  )
}
