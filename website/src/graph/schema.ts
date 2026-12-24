/**
 * Validates graph JSON. Structural problems are fatal; individual bad entries
 * are skipped and reported as warnings so one broken record does not hide the rest.
 */
import type { Connection, ExpansionStatus, ExportSource, GraphData, GraphMetadata, UserNode } from './types'
import { EXPANSION_STATUSES } from './types'

export const MAX_FILE_BYTES = 50 * 1024 * 1024

export class GraphFormatError extends Error {
  readonly issues: string[]

  constructor(message: string, issues: string[] = []) {
    super(message)
    this.name = 'GraphFormatError'
    this.issues = issues
  }
}

export function parseGraphText(text: string): GraphData {
  let raw: unknown
  try {
    raw = JSON.parse(text.replace(/^\uFEFF/, ''))
  } catch (error) {
    throw new GraphFormatError('This is not a valid JSON file.', [(error as Error).message])
  }
  return parseGraph(raw)
}

export function parseGraph(raw: unknown): GraphData {
  if (!isRecord(raw)) {
    throw new GraphFormatError('Expected a JSON object with "metadata", "nodes" and "edges".')
  }
  const missing = ['nodes', 'edges'].filter((key) => !Array.isArray(raw[key]))
  if (missing.length > 0) {
    throw new GraphFormatError(
      `"${missing.join('" and "')}" ${missing.length > 1 ? 'are' : 'is'} missing or not an array.`,
    )
  }

  const warnings = new WarningCounter()
  const rawNodes = raw.nodes as unknown[]
  const nodes = readNodes(rawNodes, warnings)
  if (rawNodes.length > 0 && nodes.length === 0) {
    throw new GraphFormatError('None of the entries in "nodes" is a valid user.', ['Each node needs an "id".'])
  }
  const ids = new Set(nodes.map((node) => node.id))
  const edges = readEdges(raw.edges as unknown[], ids, warnings)
  const metadata = readMetadata(raw.metadata, ids, rawNodes.length, (raw.edges as unknown[]).length, warnings)

  return { metadata, nodes, edges, warnings: warnings.messages() }
}

function readNodes(entries: unknown[], warnings: WarningCounter): UserNode[] {
  const nodes: UserNode[] = []
  const seen = new Set<string>()
  for (const entry of entries) {
    if (!isRecord(entry)) {
      warnings.add('invalid user entries were skipped')
      continue
    }
    const id = readId(entry.id)
    if (id === null) {
      warnings.add('users without a valid "id" were skipped')
      continue
    }
    if (seen.has(id)) {
      warnings.add('duplicate users were skipped')
      continue
    }
    seen.add(id)

    // The collector writes `"username": null` when a name is not available.
    const unnamed = entry.username === null
    let username = readText(entry.username)
    if (username === null) {
      if (!unnamed) warnings.add('users had no "username"')
      username = `user_${id}`
    }
    const displayName = readText(entry.displayName) ?? (unnamed ? `User ${id}` : username)
    const node: UserNode = { id, username, displayName }
    if (unnamed) node.unnamed = true
    const status = readStatus(entry.status, warnings)
    if (status !== undefined) node.status = status
    const sources = readSources(entry)
    if (sources.length > 0) node.sources = sources
    const checkedAt = readDate(entry.lastCheckedAt) ?? readDate(entry.last_checked_at) ?? readDate(entry.checkedAt)
    if (checkedAt !== null) node.lastCheckedAt = checkedAt

    if (entry.profileUrl !== undefined) {
      // Only link to Roblox profiles: a local file must not inject other URLs.
      if (typeof entry.profileUrl === 'string' && PROFILE_URL.test(entry.profileUrl)) {
        node.profileUrl = entry.profileUrl
      } else {
        warnings.add('profile links that do not point to roblox.com were ignored')
      }
    }
    const depth = readCount(entry.depth)
    if (depth !== null) node.depth = depth
    const friendCount = readCount(entry.friendCount)
    if (friendCount !== null) node.friendCount = friendCount
    nodes.push(node)
  }
  return nodes
}

