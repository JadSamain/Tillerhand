// Pure reducer from server events to the thread: a reply is an ordered list of parts (text, tool, permission).

// names: the attached files, shown by name only (the thread keeps no image data).
export function addUserMessage(messages, text, names = []) {
  const parts = [...(text ? [{ kind: 'text', text }] : []), ...names.map((name) => ({ kind: 'file', name }))]
  return [...messages, { role: 'You', parts }, { role: 'Claude', parts: [] }]
}

// The newest permission request still waiting for the user's answer, or null.
export const newestPendingPermission = (messages) =>
  messages.flatMap((m) => m.parts).findLast((p) => p.kind === 'permission' && p.state === 'pending')?.id ?? null

// refused_message: the server refused the message just sent, so no reply started.
export const isTurnOver = (event) =>
  event.type === 'result' || (event.type === 'error' && Boolean(event.ends_turn || event.refused_message))

// Tools still running when the turn ends will never get a result; requests still open will never be answered.
const closeTools = (parts, status) => parts.map((p) =>
  p.kind === 'tool' && p.status === 'running' ? { ...p, status }
    : p.kind === 'permission' && (p.state === 'pending' || p.state === 'sending') ? { ...p, state: 'cancelled' } : p)

const hasPermission = (m, id) => m.parts.some((p) => p.kind === 'permission' && p.id === id)

const updatePermission = (messages, id, change) => messages.map((m) => (hasPermission(m, id)
  ? { ...m, parts: m.parts.map((p) => (p.kind === 'permission' && p.id === id ? change(p) : p)) }
  : m))

// A card is final only once the server closed its request; 'answered' means as the user sent it.
const closedState = (reason, part) =>
  reason === 'answered' ? part.sent ?? 'cancelled' : reason === 'timeout' ? 'expired' : 'cancelled'

// The user answered a card ('allowed' or 'denied'): it waits for the server, buttons disabled.
export const answerPermission = (messages, id, sent) =>
  updatePermission(messages, id, ({ error, ...p }) => ({ ...p, state: 'sending', sent }))

// Denials the user made on a card are already shown there; others (settings rules, Stop) stay listed.
function blocked(reply, event) {
  const onCards = new Set(reply.parts.filter((p) => p.kind === 'permission' && p.state === 'denied').map((p) => p.tool_use_id))
  const ids = Object.entries(event.denied_ids ?? {})
  return (event.denied ?? []).filter((name) => {
    const mine = ids.filter(([, tool]) => tool === name)
    return mine.length === 0 || mine.some(([id]) => !onCards.has(id))
  })
}

const sameAsLastText = (reply, error) => {
  const last = reply.parts.at(-1)
  return last?.kind === 'text' && last.text.trim() === String(error).trim()
}

const lastIsReply = (messages) => messages.at(-1)?.role === 'Claude'
const replyRunning = (messages) => lastIsReply(messages) && !messages.at(-1).done

// After a finished reply, what comes next is a new one: Claude Code also replies on its own (a background command ended).
function updateReply(messages, change) {
  if (!replyRunning(messages)) messages = [...messages, { role: 'Claude', parts: [] }]
  return [...messages.slice(0, -1), change(messages.at(-1))]
}

export function applyEvent(messages, event) {
  switch (event.type) {
    case 'text':
      return updateReply(messages, (reply) => {
        const last = reply.parts.at(-1)
        return last?.kind === 'text'
          ? { ...reply, parts: [...reply.parts.slice(0, -1), { ...last, text: last.text + event.text }] }
          : { ...reply, parts: [...reply.parts, { kind: 'text', text: event.text }] }
      })
    case 'tool':
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: [...reply.parts, {
          kind: 'tool', id: event.id, name: event.name, summary: event.summary, status: 'running', output: '',
          ...(event.file_path && { file_path: event.file_path, edit: event.edit }),
        }],
      }))
    case 'tool_result':
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: reply.parts.map((p) =>
          p.kind === 'tool' && p.id === event.id ? { ...p, status: event.is_error ? 'error' : 'done', output: event.output } : p),
      }))
    case 'permission_request':
      return updateReply(messages, (reply) => {
        const part = {
          kind: 'permission', id: event.id, tool: event.tool, requestKind: event.kind, summary: event.summary,
          input: event.input, title: event.title, description: event.description, reason: event.reason,
          blocked_path: event.blocked_path, truncated: event.truncated ?? [], tool_use_id: event.tool_use_id,
          session_rules: event.session_rules ?? [],
        }
        const early = reply.earlyClosed?.[event.id]
        return { ...reply, parts: [...reply.parts, { ...part, state: early ? closedState(early, part) : 'pending' }] }
      })
    case 'permission_closed':
      if (messages.some((m) => hasPermission(m, event.id))) {
        return updatePermission(messages, event.id, (p) => ({ ...p, state: closedState(event.reason, p) }))
      }
      // Its request has not arrived yet: remember the close for it.
      return updateReply(messages, (reply) => ({ ...reply, earlyClosed: { ...reply.earlyClosed, [event.id]: event.reason } }))
    case 'result':
      if (!replyRunning(messages)) return messages
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: closeTools(reply.parts, event.stopped ? 'stopped' : 'done'),
        done: true,
        stopped: Boolean(event.stopped),
        denied: blocked(reply, event),
        usage: event.usage ?? null,
        cost: event.cost_usd ?? null,
        // A stopped turn ends with an "error" result from Claude Code; it is not one for the user. An API error
        // already came as the reply's text: it is shown once.
        ...(event.error && !event.stopped && !sameAsLastText(reply, event.error) && { error: event.error }),
      }))
    case 'error':
      // A refused answer: that card is open again, with the error on it.
      if (event.permission_id && !event.ends_turn) {
        return updatePermission(messages, event.permission_id,
          (p) => (p.state === 'sending' ? { ...p, state: 'pending', error: event.message } : p))
      }
      return lastIsReply(messages)
        ? updateReply(messages, (reply) => ({
          ...reply,
          parts: event.ends_turn ? closeTools(reply.parts, 'done') : reply.parts,
          error: [reply.error, event.message].filter(Boolean).join('\n'),
        }))
        : [...messages, { role: 'Claude', parts: [], error: event.message }]
    default:
      return messages
  }
}
