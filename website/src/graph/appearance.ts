/** Colors and sizes shared by the canvas, legend and lists. */
import type { AccountStatus } from './types'

export const DEPTH_COLORS = ['#f5c451', '#5b9dff', '#2fc6a5', '#a78bfa', '#f07fb4', '#f59460']
export const UNKNOWN_DEPTH_COLOR = '#8391ab'
/** Red is reserved for accounts Roblox reports as unavailable. */
export const UNAVAILABLE_COLOR = '#ef4444'

export function nodeColor(depth: number | undefined, status?: AccountStatus): string {
  if (status === 'inaccessible') return UNAVAILABLE_COLOR
  if (depth === undefined) return UNKNOWN_DEPTH_COLOR
  return DEPTH_COLORS[Math.min(depth, DEPTH_COLORS.length - 1)]
}

export function nodeSize(degree: number): number {
  return Math.min(44, 12 + 3.4 * Math.sqrt(degree))
}

export function depthLabel(depth: number): string {
  if (depth === 0) return 'Seed'
  return depth === 1 ? '1 step' : `${depth} steps`
}
