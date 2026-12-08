// The line under a finished reply. "Estimated": on a claude.ai subscription tokens are not billed one by one.
export function formatUsage(usage, costUsd) {
  const parts = []
  if (usage) {
    const count = (key) => (typeof usage[key] === 'number' ? usage[key] : 0)
    const input = count('input_tokens') + count('cache_read_input_tokens') + count('cache_creation_input_tokens')
    parts.push(`${input.toLocaleString('en-US')} tokens in`, `${count('output_tokens').toLocaleString('en-US')} out`)
  }
  if (typeof costUsd === 'number') parts.push(`$${costUsd.toFixed(4)} estimated`)
  return parts.length ? parts.join(' · ') : null
}
