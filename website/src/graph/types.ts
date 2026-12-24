/** Where the data came from, as written by the collector. */
export type ExportSource = 'collector' | 'anonymized' | 'demo'

/**
 * Expansion status of a user's friend list — the exact values the collector
 * writes and multi-source datasets use:
 *
 * - `expanded`: the friend list was successfully retrieved.
 * - `not_expanded`: not yet checked.
 * - `friend_not_available`: Roblox explicitly confirms the friend list is
 *   unavailable (for example the account is gone).
 * - `temporary_error`: a temporary API/network/server failure — retry later.
 * - `permission_denied`: access denied for missing permissions.
 *
 * Permission and temporary failures are never reported as
 * `friend_not_available`. Older exports used `accessible` (= expanded) and
 * `inaccessible` (= friend_not_available); the importer maps those names.
 */
export type ExpansionStatus =
  | 'expanded'
  | 'not_expanded'
  | 'friend_not_available'
  | 'temporary_error'
  | 'permission_denied'

/** @deprecated Alias kept for existing imports; the values are ExpansionStatus. */
export type AccountStatus = ExpansionStatus

export const EXPANSION_STATUSES: ExpansionStatus[] = [
  'expanded',
  'not_expanded',
  'friend_not_available',
  'temporary_error',
  'permission_denied',
]

export interface UserNode {
  /** Stable Roblox User ID, or a pseudonym in anonymized exports. */
  id: string
  username: string
  displayName: string
  profileUrl?: string
  /** Minimum discovered hops from a seed/root. */
  depth?: number
  /** Total friends reported by Roblox (including people not in the graph). */
  friendCount?: number
  status?: ExpansionStatus
  /** When this user's data or status was last checked, if the dataset says. */
  lastCheckedAt?: string
  /** Datasets/sources that contributed this user, when known. */
  sources?: string[]
  /** The collector had no name, so `username` and `displayName` are built from the ID. */
  unnamed?: boolean
}

export interface Connection {
  source: string
  target: string
  /** Datasets/sources that reported this relationship, when known. */
  sources?: string[]
  /** When a dataset collected/confirmed this relationship, if it says. */
  collectedAt?: string
}

export interface GraphMetadata {
  generatedAt?: string
  crawlDepth?: number
  source?: ExportSource
  seedId?: string
  /** All seeds, when several datasets were merged. */
  seedIds?: string[]
  /** Labels of the datasets merged into this graph, when known. */
  sources?: string[]
  /**
   * `owner_friends_only`: links between friends were not collected (unknown,
   * not absent). `multi_source`: merged from several datasets; only
   * relationships a dataset reported are shown.
   */
  coverage?: 'owner_friends_only' | 'partial' | 'multi_source'
}

export interface GraphData {
  metadata: GraphMetadata
  nodes: UserNode[]
  edges: Connection[]
  /** Non-fatal problems found while reading the file. */
  warnings: string[]
}
