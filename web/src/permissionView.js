// What a permission card's special view displays, so that nothing that changes what runs is ever hidden:
// every input key it does not display goes under "Other parameters".

const TEXT_KEYS = { Bash: ['command', 'description'], Edit: ['file_path', 'old_string', 'new_string'], MultiEdit: ['file_path'], Write: ['file_path', 'content'] }
const FLAG_KEYS = { Bash: ['run_in_background', 'timeout', 'dangerouslyDisableSandbox'], Edit: ['replace_all'] }
const LIST_KEYS = { MultiEdit: ['edits'] }
const FLAG_TEXT = {
  run_in_background: 'Runs in the background',
  replace_all: 'Replaces every occurrence',
  dangerouslyDisableSandbox: 'Runs outside the sandbox',
}

export function shownKeys(tool, kind) {
  if (kind === 'question') return new Set(['questions'])
  if (kind === 'plan') return new Set(['plan'])
  return new Set([...(TEXT_KEYS[tool] ?? []), ...(FLAG_KEYS[tool] ?? []), ...(LIST_KEYS[tool] ?? [])])
}

// A shown key whose value has an unexpected type is not displayed by the view: it goes to other parameters.
function displayed(key, value) {
  if (key === 'questions' || key === 'edits') return Array.isArray(value)
  if (key in FLAG_TEXT || key === 'timeout') return true
  return typeof value === 'string'
}

export function otherParams(tool, kind, input) {
  const shown = shownKeys(tool, kind)
  return Object.fromEntries(Object.entries(input ?? {}).filter(([k, v]) => !(shown.has(k) && displayed(k, v))))
}

// Badges for the flags of a call; running outside the sandbox is a warning.
export function flags(tool, input) {
  return (FLAG_KEYS[tool] ?? []).flatMap((key) => {
    const value = input?.[key]
    if (value === undefined || value === null || value === false) return []
    const text = key === 'timeout' ? `Timeout: ${typeof value === 'number' ? value : JSON.stringify(value)} ms`
      : FLAG_TEXT[key] + (value === true ? '' : `: ${JSON.stringify(value)}`)
    return [{ text, warning: key === 'dangerouslyDisableSandbox' }]
  })
}

// A cut Write content still says which file is written; any other cut field hides what would run.
export const canAllow = (tool, truncated) => (truncated ?? []).every((field) => tool === 'Write' && field === 'content')
