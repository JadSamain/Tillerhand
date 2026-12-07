import { useState } from 'react'

export default function Composer({ onSend, disabled }) {
  const [input, setInput] = useState('')

  function send(e) {
    e.preventDefault()
    const message = input.trim()
    if (!message || disabled) return
    setInput('')
    onSend(message)
  }

  return (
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
      <button disabled={disabled || !input.trim()}>Send</button>
    </form>
  )
}
