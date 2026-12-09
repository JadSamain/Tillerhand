import { useLayoutEffect, useRef, useState } from 'react'
import { withoutTerminal } from './commands.js'
import { addUserMessage, answerPermission, applyEvent, isTurnOver } from './events.js'
import { closedMessage, loadError } from './launch.js'

const MAX_NOTICES = 200
const STORED_TERMINAL = 'tillerhand.terminalCommands'

// Claude Code names its terminal-only commands only with the first reply: the list seen last time is used before
// that. So the very first conversation in a browser can still offer them until its first reply.
function savedTerminalCommands() {
  try {
    const list = JSON.parse(localStorage.getItem(STORED_TERMINAL))
    return Array.isArray(list) ? list.filter((c) => typeof c === 'string') : []
  } catch {
    return []
  }
}

// One WebSocket per conversation; the UI only knows the JSON event protocol, never SDK types.
// With resumeId, the past conversation is loaded first, then continued. model and effort ('' = the user's default)
// are what a conversation starts with; effort is then fixed (changing it starts it again), the model is changed
// with setModel.
export function useConversation(cwd, resumeId, { model, effort } = {}) {
  const [status, setStatus] = useState('closed')
  const [messages, setMessages] = useState([])
  const [notices, setNotices] = useState([])
  const [info, setInfo] = useState(null)
  const [commands, setCommands] = useState([])
  const [files, setFiles] = useState([]) // the folder's files, for @ mentions
  // The message the server refused, given back to the composer to fix.
  const [refused, setRefused] = useState(null)
  const sent = useRef(null)
  const [mode, setModeState] = useState(null)
  const [currentModel, setCurrentModel] = useState(null) // null: the user's default
  // Read when the socket opens, so choosing a model never restarts the conversation.
  const startModel = useRef(model)
  startModel.current = model
  const [attempt, setAttempt] = useState(0)
  const [untrusted, setUntrusted] = useState(null)
  // The folder the user agreed to trust in Tillerhand; never saved, like nothing is written to Claude Code's config.
  const [trustedCwd, setTrustedCwd] = useState(null)
  const socket = useRef(null)

  const fail = (message) => setMessages((list) => applyEvent(list, { type: 'error', message }))

  // Layout effect: reset before paint, so a new folder never flashes the previous one's state.
  useLayoutEffect(() => {
    if (!cwd) return
    setMessages([])
    setNotices([])
    setInfo(null)
    setCommands([])
    setFiles([])
    setRefused(null)
    setModeState(null)
    setCurrentModel(null)
    setUntrusted(null)
    setStatus('connecting')
    let leaving = false
    let started = false
    let received = false
    let ws = null
    const trust = trustedCwd === cwd
    // Claude Code's cost is a running total for the session, carried over on resume: a reply costs the difference
    // from the previous result. A resumed conversation's earlier total is unknown, so its first reply shows no cost.
    let lastTotal = resumeId ? null : 0

    // The folder's files, for @ mentions; on failure the list stays as it was (none at first: no @ menu).
    let openedCwd = cwd // the server's resolved path, once started
    function loadFiles() {
      fetch(`/api/files?cwd=${encodeURIComponent(openedCwd)}`)
        .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then((data) => { if (!leaving) setFiles(data.files) }, () => {})
    }

    function open() {
      ws = new WebSocket(`ws://${location.host}/api/ws`)
      socket.current = ws
      ws.onopen = () =>
        ws.send(JSON.stringify({ type: 'start', cwd, ...(trust && { trust }), ...(resumeId && { resume: resumeId }),
          ...(startModel.current && { model: startModel.current }), ...(effort && { effort }) }))
      ws.onmessage = ({ data }) => {
        received = true
        const event = JSON.parse(data)
        if (event.type === 'started') {
          started = true
          setInfo(event)
          // ready's list replaces it with the first reply
          setCommands(withoutTerminal(event.slash_commands ?? [], savedTerminalCommands()))
          setModeState(event.permission_mode)
          setCurrentModel(event.model ?? null)
          setStatus('idle')
          openedCwd = event.cwd
          loadFiles()
        } else if (event.type === 'ready') {
          setCommands(event.slash_commands ?? [])
          localStorage.setItem(STORED_TERMINAL, JSON.stringify(event.terminal_commands ?? []))
        } else if (event.type === 'mode_changed') {
          setModeState(event.permission_mode)
        } else if (event.type === 'model_changed') {
          setCurrentModel(event.model ?? null)
        } else if (event.type === 'untrusted') {
          leaving = true // the server closes the socket next; that is expected
          setUntrusted(event.cwd)
          setStatus('closed')
        } else if (event.type === 'reply_started') {
          // Claude Code replies on its own (a background command ended): show Stop until its result.
          setStatus((s) => (s === 'idle' ? 'busy' : s))
        } else if (event.type === 'notice') {
          setNotices((list) => [...list, event.text].slice(-MAX_NOTICES))
        } else if (event.type === 'result') {
          loadFiles() // Claude may have added files
          const total = event.cost_usd
          const cost = typeof total === 'number' && lastTotal !== null ? Math.max(0, total - lastTotal) : null
          if (typeof total === 'number') lastTotal = total
          setMessages((list) => applyEvent(list, { ...event, cost_usd: cost }))
          setStatus((s) => (s === 'busy' ? 'idle' : s))
        } else {
          setMessages((list) => applyEvent(list, event))
          if (event.type === 'error' && event.refused_message) setRefused(sent.current)
          // A refused request ("a reply is already running") leaves the running reply, and its Stop button, in place.
          if (isTurnOver(event)) setStatus((s) => (s === 'busy' ? 'idle' : s))
        }
      }
      ws.onclose = ({ code }) => {
        if (leaving) return
        setStatus('closed')
        fail(closedMessage(code, received, started))
      }
    }

    if (resumeId) {
      fetch(`/api/sessions/${encodeURIComponent(resumeId)}?cwd=${encodeURIComponent(cwd)}`)
        .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then(
          (history) => {
            if (leaving) return
            setMessages(history)
            open()
          },
          (status) => {
            if (leaving) return
            setStatus('closed')
            fail(loadError(status, 'This conversation could not be loaded.'))
          },
        )
    } else {
      open()
    }
    return () => {
      leaving = true
      ws?.close()
    }
  }, [cwd, resumeId, attempt, trustedCwd, effort])

  // attachments: from readAttachment in attachments.js.
  function send(text, attachments = []) {
    if (status !== 'idle') return
    sent.current = { text, attachments }
    socket.current.send(JSON.stringify({ type: 'message', text, ...(attachments.length && { attachments }) }))
    setMessages((list) => addUserMessage(list, text, attachments.map((a) => a.name)))
    setStatus('busy')
  }

  function stop() {
    if (status === 'busy') socket.current.send(JSON.stringify({ type: 'stop' }))
  }

  const isOpen = () => socket.current?.readyState === WebSocket.OPEN

  // payload: {allow, message?, mode?, answers?}. The card waits ('sending') until the server closes the
  // request (answered, or timeout if the answer came too late) or refuses the answer.
  function answer(id, payload) {
    if (!isOpen()) return
    socket.current.send(JSON.stringify({ type: 'permission', id, ...payload }))
    setMessages((list) => answerPermission(list, id, payload.allow ? 'allowed' : 'denied'))
  }

  // The selector follows the server: mode changes only when mode_changed comes back.
  function setMode(permissionMode) {
    if (isOpen()) socket.current.send(JSON.stringify({ type: 'mode', permission_mode: permissionMode }))
  }

  // Like the mode, the selector follows the server: the model changes only when model_changed comes back.
  // newModel: 'opus', 'sonnet', 'haiku', or null for the user's default.
  function setModel(newModel) {
    if (isOpen()) socket.current.send(JSON.stringify({ type: 'model', model: newModel }))
  }

  return {
    status, messages, notices, info, commands, files, refused, untrusted, send, stop, mode, answer, setMode,
    model: currentModel, setModel,
    restart: () => setAttempt((a) => a + 1),
    trustAndOpen: () => setTrustedCwd(cwd),
  }
}
