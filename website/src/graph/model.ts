/** Index-based view of the graph plus the analytics the UI needs. */
import type { GraphData, GraphMetadata, UserNode } from './types'

export interface GraphModel {
  metadata: GraphMetadata
  nodes: UserNode[]
  /** Connections as pairs of node indices. */
  edges: Array<[number, number]>
  neighbors: number[][]
  seedIndex: number | null
  /** Largest "depth" in the data, or null when the data has no depth. */
  maxDepth: number | null
  maxDegree: number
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
}

export function buildModel(data: GraphData): GraphModel {
  const { nodes, metadata } = data
  const index = new Map(nodes.map((node, i) => [node.id, i]))
  const neighbors: number[][] = nodes.map(() => [])
  const edges: Array<[number, number]> = []
  for (const edge of data.edges) {
    const a = index.get(edge.source)
    const b = index.get(edge.target)
    if (a === undefined || b === undefined || a === b) continue
    edges.push([a, b])
    neighbors[a].push(b)
    neighbors[b].push(a)
  }

  let maxDepth: number | null = null
  let maxDegree = 0
  nodes.forEach((node, i) => {
    if (node.depth !== undefined && (maxDepth === null || node.depth > maxDepth)) maxDepth = node.depth
    maxDegree = Math.max(maxDegree, neighbors[i].length)
  })

  const fromMetadata = metadata.seedId === undefined ? undefined : index.get(metadata.seedId)
  const firstAtDepthZero = nodes.findIndex((node) => node.depth === 0)
  const seedIndex = fromMetadata ?? (firstAtDepthZero >= 0 ? firstAtDepthZero : null)

  return { metadata, nodes, edges, neighbors, seedIndex, maxDepth, maxDegree }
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

  return {
    users,
    connections,
    averageDegree: users ? (2 * connections) / users : 0,
    density: users > 1 ? (2 * connections) / (users * (users - 1)) : 0,
    unconnected: model.neighbors.filter((list) => list.length === 0).length,
    components: sizes.length,
    largestComponent: sizes.reduce((max, size) => Math.max(max, size), 0),
    topUsers,
  }
}

export function componentSizes(model: GraphModel): number[] {
  const seen = new Uint8Array(model.nodes.length)
  const sizes: number[] = []
  for (let start = 0; start < model.nodes.length; start++) {
    if (seen[start]) continue
    seen[start] = 1
    const stack = [start]
    let size = 0
    while (stack.length > 0) {
      const current = stack.pop()!
      size++
      for (const next of model.neighbors[current]) {
        if (!seen[next]) {
          seen[next] = 1
          stack.push(next)
        }
      }
    }
    sizes.push(size)
  }
  return sizes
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
  return status === undefined || status === 'accessible'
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

export function compareNames(model: GraphModel, a: number, b: number): number {
  return model.nodes[a].displayName.localeCompare(model.nodes[b].displayName, undefined, { numeric: true })
}