function readEdges(entries: unknown[], ids: Set<string>, warnings: WarningCounter): Connection[] {
  const edges: Connection[] = []
  const seen = new Set<string>()
  for (const entry of entries) {
    const record = isRecord(entry) ? entry : null
    const source = record ? readId(record.source) : null
    const target = record ? readId(record.target) : null
    if (source === null || target === null) {
      warnings.add('invalid connections were skipped')
    } else if (!ids.has(source) || !ids.has(target)) {
      warnings.add('connections that reference unknown users were skipped')
    } else if (source === target) {
      warnings.add('self-connections were skipped')
    } else {
      const key = JSON.stringify(source < target ? [source, target] : [target, source])
      if (seen.has(key)) {
        warnings.add('duplicate connections were skipped')
      } else {
        seen.add(key)
        const edge: Connection = { source, target }
        // NB: on an edge, `source` is the source user ID, not provenance.
        const sources = record ? readSources(record, false) : []
        if (sources.length > 0) edge.sources = sources
        const collectedAt = record ? (readDate(record.collectedAt) ?? readDate(record.collected_at)) : null
        if (collectedAt !== null) edge.collectedAt = collectedAt
        edges.push(edge)
      }
    }
  }
  return edges
}

function readMetadata(
  raw: unknown,
  ids: Set<string>,
  nodeCount: number,
  edgeCount: number,
  warnings: WarningCounter,
): GraphMetadata {
  if (!isRecord(raw)) {
    warnings.note('The file has no "metadata" object.')
    return {}
  }
  const metadata: GraphMetadata = {}
  if (typeof raw.generated_at === 'string' && !Number.isNaN(Date.parse(raw.generated_at))) {
    metadata.generatedAt = raw.generated_at
  }
  const depth = readCount(raw.crawl_depth)
  if (depth !== null) metadata.crawlDepth = depth
  if (SOURCES.includes(raw.source as ExportSource)) metadata.source = raw.source as ExportSource
  const seed = readId(raw.seed_id)
  if (seed !== null && ids.has(seed)) metadata.seedId = seed
  if (Array.isArray(raw.seed_ids)) {
    const seeds = raw.seed_ids.map(readId).filter((id): id is string => id !== null && ids.has(id))
    if (seeds.length > 0) {
      metadata.seedIds = [...new Set(seeds)]
      metadata.seedId ??= metadata.seedIds[0]
    }
  }
  if (Array.isArray(raw.sources)) {
    const sources = raw.sources.filter((value): value is string => typeof value === 'string' && value.trim() !== '')
    if (sources.length > 0) metadata.sources = [...new Set(sources)]
  }
  if (raw.coverage === 'owner_friends_only' || raw.coverage === 'partial' || raw.coverage === 'multi_source') {
    metadata.coverage = raw.coverage
  }

  if (typeof raw.total_users === 'number' && raw.total_users !== nodeCount) {
    warnings.note(`metadata.total_users is ${raw.total_users}, but the file lists ${nodeCount} users.`)
  }
  if (typeof raw.total_connections === 'number' && raw.total_connections !== edgeCount) {
    warnings.note(
      `metadata.total_connections is ${raw.total_connections}, but the file lists ${edgeCount} connections.`,
    )
  }
  return metadata
}

const PROFILE_URL = /^https:\/\/(www\.)?roblox\.com\/users\/\d+\/profile\/?$/
const SOURCES: ExportSource[] = ['collector', 'anonymized', 'demo']

/** Status names written by older collector versions. */
const STATUS_ALIASES: Record<string, ExpansionStatus> = {
  accessible: 'expanded',
  inaccessible: 'friend_not_available',
}

function readStatus(value: unknown, warnings: WarningCounter): ExpansionStatus | undefined {
  if (value === undefined || value === null) return undefined
  if (typeof value === 'string') {
    if (EXPANSION_STATUSES.includes(value as ExpansionStatus)) return value as ExpansionStatus
    const alias = STATUS_ALIASES[value]
    if (alias !== undefined) return alias
  }
  warnings.add('users had an unknown expansion status, which was ignored')
  return undefined
}

/** Provenance: a `sources` list and, for users, a single `source` string. */
function readSources(entry: Record<string, unknown>, includeSingular = true): string[] {
  const sources: string[] = []
  const push = (value: unknown) => {
    if (typeof value === 'string' && value.trim() !== '' && !sources.includes(value)) sources.push(value)
  }
  if (Array.isArray(entry.sources)) entry.sources.forEach(push)
  if (includeSingular) push(entry.source)
  return sources
}

function readDate(value: unknown): string | null {
  return typeof value === 'string' && !Number.isNaN(Date.parse(value)) ? value : null
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readId(value: unknown): string | null {
  if (typeof value === 'string' && value.trim() !== '') return value
  if (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) return String(value)
  return null
}

function readText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null
}

function readCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null
}

class WarningCounter {
  private readonly counts = new Map<string, number>()
  private readonly notes: string[] = []

  add(kind: string): void {
    this.counts.set(kind, (this.counts.get(kind) ?? 0) + 1)
  }

  note(message: string): void {
    this.notes.push(message)
  }

  messages(): string[] {
    return [...[...this.counts].map(([kind, count]) => `${count} ${kind}.`), ...this.notes]
  }
}
