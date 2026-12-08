// The / menu: the commands to offer for what is typed so far, while it is still a bare "/name".
export function matchCommands(commands, input) {
  const typed = /^\/(\S*)$/.exec(input)?.[1].toLowerCase()
  if (typed === undefined) return []
  return commands.map((c) => c.replace(/^\//, '')).filter((c) => c.toLowerCase().startsWith(typed)).sort().slice(0, 8)
}

export const completeCommand = (name) => `/${name} `
