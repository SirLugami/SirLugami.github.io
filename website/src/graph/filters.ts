import { degree, neighborhood, type GraphModel } from './model'
import type { ExpansionStatus } from './types'

export interface Filters {
  /** Show users at most this many steps from the seed (null: all). */
  maxDepth: number | null
  /** Expansion statuses to show (empty: all). */
  statuses: ExpansionStatus[]
  minConnections: number
  hideUnconnected: boolean
  /** Show only the selected user's neighborhood of this many steps (0: off). */
  focusHops: 0 | 1 | 2
}

export const DEFAULT_FILTERS: Filters = {
  maxDepth: null,
  statuses: [],
  minConnections: 0,
  hideUnconnected: false,
  focusHops: 0,
}

export function isFiltering(filters: Filters): boolean {
  return (
    filters.maxDepth !== null ||
    filters.statuses.length > 0 ||
    filters.minConnections > 0 ||
    filters.hideUnconnected ||
    filters.focusHops > 0
  )
}

/** Returns 1 for each visible node, 0 for each hidden one. */
export function computeVisibility(model: GraphModel, filters: Filters, selected: number | null): Uint8Array {
  const visible = new Uint8Array(model.nodes.length).fill(1)
  const { maxDepth, minConnections, hideUnconnected, focusHops } = filters

  model.nodes.forEach((node, i) => {
    // Datasets without a status (demo/anonymized) are treated as expanded,
    // matching how mutual counts treat them: their edges are complete.
    const status = node.status ?? 'expanded'
    if (filters.statuses.length > 0 && !filters.statuses.includes(status)) visible[i] = 0
    else if (maxDepth !== null && node.depth !== undefined && node.depth > maxDepth) visible[i] = 0
    else if (degree(model, i) < minConnections) visible[i] = 0
  })

  if (focusHops > 0 && selected !== null) {
    const hood = neighborhood(model, selected, focusHops)
    for (let i = 0; i < visible.length; i++) if (!hood.has(i)) visible[i] = 0
    visible[selected] = 1
  }

  // One pass suffices: hiding a node with no visible neighbor cannot orphan others.
  if (hideUnconnected) {
    for (let i = 0; i < visible.length; i++) {
      if (visible[i] && !model.neighbors[i].some((n) => visible[n])) visible[i] = 0
    }
  }
  return visible
}

export function countVisible(model: GraphModel, visible: Uint8Array): { users: number; connections: number } {
  let users = 0
  for (const flag of visible) users += flag
  let connections = 0
  for (const [a, b] of model.edges) if (visible[a] && visible[b]) connections++
  return { users, connections }
}
