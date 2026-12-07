import { useEffect, useRef, useState } from 'react'
import Markdown from './markdown.js'

const OUTCOMES = { allowed: 'Allowed', denied: 'Denied', expired: 'Expired after 10 minutes', cancelled: 'Cancelled' }

const text = (value) => (typeof value === 'string' ? value : '')
const prefix = (value, sign) => text(value).split('\n').map((line) => `${sign} ${line}`).join('\n')

// What will happen, by tool: the command, the edit as -/+ lines, the file to write, or the raw input.
function ToolBody({ tool, input }) {
  if (tool === 'Bash') {
    return (
      <>
        {input.description && <p>{text(input.description)}</p>}
        <pre>{text(input.command)}</pre>
      </>
    )
  }
  if (tool === 'Edit' || tool === 'MultiEdit') {
    const edits = tool === 'Edit' ? [input] : Array.isArray(input.edits) ? input.edits : []
    return (
      <>
        <code>{text(input.file_path)}</code>
        {edits.map((edit, i) => (
          <pre key={i} className="diff">
            <span className="del">{prefix(edit?.old_string, '-')}</span>{'\n'}
            <span className="add">{prefix(edit?.new_string, '+')}</span>
          </pre>
        ))}
      </>
    )
  }
  if (tool === 'Write') {
    return (
      <>
        <code>{text(input.file_path)}</code>
        <pre>{text(input.content)}</pre>
      </>
    )
  }
  return <pre>{JSON.stringify(input, null, 2)}</pre>
}

function Questions({ questions, pending, onAnswer }) {
  const [picks, setPicks] = useState(() => questions.map(() => ({ labels: [], otherOn: false, other: '' })))
  const update = (i, change) => setPicks((all) => all.map((p, j) => (j === i ? { ...p, ...change(p) } : p)))
  const chosen = (p) => [...p.labels, ...(p.otherOn && p.other.trim() ? [p.other.trim()] : [])]
  const ready = picks.every((p) => chosen(p).length > 0)

  function send() {
    const answers = Object.fromEntries(questions.map((q, i) => [q.question, q.multiSelect ? chosen(picks[i]) : chosen(picks[i])[0]]))
    onAnswer({ allow: true, answers })
  }

  return (
    <>
      {questions.map((q, i) => {
        const multi = Boolean(q.multiSelect)
        const pick = picks[i]
        const toggle = (label) => update(i, (p) => (multi
          ? { labels: p.labels.includes(label) ? p.labels.filter((l) => l !== label) : [...p.labels, label] }
          : { labels: [label], otherOn: false }))
        return (
          <fieldset key={i}>
            <legend>{text(q.header)}</legend>
            <p>{text(q.question)}</p>
            {(Array.isArray(q.options) ? q.options : []).map((o, j) => (
              <label key={j}>
                <input type={multi ? 'checkbox' : 'radio'} name={`q${i}`} checked={pick.labels.includes(o.label)}
                  onChange={() => toggle(o.label)} />
                {' '}{text(o.label)}{o.description && <small> {text(o.description)}</small>}
              </label>
            ))}
            <label>
              <input type={multi ? 'checkbox' : 'radio'} name={`q${i}`} checked={pick.otherOn}
                onChange={() => update(i, (p) => (multi ? { otherOn: !p.otherOn } : { labels: [], otherOn: true }))} />
              {' '}Other{' '}
              <input type="text" aria-label="Other answer" value={pick.other}
                onChange={(e) => update(i, () => ({ other: e.target.value, otherOn: true, ...(!multi && { labels: [] }) }))} />
            </label>
          </fieldset>
        )
      })}
      {pending && (
        <div className="actions">
          <button type="button" disabled={!ready} onClick={send}>Send answers</button>
          <button type="button" onClick={() => onAnswer({ allow: false })}>Dismiss</button>
        </div>
      )}
    </>
  )
}

export default function PermissionCard({ part, onAnswer }) {
  const [note, setNote] = useState('')
  const card = useRef(null)
  const pending = part.state === 'pending'
  const input = part.input && typeof part.input === 'object' ? part.input : {}
  const deny = () => onAnswer({ allow: false, ...(note.trim() && { message: note.trim() }) })

  // A new request takes the focus, so it can be answered from the keyboard.
  useEffect(() => {
    if (pending) card.current?.querySelector(part.requestKind === 'question' ? 'input' : 'button')?.focus()
  }, [])

  const noteField = (
    <input type="text" className="note" placeholder="Note for Claude (optional)" aria-label="Note for Claude"
      maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
  )

  let heading, body, actions
  if (part.requestKind === 'question') {
    heading = 'Claude has a question'
    body = <Questions questions={Array.isArray(input.questions) ? input.questions : []} pending={pending} onAnswer={onAnswer} />
  } else if (part.requestKind === 'plan') {
    heading = 'Claude has a plan'
    body = typeof input.plan === 'string' ? <Markdown text={input.plan} /> : <pre>{JSON.stringify(input, null, 2)}</pre>
    actions = (
      <>
        <button type="button" onClick={() => onAnswer({ allow: true, mode: 'default' })}>Approve, normal mode</button>
        <button type="button" onClick={() => onAnswer({ allow: true, mode: 'acceptEdits' })}>Approve, accept edits</button>
        <button type="button" onClick={deny}>Keep planning</button>
        {noteField}
      </>
    )
  } else {
    heading = part.title || `Claude wants to use ${part.tool}`
    body = <ToolBody tool={part.tool} input={input} />
    actions = (
      <>
        <button type="button" onClick={() => onAnswer({ allow: true })}>Allow</button>
        <button type="button" onClick={deny}>Deny</button>
        {noteField}
      </>
    )
  }

  return (
    <div className={`permission ${part.state}`} ref={card} role="group" aria-label={heading}>
      <strong>{heading}</strong>
      {part.description && <p>{part.description}</p>}
      {part.reason && <p className="muted">{part.reason}</p>}
      {part.blocked_path && <p>Path: <code>{part.blocked_path}</code></p>}
      <fieldset className="plain" disabled={!pending}>
        {body}
        {pending && actions && <div className="actions">{actions}</div>}
      </fieldset>
      {!pending && <p className="outcome">{OUTCOMES[part.state]}</p>}
    </div>
  )
}
