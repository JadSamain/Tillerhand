import { useEffect, useRef, useState } from 'react'
import { checkTotal, readAttachment } from './attachments.js'
import { completeCommand, matchCommands } from './commands.js'
import { completeMention, matchFiles, mentionAt } from './mentions.js'

// restore: a message the server refused, put back to be fixed. folderFiles: the conversation folder's files, for @.
export default function Composer({ onSend, onStop, busy, disabled, commands = [], folderFiles = [], restore }) {
  const [input, setInput] = useState('')
  const [files, setFiles] = useState([])
  const [error, setError] = useState(null)
  const [reading, setReading] = useState(0) // attachments still being read: sending waits for them
  const picker = useRef(null)
  const textarea = useRef(null)
  const [caret, setCaret] = useState(0)
  const [highlight, setHighlight] = useState(0)
  const [menuClosed, setMenuClosed] = useState(false) // Escape closes the menu until the input changes
  // One menu: the @ file under the caret, else the / commands.
  const mention = mentionAt(input, caret)
  const matches = busy || menuClosed ? [] : mention ? matchFiles(folderFiles, mention.query) : matchCommands(commands, input)
  const menuOpen = matches.length > 0
  const active = Math.min(highlight, matches.length - 1)

  useEffect(() => {
    if (!restore) return
    setInput(restore.text)
    setCaret(restore.text.length) // the caret of the sent text would reopen a menu inside it
    setFiles(restore.attachments)
  }, [restore])

  // Escape stops a running reply wherever the focus is.
  useEffect(() => {
    if (!busy) return
    const onKey = (e) => { if (e.key === 'Escape') onStop() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onStop])

  async function attach(list) {
    setError(null)
    setReading((n) => n + 1)
    try {
      const added = await Promise.all([...list].map(readAttachment))
      // From the current list: two quick attaches must not overwrite each other.
      setFiles((current) => {
        const problem = checkTotal([...current, ...added])
        setError(problem)
        return problem ? current : [...current, ...added]
      })
    } catch (e) {
      setError(e.message)
    } finally {
      setReading((n) => n - 1)
    }
  }

  function edit(text, at = text.length) {
    setInput(text)
    setCaret(at)
    setHighlight(0)
    setMenuClosed(false)
    setError(null)
  }

  function complete(i) {
    if (!mention) return edit(completeCommand(matches[i]))
    const done = completeMention(input, mention.start, caret, matches[i])
    edit(done.text, done.caret)
    // After React has put the new text in: the caret goes right after the mention, not to the end.
    requestAnimationFrame(() => {
      textarea.current?.setSelectionRange(done.caret, done.caret)
      setCaret(done.caret)
    })
  }

  // With the menu open, Enter and Tab complete the highlighted entry: a half-typed /re is never sent.
  function onKeyDown(e) {
    if (e.nativeEvent.isComposing) return
    if (menuOpen && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault()
      setHighlight((active + (e.key === 'ArrowDown' ? 1 : matches.length - 1)) % matches.length)
    } else if (menuOpen && ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab')) {
      e.preventDefault()
      complete(active)
    } else if (menuOpen && e.key === 'Escape') {
      e.preventDefault()
      setMenuClosed(true)
    } else if (e.key === 'Enter' && !e.shiftKey) {
      send(e)
    }
  }

  function send(e) {
    e.preventDefault()
    const message = input.trim()
    if ((!message && !files.length) || disabled || busy || reading) return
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
                onClick={() => { setFiles((current) => current.filter((_, j) => j !== i)); setError(null) }}>×</button>
            </li>
          ))}
        </ul>
      )}
      {menuOpen && (
        <ul id="suggestions" className="commands" role="listbox" aria-label={mention ? 'Files' : 'Commands'}>
          {matches.map((name, i) => (
            // mousedown would take the focus from the textarea
            <li key={name} id={`suggestion-${i}`} role="option" aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()} onClick={() => complete(i)}>{mention ? name : `/${name}`}</li>
          ))}
        </ul>
      )}
      <textarea
        ref={textarea}
        aria-label="Message"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={menuOpen}
        aria-controls={menuOpen ? 'suggestions' : undefined}
        aria-activedescendant={menuOpen ? `suggestion-${active}` : undefined}
        placeholder="Ask Claude Code… (Enter to send, Escape to stop)"
        rows={3}
        value={input}
        onChange={(e) => edit(e.target.value, e.target.selectionStart)}
        onKeyUp={(e) => setCaret(e.target.selectionStart)}
        onClick={(e) => setCaret(e.target.selectionStart)}
        onPaste={(e) => {
          // Only pasted files become attachments; pasted text is left to the textarea.
          if (!e.clipboardData.files.length) return
          e.preventDefault()
          attach(e.clipboardData.files)
        }}
        onKeyDown={onKeyDown}
      />
      <input ref={picker} type="file" multiple hidden onChange={(e) => { attach(e.target.files); e.target.value = '' }} />
      <button type="button" onClick={() => picker.current.click()}>Attach</button>
      {busy ? (
        <button type="button" onClick={onStop}>Stop</button>
      ) : (
        <button disabled={disabled || reading > 0 || (!input.trim() && !files.length)}>Send</button>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  )
}
