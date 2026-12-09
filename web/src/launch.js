// Each ./tillerhand launch has its own key: a tab left open across a restart has the previous one, and the server
// refuses it (401 from the API, 1008 on the WebSocket before any event).
export const EARLIER_LAUNCH = 'This page is from an earlier launch: open Tillerhand again with the link printed by ./tillerhand.'

export function closedMessage(code, received, started) {
  if (code === 1008 && !received) return EARLIER_LAUNCH
  return started ? 'Connection to Claude Code closed. Start a new chat to continue.' : 'This folder could not be opened.'
}

export const loadError = (status, message) => (status === 401 ? EARLIER_LAUNCH : message)
