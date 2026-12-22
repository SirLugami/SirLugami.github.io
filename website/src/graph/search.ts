import { compareNames, degree, type GraphModel } from './model'

/** Ranked matches on username, display name or exact user ID. */
export function searchUsers(model: GraphModel, query: string, limit = 8): number[] {
  const q = query.trim().replace(/^@/, '').toLowerCase()
  if (!q) return []
  const matches: Array<{ index: number; rank: number }> = []
  model.nodes.forEach((node, index) => {
    const username = node.username.toLowerCase()
    const display = node.displayName.toLowerCase()
    let rank: number
    if (username === q || node.id === q) rank = 0
    else if (display === q) rank = 1
    else if (username.startsWith(q)) rank = 2
    else if (display.startsWith(q) || display.includes(` ${q}`)) rank = 3
    else if (username.includes(q) || display.includes(q)) rank = 4
    else return
    matches.push({ index, rank })
  })
  matches.sort(
    (a, b) =>
      a.rank - b.rank || degree(model, b.index) - degree(model, a.index) || compareNames(model, a.index, b.index),
  )
  return matches.slice(0, limit).map((m) => m.index)
}
