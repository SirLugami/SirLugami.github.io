/** Colors and sizes shared by the canvas, legend and lists. */
import type { ExpansionStatus } from './types'

export const DEPTH_COLORS = ['#f5c451', '#5b9dff', '#2fc6a5', '#a78bfa', '#f07fb4', '#f59460']
export const UNKNOWN_DEPTH_COLOR = '#8391ab'
/** Red is reserved for users whose friend list Roblox says is unavailable. */
export const UNAVAILABLE_COLOR = '#ef4444'
export const FRIEND_NOT_AVAILABLE_COLOR = UNAVAILABLE_COLOR
export const PERMISSION_DENIED_COLOR = '#fb923c'
export const TEMPORARY_ERROR_COLOR = '#facc15'

export const STATUS_LABELS: Record<ExpansionStatus, string> = {
  expanded: 'Expanded',
  not_expanded: 'Not expanded',
  friend_not_available: 'Friend list unavailable',
  temporary_error: 'Temporary error',
  permission_denied: 'Permission denied',
}

/**
 * Fill color: depth normally, but the conclusive failure states override it —
 * friend_not_available is red, permission_denied orange, temporary_error
 * yellow. `not_expanded` keeps its depth color and is told apart by a pale
 * outline ring on the canvas (see cytoscapeConfig), so depth stays readable.
 */
export function nodeColor(depth: number | undefined, status?: ExpansionStatus): string {
  if (status === 'friend_not_available') return FRIEND_NOT_AVAILABLE_COLOR
  if (status === 'permission_denied') return PERMISSION_DENIED_COLOR
  if (status === 'temporary_error') return TEMPORARY_ERROR_COLOR
  if (depth === undefined) return UNKNOWN_DEPTH_COLOR
  return DEPTH_COLORS[Math.min(depth, DEPTH_COLORS.length - 1)]
}

/** Cytoscape class encoding the expansion status (outline styles). */
export function nodeStatusClass(status: ExpansionStatus | undefined): string {
  return status === undefined ? '' : `status-${status}`
}

export function nodeSize(degree: number): number {
  return Math.min(44, 12 + 3.4 * Math.sqrt(degree))
}

export function depthLabel(depth: number): string {
  if (depth === 0) return 'Seed'
  return depth === 1 ? '1 step' : `${depth} steps`
}
