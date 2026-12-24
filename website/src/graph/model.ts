/** Index-based view of the graph plus the analytics the UI needs. */
import type { ExpansionStatus, GraphData, GraphMetadata, UserNode } from './types'
import { EXPANSION_STATUSES } from './types'

export interface EdgeInfo {
  sources?: string[]
  collectedAt?: string
}

export interface GraphModel {
  metadata: GraphMetadata
  nodes: UserNode[]
  /** Connections as pairs of node indices. */
  edges: Array<[number, number]>
  neighbors: number[][]
  /** Where each connection came from, keyed by `edgeKey(min, max)` of node indices. */
  edgeInfo: Map<string, EdgeInfo>
  seedIndex: number | null
  /** Largest "depth" in the data, or null when the data has no depth. */
  maxDepth: number | null
  maxDegree: number
}

export function edgeKey(a: number, b: number): string {
  return a < b ? `${a}:${b}` : `${b}:${a}`
}

export function edgeInfoBetween(model: GraphModel, a: number, b: number): EdgeInfo | undefined {
  return model.edgeInfo.get(edgeKey(a, b))
}

export interface DepthStat {
  depth: number
  users: number
  /** Connections whose deeper endpoint is at this depth (both endpoints known). */
  connections: number
}

export interface MutualRank {
  index: number
  /** Sum, over all neighbors, of the mutual-friend count with that neighbor. */
  mutual: number
}

export interface GraphStats {
  users: number
  connections: number
  averageDegree: number
  density: number
  unconnected: number
  components: number
  largestComponent: number
  /** Node indices with the most connections. */
  topUsers: number[]
  /** Users and connections per depth, shallowest first. */
  byDepth: DepthStat[]
  /** Users per expansion status (users without one are counted separately). */
  byStatus: Record<ExpansionStatus, number>
  unknownStatus: number
  /** Detected communities (groups of node indices), largest first. */
  communities: number[][]
  /** Users ranked by mutual-connection count, most first. */
  topMutual: MutualRank[]
}

export function buildModel(data: GraphData): GraphModel {
  const { nodes, metadata } = data
  const index = new Map(nodes.map((node, i) => [node.id, i]))
  const neighbors: number[][] = nodes.map(() => [])
  const edges: Array<[number, number]> = []
  const edgeInfo = new Map<string, EdgeInfo>()
  for (const edge of data.edges) {
    const a = index.get(edge.source)
    const b = index.get(edge.target)
    if (a === undefined || b === undefined || a === b) continue
    edges.push([a, b])
    neighbors[a].push(b)
    neighbors[b].push(a)
    if (edge.sources !== undefined || edge.collectedAt !== undefined) {
      edgeInfo.set(edgeKey(a, b), { sources: edge.sources, collectedAt: edge.collectedAt })
    }
  }

  let maxDepth: number | null = null
  let maxDegree = 0
  nodes.forEach((node, i) => {
    if (node.depth !== undefined && (maxDepth === null || node.depth > maxDepth)) maxDepth = node.depth
    maxDegree = Math.max(maxDegree, neighbors[i].length)
  })

  const seedCandidates = [metadata.seedId, ...(metadata.seedIds ?? [])]
  const fromMetadata = seedCandidates.map((id) => (id === undefined ? undefined : index.get(id))).find((i) => i !== undefined)
  const firstAtDepthZero = nodes.findIndex((node) => node.depth === 0)
  const seedIndex = fromMetadata ?? (firstAtDepthZero >= 0 ? firstAtDepthZero : null)

  return { metadata, nodes, edges, neighbors, edgeInfo, seedIndex, maxDepth, maxDegree }
}

export function degree(model: GraphModel, index: number): number {
  return model.neighbors[index].length
}

export function computeStats(model: GraphModel, topCount = 5): GraphStats {
  const users = model.nodes.length
  const connections = model.edges.length
  const sizes = componentSizes(model)
  const topUsers = model.nodes
    .map((_, i) => i)
    .filter((i) => degree(model, i) > 0)
    .sort((a, b) => degree(model, b) - degree(model, a) || compareNames(model, a, b))
    .slice(0, topCount)

  const byDepthMap = new Map<number, DepthStat>()
  for (const node of model.nodes) {
    if (node.depth === undefined) continue
    const stat = byDepthMap.get(node.depth) ?? { depth: node.depth, users: 0, connections: 0 }
    stat.users++
    byDepthMap.set(node.depth, stat)
  }
  for (const [a, b] of model.edges) {
    const da = model.nodes[a].depth
    const db = model.nodes[b].depth
    if (da === undefined || db === undefined) continue
    const stat = byDepthMap.get(Math.max(da, db))
    if (stat) stat.connections++
  }

  const byStatus = Object.fromEntries(EXPANSION_STATUSES.map((s) => [s, 0])) as Record<ExpansionStatus, number>
  let unknownStatus = 0
  for (const node of model.nodes) {
    if (node.status === undefined) unknownStatus++
    else byStatus[node.status]++
  }

  return {
    users,
    connections,
    averageDegree: users ? (2 * connections) / users : 0,
    density: users > 1 ? (2 * connections) / (users * (users - 1)) : 0,
    unconnected: model.neighbors.filter((list) => list.length === 0).length,
    components: sizes.length,
    largestComponent: sizes.reduce((max, size) => Math.max(max, size), 0),
    topUsers,
    byDepth: [...byDepthMap.values()].sort((a, b) => a.depth - b.depth),
    byStatus,
    unknownStatus,
    communities: detectCommunities(model),
    topMutual: mutualRanking(model, topCount),
  }
}

