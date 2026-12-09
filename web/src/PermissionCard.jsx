import { useEffect, useRef, useState } from 'react'
import Markdown from './markdown.js'
import { canAllow, flags, otherParams, shownKeys } from './permissionView.js'

const OUTCOMES = {
  tool: { allowed: 'Allowed', denied: 'Denied' },
  question: { allowed: 'Answered', denied: 'Dismissed' },
  plan: { allowed: 'Approved', denied: 'Kept planning' },
}
const OTHER_STATES = { sending: 'Sending…', expired: 'Expired after 10 minutes', cancelled: 'Cancelled' }

const text = (value) => (typeof value === 'string' ? value : '')
const prefix = (value, sign) => text(value).split('\n').map((line) => `${sign} ${line}`).join('\n')

function Flags({ tool, input }) {
  const list = flags(tool, input)
  const warnings = list.filter((f) => f.warning)
  const badges = list.filter((f) => !f.warning)
  return (
    <>
      {warnings.map((f) => <p key={f.text} className="danger" role="alert">⚠ {f.text}</p>)}
      {badges.length > 0 && <p>{badges.map((f) => <span key={f.text} className="badge">{f.text}</span>)}</p>}
    </>
  )
}

// What will happen, by tool: the command, the edit as -/+ lines, the file to write. Everything else about
// the call is in Flags and "Other parameters", so nothing that changes what runs is hidden.
export function ToolBody({ tool, input }) {
  if (tool === 'Bash') {
    return (
      <>
        {typeof input.description === 'string' && <p>{input.description}</p>}
        {typeof input.command === 'string' && <pre>{input.command}</pre>}
      </>
    )
  }
  if (tool === 'Edit' || tool === 'MultiEdit') {
    const edits = tool === 'Edit' ? [input] : Array.isArray(input.edits) ? input.edits : []
    return (
      <>
        <code>{text(input.file_path)}</code>
        {edits.map((edit, i) => (
          <div key={i}>
            {tool === 'MultiEdit' && <Flags tool="Edit" input={edit} />}
            <pre className="diff">
              <span className="del">{prefix(edit?.old_string, '-')}</span>{'\n'}
              <span className="add">{prefix(edit?.new_string, '+')}</span>
            </pre>
          </div>
        ))}
      </>
    )
  }
  if (tool === 'Write') {
    return (
      <>
        <code>{text(input.file_path)}</code>
        {typeof input.content === 'string' && <pre>{input.content}</pre>}
      </>
    )
  }
  return null
}

