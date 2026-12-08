import { useEffect, useRef, useState } from 'react'
import { checkTotal, readAttachment } from './attachments.js'

export default function Composer({ onSend, onStop, busy, disabled }) {
  const [input, setInput] = useState('')
  const [files, setFiles] = useState([])
  const [error, setError] = useState(null)
  const picker = useRef(null)

  // Escape stops a running reply wherever the focus is.
  useEffect(() => {
    if (!busy) return
    const onKey = (e) => { if (e.key === 'Escape') onStop() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onStop])

  async function attach(list) {
    setError(null)
    try {
      const next = [...files, ...await Promise.all([...list].map(readAttachment))]
      const problem = checkTotal(next)
      if (problem) setError(problem)
      else setFiles(next)
    } catch (e) {
      setError(e.message)
    }
  }

  function send(e) {
    e.preventDefault()
    const message = input.trim()
    if ((!message && !files.length) || disabled || busy) return
    setInput('')
    setFiles([])
    setError(null)
    onSend(message, files)
  }

  return (
    <form
      onSubmit={send}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault()
        if (e.dataTransfer.files.length) attach(e.dataTransfer.files)
      }}
    >
      {files.length > 0 && (
        <ul className="chips" aria-label="Attached files">
          {files.map((f, i) => (
            <li key={i}>
              {f.type === 'image' && <img src={`data:${f.media_type};base64,${f.data}`} alt="" />}
              {f.name}
              <button type="button" aria-label={`Remove ${f.name}`}
                onClick={() => { setFiles(files.filter((_, j) => j !== i)); setError(null) }}>×</button>
            </li>
          ))}
        </ul>
      )}
      <textarea
        aria-label="Message"
        placeholder="Ask Claude Code… (Enter to send, Escape to stop)"
        rows={3}
        value={input}
        onChange={(e) => { setInput(e.target.value); setError(null) }}
        onPaste={(e) => {
          // Only pasted files become attachments; pasted text is left to the textarea.
          if (!e.clipboardData.files.length) return
          e.preventDefault()
          attach(e.clipboardData.files)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) send(e)
        }}
      />
      <input ref={picker} type="file" multiple hidden onChange={(e) => { attach(e.target.files); e.target.value = '' }} />
      <button type="button" onClick={() => picker.current.click()}>Attach</button>
      {busy ? (
        <button type="button" onClick={onStop}>Stop</button>
      ) : (
        <button disabled={disabled || (!input.trim() && !files.length)}>Send</button>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  )
}