/** Connected components as node-index groups (each sorted by name). */
export function connectedComponents(model: GraphModel): number[][] {
  const seen = new Uint8Array(model.nodes.length)
  const groups: number[][] = []
  for (let start = 0; start < model.nodes.length; start++) {
    if (seen[start]) continue
    seen[start] = 1
    const stack = [start]
    const group: number[] = []
    while (stack.length > 0) {
      const current = stack.pop()!
      group.push(current)
      for (const next of model.neighbors[current]) {
        if (!seen[next]) {
          seen[next] = 1
          stack.push(next)
        }
      }
    }
    groups.push(group.sort((a, b) => compareNames(model, a, b)))
  }
  return groups.sort((a, b) => b.length - a.length)
}

/**
 * Communities by deterministic label propagation: every user starts with
 * their own label and repeatedly adopts the most common label among their
 * connections (ties go to the smallest label, users are visited in index
 * order), so the same graph always yields the same communities. Isolated
 * users stay alone. This summarizes the imported relationships only.
 */
export function detectCommunities(model: GraphModel): number[][] {
  const labels = model.nodes.map((_, i) => i)
  for (let round = 0; round < 25; round++) {
    let changed = false
    for (let i = 0; i < model.nodes.length; i++) {
      if (model.neighbors[i].length === 0) continue
      const counts = new Map<number, number>()
      for (const next of model.neighbors[i]) counts.set(labels[next], (counts.get(labels[next]) ?? 0) + 1)
      let best = labels[i]
      let bestCount = -1
      for (const [label, count] of [...counts].sort((a, b) => a[0] - b[0])) {
        if (count > bestCount) {
          best = label
          bestCount = count
        }
      }
      if (best !== labels[i]) {
        labels[i] = best
        changed = true
      }
    }
    if (!changed) break
  }
  const groups = new Map<number, number[]>()
  model.nodes.forEach((_, i) => {
    const group = groups.get(labels[i])
    if (group) group.push(i)
    else groups.set(labels[i], [i])
  })
  return [...groups.values()]
    .map((group) => group.sort((a, b) => compareNames(model, a, b)))
    .sort((a, b) => b.length - a.length || compareNames(model, a[0], b[0]))
}

export function componentSizes(model: GraphModel): number[] {
  return connectedComponents(model).map((group) => group.length)
}

/** All nodes within `hops` of `start`, including `start`. */
export function neighborhood(model: GraphModel, start: number, hops: number): Set<number> {
  const found = new Set([start])
  let frontier = [start]
  for (let step = 0; step < hops && frontier.length > 0; step++) {
    const next: number[] = []
    for (const node of frontier) {
      for (const other of model.neighbors[node]) {
        if (!found.has(other)) {
          found.add(other)
          next.push(other)
        }
      }
    }
    frontier = next
  }
  return found
}

/** Breadth-first shortest path as node indices, or null when unreachable. */
export function shortestPath(model: GraphModel, from: number, to: number): number[] | null {
  if (from === to) return [from]
  const previous = new Int32Array(model.nodes.length).fill(-1)
  previous[from] = from
  const queue = [from]
  for (let head = 0; head < queue.length; head++) {
    const current = queue[head]
    for (const next of model.neighbors[current]) {
      if (previous[next] !== -1) continue
      previous[next] = current
      if (next === to) {
        const path = [to]
        while (path[path.length - 1] !== from) path.push(previous[path[path.length - 1]])
        return path.reverse()
      }
      queue.push(next)
    }
  }
  return null
}

/** False when the collector did not read this user's friend list. */
export function friendListKnown(model: GraphModel, index: number): boolean {
  const status = model.nodes[index].status
  return status === undefined || status === 'expanded'
}

/** A shared-connection count is only complete when both users' friend lists were collected. */
export function mutualKnown(model: GraphModel, a: number, b: number): boolean {
  return friendListKnown(model, a) && friendListKnown(model, b)
}

/** Users connected to both `a` and `b`, by name. Incomplete unless `mutualKnown`. */
export function mutualFriends(model: GraphModel, a: number, b: number): number[] {
  const others = new Set(model.neighbors[b])
  return model.neighbors[a].filter((i) => others.has(i)).sort((x, y) => compareNames(model, x, y))
}

/** For each neighbor of `index`, how many connections they share with it. */
export function mutualCounts(model: GraphModel, index: number): Map<number, number> {
  const mine = new Set(model.neighbors[index])
  return new Map(
    model.neighbors[index].map((other) => [other, model.neighbors[other].filter((n) => mine.has(n)).length]),
  )
}

/** Summed mutual-friend counts over all of this user's connections. */
export function mutualScore(model: GraphModel, index: number): number {
  return model.neighbors[index].reduce((sum, other) => sum + mutualFriends(model, index, other).length, 0)
}

/** Users ranked by {@link mutualScore}, most mutual connections first. */
export function mutualRanking(model: GraphModel, limit = 5): MutualRank[] {
  return model.nodes
    .map((_, index) => ({ index, mutual: mutualScore(model, index) }))
    .filter((rank) => rank.mutual > 0)
    .sort((a, b) => b.mutual - a.mutual || compareNames(model, a.index, b.index))
    .slice(0, limit)
}

export function compareNames(model: GraphModel, a: number, b: number): number {
  return model.nodes[a].displayName.localeCompare(model.nodes[b].displayName, undefined, { numeric: true })
}
