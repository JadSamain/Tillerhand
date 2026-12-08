import { useEffect, useState } from 'react'
import Composer from './Composer.jsx'
import History from './History.jsx'
import ProjectPicker from './ProjectPicker.jsx'
import Thread from './Thread.jsx'
import { useConversation } from './useConversation.js'

const STORED_CWD = 'tillerhand.cwd'
const STORED_MODEL = 'tillerhand.model'
const STORED_EFFORT = 'tillerhand.effort'

export default function App() {
  const [cwd, setCwd] = useState(() => localStorage.getItem(STORED_CWD))
  const [resumeId, setResumeId] = useState(null)
  const [showHistory, setShowHistory] = useState(false)
  const [model, setModel] = useState(() => localStorage.getItem(STORED_MODEL) ?? '')
  const [effort, setEffort] = useState(() => localStorage.getItem(STORED_EFFORT) ?? '')
  const { status, messages, notices, info, untrusted, send, stop, mode, answer, setMode, restart, trustAndOpen } =
    useConversation(cwd, resumeId, { model, effort })
  // Fixed once the conversation has a message: the selectors then show what it was started with.
  const locked = messages.length > 0
  const lockedTitle = locked ? 'Start a new chat to change' : undefined

  function choice(key, set) {
    return (e) => {
      localStorage.setItem(key, e.target.value)
      set(e.target.value)
    }
  }

  // Remember a folder only once it really opened, so a reload never reopens a folder that failed.
  useEffect(() => {
    if (info) localStorage.setItem(STORED_CWD, info.cwd)
  }, [info])

  function choose(path) {
    if (!path) localStorage.removeItem(STORED_CWD)
    setResumeId(null)
    setShowHistory(false)
    setCwd(path)
  }

  function newChat() {
    setResumeId(null)
    setShowHistory(false)
    restart()
  }

  function resume(id) {
    setShowHistory(false)
    setResumeId(id)
    if (id === resumeId) restart()
  }

  if (!cwd) {
    return (
      <main>
        <header><h1>Tillerhand</h1></header>
        <ProjectPicker onPick={choose} />
      </main>
    )
  }

  if (untrusted) {
    return (
      <main>
        <header><h1>Tillerhand</h1></header>
        <section className="trust" role="alertdialog" aria-labelledby="trust-title">
          <h2 id="trust-title">Do you trust this folder?</h2>
          <code>{untrusted}</code>
          <p>Its Claude Code settings can run scripts (hooks) and pre-approve actions as soon as it opens.</p>
          <div>
            <button type="button" onClick={trustAndOpen}>Trust and open</button>
            <button type="button" onClick={() => choose(null)}>Cancel</button>
          </div>
        </section>
      </main>
    )
  }

  const failedToOpen = status === 'closed' && !info

  return (
    <main>
      <header>
        <h1>Tillerhand</h1>
        <code className="cwd" title={info?.cwd ?? cwd}>{info?.cwd ?? cwd}</code>
        {mode && (
          <label className="mode">
            Mode{' '}
            <select value={mode} disabled={status === 'closed'} onChange={(e) => setMode(e.target.value)}>
              <option value="default">Normal</option>
              <option value="acceptEdits">Accept edits</option>
              <option value="plan">Plan</option>
            </select>
          </label>
        )}
        <label className="mode" title={lockedTitle}>
          Model{' '}
          <select value={locked ? info?.model ?? '' : model} disabled={locked} onChange={choice(STORED_MODEL, setModel)}>
            <option value="">Default</option>
            <option value="opus">Opus</option>
            <option value="sonnet">Sonnet</option>
            <option value="haiku">Haiku</option>
          </select>
        </label>
        <label className="mode" title={lockedTitle}>
          Effort{' '}
          <select value={locked ? info?.effort ?? '' : effort} disabled={locked} onChange={choice(STORED_EFFORT, setEffort)}>
            <option value="">Default</option>
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
            <option value="xhigh">Extra high</option>
            <option value="max">Max</option>
          </select>
        </label>
        <button type="button" aria-pressed={showHistory} disabled={status === 'busy'} title={status === 'busy' ? 'Stop the reply first' : undefined}
          onClick={() => setShowHistory((v) => !v)}>History</button>
        {!failedToOpen && <button type="button" onClick={newChat}>New chat</button>}
        <button type="button" onClick={() => choose(null)}>Change folder</button>
      </header>
      {info?.ignored_setting && (
        <p className="notice">Normal mode: your "{info.ignored_setting}" default is not used in Tillerhand.</p>
      )}
      {notices.length > 0 && (
        <details className="warnings">
          <summary>Claude Code warnings ({notices.length})</summary>
          <pre>{notices.join('\n')}</pre>
        </details>
      )}
      {showHistory ? (
        <History cwd={info?.cwd ?? cwd} onPick={resume} />
      ) : (
        <>
          <Thread messages={messages} busy={status === 'busy'} onAnswer={answer} />
          {failedToOpen ? (
            <p><button type="button" onClick={() => choose(null)}>Back to folders</button></p>
          ) : (
            <Composer onSend={send} onStop={stop} busy={status === 'busy'} disabled={status !== 'idle'} />
          )}
        </>
      )}
    </main>
  )
}