function Questions({ id, questions, open, canSend, onAnswer }) {
  const [picks, setPicks] = useState(() => questions.map(() => ({ labels: [], otherOn: false, other: '' })))
  const update = (i, change) => setPicks((all) => all.map((p, j) => (j === i ? { ...p, ...change(p) } : p)))
  const chosen = (p) => [...p.labels, ...(p.otherOn && p.other.trim() ? [p.other.trim()] : [])]
  const ready = canSend && picks.every((p) => chosen(p).length > 0)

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
                <input type={multi ? 'checkbox' : 'radio'} name={`${id}-${i}`} checked={pick.labels.includes(o.label)}
                  onChange={() => toggle(o.label)} />
                {' '}{text(o.label)}{o.description && <small> {text(o.description)}</small>}
              </label>
            ))}
            <label>
              <input type={multi ? 'checkbox' : 'radio'} name={`${id}-${i}`} checked={pick.otherOn}
                onChange={() => update(i, (p) => (multi ? { otherOn: !p.otherOn } : { labels: [], otherOn: true }))} />
              {' '}Other{' '}
              <input type="text" aria-label="Other answer" value={pick.other}
                onChange={(e) => update(i, () => ({ other: e.target.value, otherOn: true, ...(!multi && { labels: [] }) }))} />
            </label>
          </fieldset>
        )
      })}
      {open && (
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
  const open = pending || part.state === 'sending'
  const kind = OUTCOMES[part.requestKind] ? part.requestKind : 'tool'
  const input = part.input && typeof part.input === 'object' ? part.input : {}
  const truncated = part.truncated ?? []
  const allowOk = canAllow(part.tool, truncated)
  const others = otherParams(part.tool, kind, input)
  const deny = () => onAnswer({ allow: false, ...(note.trim() && { message: note.trim() }) })

  // A new request must not take over what the user is typing, nor put the focus on an approving button:
  // the card itself gets the focus, so the keyboard reaches its controls next.
  useEffect(() => {
    if (!pending) return
    const active = document.activeElement
    const typing = active && (active.isContentEditable || active.tagName === 'TEXTAREA' ||
      (active.tagName === 'INPUT' && !['radio', 'checkbox', 'button', 'submit', 'reset'].includes(active.type)))
    if (!typing) card.current?.focus()
  }, [])

  const noteField = (
    <input type="text" className="note" placeholder="Note for Claude (optional)" aria-label="Note for Claude"
      maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
  )

  const rules = Array.isArray(part.session_rules) ? part.session_rules : []
  let heading, body, actions, rulesLine
  if (kind === 'question') {
    heading = 'Claude has a question'
    body = <Questions id={part.id} questions={Array.isArray(input.questions) ? input.questions : []} open={open}
      canSend={allowOk} onAnswer={onAnswer} />
  } else if (kind === 'plan') {
    heading = 'Claude has a plan'
    body = typeof input.plan === 'string' && <Markdown text={input.plan} />
    actions = (
      <>
        <button type="button" disabled={!allowOk} onClick={() => onAnswer({ allow: true, mode: 'default' })}>Approve, normal mode</button>
        <button type="button" disabled={!allowOk} onClick={() => onAnswer({ allow: true, mode: 'acceptEdits' })}>Approve, accept edits</button>
        <button type="button" onClick={deny}>Keep planning</button>
        {noteField}
      </>
    )
  } else {
    heading = part.title || `Claude wants to use ${part.tool}`
    body = (
      <>
        <Flags tool={part.tool} input={input} />
        <ToolBody tool={part.tool} input={input} />
      </>
    )
    actions = (
      <>
        <button type="button" disabled={!allowOk} onClick={() => onAnswer({ allow: true })}>Allow</button>
        {rules.length > 0 && (
          <button type="button" disabled={!allowOk} title={`Until this chat ends: ${rules.join(', ')}`}
            onClick={() => onAnswer({ allow: true, for_session: true })}>Allow for this chat</button>
        )}
        <button type="button" onClick={deny}>Deny</button>
        {noteField}
      </>
    )
    // Kept in Claude Code's session only: nothing is written to its settings.
    rulesLine = rules.length > 0 && <p className="muted">For this chat: <code>{rules.join(', ')}</code></p>
  }

  const fields = truncated.join(', ')
  return (
    <div className={`permission ${part.state}`} ref={card} tabIndex={-1} role="group" aria-label={heading}>
      <strong>{heading}</strong>
      {part.description && <p>{part.description}</p>}
      {part.reason && <p className="muted">{part.reason}</p>}
      {part.blocked_path && <p>Path: <code>{part.blocked_path}</code></p>}
      <fieldset className="plain" disabled={!pending}>
        {body}
        {Object.keys(others).length > 0 && (
          <>
            <p>{shownKeys(part.tool, kind).size > 0 ? 'Other parameters' : 'Input'}</p>
            <pre>{JSON.stringify(others, null, 2)}</pre>
          </>
        )}
        {open && truncated.length > 0 && (
          <p className="danger" role="alert">
            {allowOk ? `Part of this request is not shown: ${fields}.`
              : `This request is too large to review here (not shown: ${fields}). You can only deny it.`}
          </p>
        )}
        {part.error && <p className="error">{part.error}</p>}
        {open && actions && <div className="actions">{actions}</div>}
        {open && rulesLine}
      </fieldset>
      {!pending && <p className="outcome">{OUTCOMES[kind][part.state] ?? OTHER_STATES[part.state]}</p>}
    </div>
  )
}
