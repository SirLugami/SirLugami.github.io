/** Where the data came from, as written by the collector. */
export type ExportSource = 'collector' | 'anonymized' | 'demo'

/**
 * What the collector knows about an account. `not_expanded` means its friend
 * list was not collected; `inaccessible` means Roblox says it is unavailable.
 */
export type AccountStatus = 'accessible' | 'not_expanded' | 'inaccessible' | 'temporary_error'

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
  status?: AccountStatus
  /** The collector had no name, so `username` and `displayName` are built from the ID. */
  unnamed?: boolean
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
  /** `owner_friends_only`: links between friends were not collected (unknown, not absent). */
  coverage?: 'owner_friends_only' | 'partial'
}

export interface GraphData {
  metadata: GraphMetadata
  nodes: UserNode[]
  edges: Connection[]
  /** Non-fatal problems found while reading the file. */
  warnings: string[]
}
