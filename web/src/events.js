// Pure reducer from server events to the thread: a reply is an ordered list of parts (text, tool, permission).

export function addUserMessage(messages, text) {
  return [...messages, { role: 'You', parts: [{ kind: 'text', text }] }, { role: 'Claude', parts: [] }]
}

export const isTurnOver = (event) => event.type === 'result' || (event.type === 'error' && Boolean(event.ends_turn))

// Tools still running when the turn ends will never get a result; requests still pending will never be answered.
const closeTools = (parts, status) => parts.map((p) =>
  p.kind === 'tool' && p.status === 'running' ? { ...p, status }
    : p.kind === 'permission' && p.state === 'pending' ? { ...p, state: 'cancelled' } : p)

const setPermission = (messages, id, state) => messages.map((m) =>
  m.parts.some((p) => p.kind === 'permission' && p.id === id)
    ? { ...m, parts: m.parts.map((p) => (p.kind === 'permission' && p.id === id ? { ...p, state } : p)) }
    : m)

// The user answered a card: 'allowed' or 'denied'.
export const answerPermission = (messages, id, state) => setPermission(messages, id, state)

const lastIsReply = (messages) => messages.at(-1)?.role === 'Claude'

function updateReply(messages, change) {
  if (!lastIsReply(messages)) messages = [...messages, { role: 'Claude', parts: [] }]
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
        parts: [...reply.parts, { kind: 'tool', id: event.id, name: event.name, summary: event.summary, status: 'running', output: '' }],
      }))
    case 'tool_result':
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: reply.parts.map((p) =>
          p.kind === 'tool' && p.id === event.id ? { ...p, status: event.is_error ? 'error' : 'done', output: event.output } : p),
      }))
    case 'permission_request':
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: [...reply.parts, {
          kind: 'permission', id: event.id, tool: event.tool, requestKind: event.kind, summary: event.summary,
          input: event.input, title: event.title, description: event.description, reason: event.reason,
          blocked_path: event.blocked_path, state: 'pending',
        }],
      }))
    case 'permission_closed':
      // The server's word wins, even over a click that raced it.
      return setPermission(messages, event.id, event.reason === 'timeout' ? 'expired' : 'cancelled')
    case 'result':
      return updateReply(messages, (reply) => ({
        ...reply,
        parts: closeTools(reply.parts, event.stopped ? 'stopped' : 'done'),
        done: true,
        stopped: Boolean(event.stopped),
        // Denials the user made on a card are already shown there.
        denied: (event.denied ?? []).filter((name) => !reply.parts.some((p) => p.kind === 'permission' && p.tool === name)),
        // A stopped turn ends with an "error" result from Claude Code; it is not one for the user.
        ...(event.error && !event.stopped && { error: event.error }),
      }))
    case 'error':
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
