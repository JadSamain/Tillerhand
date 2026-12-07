import { useEffect, useState } from 'react'
import Composer from './Composer.jsx'
import ProjectPicker from './ProjectPicker.jsx'
import Thread from './Thread.jsx'
import { useConversation } from './useConversation.js'

const STORED_CWD = 'tillerhand.cwd'

export default function App() {
  const [cwd, setCwd] = useState(() => localStorage.getItem(STORED_CWD))
  const { status, messages, info, untrusted, send, restart, trustAndOpen } = useConversation(cwd)

  // Remember a folder only once it really opened, so a reload never reopens a folder that failed.
  useEffect(() => {
    if (info) localStorage.setItem(STORED_CWD, info.cwd)
  }, [info])

  function choose(path) {
    if (!path) localStorage.removeItem(STORED_CWD)
    setCwd(path)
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
        {!failedToOpen && <button type="button" onClick={restart}>New chat</button>}
        <button type="button" onClick={() => choose(null)}>Change folder</button>
      </header>
      {info?.ignored_setting && (
        <p className="notice">Normal mode: your "{info.ignored_setting}" default is not used in Tillerhand.</p>
      )}
      <Thread messages={messages} busy={status === 'busy'} />
      {failedToOpen ? (
        <p><button type="button" onClick={() => choose(null)}>Back to folders</button></p>
      ) : (
        <Composer onSend={send} disabled={status !== 'idle'} />
      )}
    </main>
  )
}
