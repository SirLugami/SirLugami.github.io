/**
 * Merging several authorized datasets into one graph.
 *
 * Users are deduplicated by Roblox user ID and edges by their (unordered)
 * endpoint pair. Conflicts are resolved conservatively — better existing
 * data is never overwritten by missing or lower-quality data:
 *
 * - depth: the minimum discovered depth wins.
 * - names: a real name beats a missing/synthesized one; between two real
 *   names the most recently checked wins, ties keep the earlier dataset.
 * - expansion status: by evidence rank (see STATUS_RANK) — a conclusive
 *   answer (expanded / friend_not_available) beats a refusal, which beats a
 *   temporary failure, which beats "not yet checked".
 * - lastCheckedAt: the latest check wins; provenance sources are unioned.
 *
 * A single dataset is returned unchanged, so existing single-file imports
 * behave exactly as before.
 */
import type { Connection, ExpansionStatus, GraphData, GraphMetadata, UserNode } from './types'

export interface GraphInput {
  data: GraphData
  /** Human-readable dataset label, stored as provenance (usually the file name). */
  label: string
}

const STATUS_RANK: Record<ExpansionStatus, number> = {
  expanded: 5,
  friend_not_available: 4,
  permission_denied: 3,
  temporary_error: 2,
  not_expanded: 1,
}

function statusRank(status: ExpansionStatus | undefined): number {
  return status === undefined ? 0 : STATUS_RANK[status]
}

function timeValue(value: string | undefined): number {
  if (value === undefined) return Number.NEGATIVE_INFINITY
  const parsed = Date.parse(value)
  return Number.isNaN(parsed) ? Number.NEGATIVE_INFINITY : parsed
}

function laterOf(a: string | undefined, b: string | undefined): string | undefined {
  if (a === undefined) return b
  if (b === undefined) return a
  return timeValue(b) > timeValue(a) ? b : a
}

/** 2 = a real name, 1 = synthesized from the ID, 0 = explicitly missing. */
function nameQuality(node: UserNode): number {
  if (node.unnamed || !node.username) return 0
  return node.username === `user_${node.id}` ? 1 : 2
}

function unionSources(a: string[] | undefined, b: string[] | undefined): string[] | undefined {
  if (a === undefined) return b === undefined ? undefined : [...b]
  if (b === undefined) return [...a]
  return [...new Set([...a, ...b])]
}

function mergeNode(existing: UserNode, incoming: UserNode): UserNode {
  const out: UserNode = { ...existing, sources: existing.sources && [...existing.sources] }

  if (incoming.depth !== undefined) {
    out.depth = out.depth === undefined ? incoming.depth : Math.min(out.depth, incoming.depth)
  }

  const existingQuality = nameQuality(existing)
  const incomingQuality = nameQuality(incoming)
  const newer = timeValue(incoming.lastCheckedAt) > timeValue(existing.lastCheckedAt)
  if (incomingQuality > existingQuality || (incomingQuality === existingQuality && incomingQuality === 2 && newer)) {
    out.username = incoming.username
    out.displayName = incoming.displayName
    if (incoming.unnamed) out.unnamed = true
    else delete out.unnamed
  }

  if (out.profileUrl === undefined && incoming.profileUrl !== undefined) out.profileUrl = incoming.profileUrl

  if (incoming.friendCount !== undefined && (out.friendCount === undefined || newer)) {
    out.friendCount = incoming.friendCount
  }

  if (statusRank(incoming.status) > statusRank(existing.status)) out.status = incoming.status

  out.lastCheckedAt = laterOf(existing.lastCheckedAt, incoming.lastCheckedAt)
  if (out.lastCheckedAt === undefined) delete out.lastCheckedAt

  const sources = unionSources(existing.sources, incoming.sources)
  if (sources === undefined || sources.length === 0) delete out.sources
  else out.sources = sources

  return out
}

function edgeKeyOf(source: string, target: string): string {
  return JSON.stringify(source < target ? [source, target] : [target, source])
}

function mergeEdge(existing: Connection, incoming: Connection): Connection {
  const sources = unionSources(existing.sources, incoming.sources)
  return {
    source: existing.source,
    target: existing.target,
    ...(sources && sources.length > 0 ? { sources } : {}),
    ...(laterOf(existing.collectedAt, incoming.collectedAt)
      ? { collectedAt: laterOf(existing.collectedAt, incoming.collectedAt) }
      : {}),
  }
}

export function mergeGraphs(inputs: GraphInput[]): GraphData {
  if (inputs.length === 0) return { metadata: {}, nodes: [], edges: [], warnings: [] }
  if (inputs.length === 1) return inputs[0].data

  const nodes = new Map<string, UserNode>()
  const edges = new Map<string, Connection>()
  for (const { data } of inputs) {
    for (const node of data.nodes) {
      const existing = nodes.get(node.id)
      nodes.set(node.id, existing ? mergeNode(existing, node) : { ...node, sources: node.sources && [...node.sources] })
    }
    for (const edge of data.edges) {
      const key = edgeKeyOf(edge.source, edge.target)
      const existing = edges.get(key)
      edges.set(key, existing ? mergeEdge(existing, edge) : { ...edge, sources: edge.sources && [...edge.sources] })
    }
  }

  const ids = new Set(nodes.keys())
  const seedCandidates = inputs.flatMap(({ data }) => [data.metadata.seedId, ...(data.metadata.seedIds ?? [])])
  const seedIds = [...new Set(seedCandidates.filter((id): id is string => id !== undefined && ids.has(id)))]
  const generatedAts = inputs.map(({ data }) => data.metadata.generatedAt).filter((v) => v !== undefined)
  const crawlDepths = inputs
    .map(({ data }) => data.metadata.crawlDepth)
    .filter((v): v is number => v !== undefined)
  const maxNodeDepth = [...nodes.values()].reduce<number | undefined>(
    (max, node) => (node.depth === undefined ? max : max === undefined ? node.depth : Math.max(max, node.depth)),
    undefined,
  )
  const sources = inputs.map(({ data }) => data.metadata.source)
  const metadata: GraphMetadata = {
    coverage: 'multi_source',
    sources: [...new Set(inputs.map((input) => input.label))],
  }
  if (generatedAts.length > 0) metadata.generatedAt = generatedAts.reduce((a, b) => laterOf(a, b)!) 
  const lastDepth = maxNodeDepth === undefined && crawlDepths.length === 0 ? undefined : Math.max(maxNodeDepth ?? 0, ...crawlDepths)
  if (lastDepth !== undefined) metadata.crawlDepth = lastDepth
  if (sources.every((s) => s !== undefined) && sources.every((s) => s === sources[0])) metadata.source = sources[0]
  if (seedIds.length > 0) {
    metadata.seedId = seedIds[0]
    metadata.seedIds = seedIds
  }

  return {
    metadata,
    nodes: [...nodes.values()],
    edges: [...edges.values()],
    warnings: inputs.flatMap(({ data }) => data.warnings),
  }
}
