import { useState } from 'react'
import Composer from './Composer.jsx'
import ProjectPicker from './ProjectPicker.jsx'
import Thread from './Thread.jsx'
import { useConversation } from './useConversation.js'

const STORED_CWD = 'tillerhand.cwd'

export default function App() {
  const [cwd, setCwd] = useState(() => localStorage.getItem(STORED_CWD))
  const { status, messages, info, send, restart } = useConversation(cwd)

  function choose(path) {
    if (path) localStorage.setItem(STORED_CWD, path)
    else localStorage.removeItem(STORED_CWD)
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

  return (
    <main>
      <header>
        <h1>Tillerhand</h1>
        <code className="cwd" title={info?.cwd ?? cwd}>{info?.cwd ?? cwd}</code>
        <button type="button" onClick={restart}>New chat</button>
        <button type="button" onClick={() => choose(null)}>Change folder</button>
      </header>
      {info?.ignored_setting && (
        <p className="notice">Normal mode: your "{info.ignored_setting}" default is not used in Tillerhand.</p>
      )}
      <Thread messages={messages} busy={status === 'busy'} />
      <Composer onSend={send} disabled={status !== 'idle'} />
    </main>
  )
}
