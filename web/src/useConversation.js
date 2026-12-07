import { useLayoutEffect, useRef, useState } from 'react'

// One WebSocket per conversation; the UI only knows the JSON event protocol, never SDK types.
export function useConversation(cwd) {
  const [status, setStatus] = useState('closed')
  const [messages, setMessages] = useState([])
  const [info, setInfo] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [untrusted, setUntrusted] = useState(null)
  // The folder the user agreed to trust in Tillerhand; never saved, like nothing is written to Claude Code's config.
  const [trustedCwd, setTrustedCwd] = useState(null)
  const socket = useRef(null)

  const updateReply = (change) =>
    setMessages((list) => [...list.slice(0, -1), change(list.at(-1))])

  // An error goes on the last reply, or on a new one if Claude has not replied yet.
  const fail = (message) =>
    setMessages((list) =>
      list.at(-1)?.role === 'Claude'
        ? [...list.slice(0, -1), { ...list.at(-1), error: [list.at(-1).error, message].filter(Boolean).join('\n') }]
        : [...list, { role: 'Claude', text: '', error: message }],
    )

  // Layout effect: reset before paint, so a new folder never flashes the previous one's state.
  useLayoutEffect(() => {
    if (!cwd) return
    setMessages([])
    setInfo(null)
    setUntrusted(null)
    setStatus('connecting')
    const ws = new WebSocket(`ws://${location.host}/api/ws`)
    socket.current = ws
    let leaving = false
    let started = false
    const trust = trustedCwd === cwd
    ws.onopen = () => ws.send(JSON.stringify({ type: 'start', cwd, ...(trust && { trust }) }))
    ws.onmessage = ({ data }) => {
      const event = JSON.parse(data)
      if (event.type === 'started') {
        started = true
        setInfo(event)
        setStatus('idle')
      } else if (event.type === 'untrusted') {
        leaving = true // the server closes the socket next; that is expected
        setUntrusted(event.cwd)
        setStatus('closed')
      } else if (event.type === 'text') {
        updateReply((m) => ({ ...m, text: m.text + event.text }))
      } else if (event.type === 'result') {
        updateReply((m) => ({ ...m, done: true, error: event.error ?? m.error, denied: event.denied.join(', ') }))
        setStatus('idle')
      } else if (event.type === 'error') {
        fail(event.message)
        setStatus((s) => (s === 'busy' ? 'idle' : s))
      }
    }
    ws.onclose = () => {
      if (leaving) return
      setStatus('closed')
      fail(started ? 'Connection to Claude Code closed. Start a new chat to continue.' : 'This folder could not be opened.')
    }
    return () => {
      leaving = true
      ws.close()
    }
  }, [cwd, attempt, trustedCwd])

  function send(text) {
    if (status !== 'idle') return
    socket.current.send(JSON.stringify({ type: 'message', text }))
    setMessages((list) => [...list, { role: 'You', text }, { role: 'Claude', text: '' }])
    setStatus('busy')
  }

  return {
    status, messages, info, untrusted, send,
    restart: () => setAttempt((a) => a + 1),
    trustAndOpen: () => setTrustedCwd(cwd),
  }
}
