/** Where the data came from, as written by the collector. */
export type ExportSource = 'collector' | 'anonymized' | 'demo'

export interface UserNode {
  /** Stable Roblox User ID, or a pseudonym in anonymized exports. */
  id: string
  username: string
  displayName: string
  profileUrl?: string
  /** Hops from the crawl seed. */
  depth?: number
  /** Total friends reported by Roblox (including people not in the graph). */
  friendCount?: number
}

export interface Connection {
  source: string
  target: string
}

export interface GraphMetadata {
  generatedAt?: string
  crawlDepth?: number
  source?: ExportSource
  seedId?: string
}

export interface GraphData {
  metadata: GraphMetadata
  nodes: UserNode[]
  edges: Connection[]
  /** Non-fatal problems found while reading the file. */
  warnings: string[]
}
