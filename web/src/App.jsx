import { useEffect, useState } from 'react'
import ChangedFiles from './ChangedFiles.jsx'
import { changedFiles } from './changedFiles.js'
import { newestPendingPermission } from './events.js'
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
  const [panel, setPanel] = useState(null) // 'history' or 'files', shown in place of the thread
  const [model, setModel] = useState(() => localStorage.getItem(STORED_MODEL) ?? '')
  const [effort, setEffort] = useState(() => localStorage.getItem(STORED_EFFORT) ?? '')
  const { status, messages, notices, info, commands, files: folderFiles, refused, untrusted, send, stop, mode, answer, setMode,
    model: currentModel, setModel: changeModel, restart, trustAndOpen } =
    useConversation(cwd, resumeId, { model, effort })
  // Fixed once the conversation has a message: the selector then shows what it was started with.
  const locked = messages.length > 0
  const lockedTitle = locked ? 'Start a new chat to change' : undefined
  const files = changedFiles(messages)
  // A new request needs its answer in the thread: Claude waits, and denies it after 10 minutes.
  const pendingPermission = newestPendingPermission(messages)
  useEffect(() => {
    if (pendingPermission) setPanel(null)
  }, [pendingPermission])
  const toggle = (name) => setPanel((p) => (p === name ? null : name))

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
    setPanel(null)
    setCwd(path)
  }

  function newChat() {
    setResumeId(null)
    setPanel(null)
    restart()
  }

  function resume(id) {
    setPanel(null)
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
        <label className="mode" title={status === 'busy' ? 'Wait for the reply to finish' : undefined}>
          Model{' '}
          <select value={status === 'idle' ? currentModel ?? '' : model} disabled={status === 'busy' || status === 'connecting'}
            onChange={(e) => {
              choice(STORED_MODEL, setModel)(e)
              // A conversation that failed to open starts again with the new model.
              if (status === 'idle') changeModel(e.target.value || null)
              else restart()
            }}>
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
        {files.length > 0 && (
          <button type="button" aria-pressed={panel === 'files'} onClick={() => toggle('files')}>Files changed ({files.length})</button>
        )}
        <button type="button" aria-pressed={panel === 'history'} disabled={status === 'busy'} title={status === 'busy' ? 'Stop the reply first' : undefined}
          onClick={() => toggle('history')}>History</button>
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
      {panel === 'history' ? (
        <History cwd={info?.cwd ?? cwd} onPick={resume} />
      ) : panel === 'files' && files.length > 0 ? (
        <ChangedFiles files={files} cwd={info?.cwd ?? cwd} git={Boolean(info?.git)} />
      ) : (
        <Thread messages={messages} busy={status === 'busy'} onAnswer={answer} />
      )}
      {/* Below any panel, so a draft and its attachments survive opening one. */}
      {failedToOpen ? (
        <p><button type="button" onClick={() => choose(null)}>Back to folders</button></p>
      ) : (
        <Composer onSend={(text, attachments) => { setPanel(null); send(text, attachments) }} onStop={stop}
          busy={status === 'busy'} disabled={status !== 'idle'} commands={commands} folderFiles={folderFiles} restore={refused} />
      )}
    </main>
  )
}
