import { describe, expect, it } from 'vitest'
import { exportDocument } from '../test/fixtures'
import { computeVisibility, countVisible, DEFAULT_FILTERS } from './filters'
import { computeLayout, toLayoutRequest } from './layout'
import { buildModel, computeStats, mutualCounts, mutualFriends, neighborhood, shortestPath } from './model'
import { parseGraph } from './schema'
import { searchUsers } from './search'

const model = buildModel(parseGraph(exportDocument()))
const [alice, bob, carol, dave, erin] = [0, 1, 2, 3, 4]
const names = (indices: Iterable<number>) => [...indices].map((i) => model.nodes[i].username)

describe('model', () => {
  it('indexes nodes and finds the seed', () => {
    expect(model.seedIndex).toBe(alice)
    expect(model.maxDepth).toBe(3)
    expect(model.maxDegree).toBe(3)
  })

  it('lists mutual friends', () => {
    expect(names(mutualFriends(model, alice, carol))).toEqual(['bob'])
    expect(mutualFriends(model, alice, dave)).toEqual([carol])
    expect(mutualFriends(model, alice, erin)).toEqual([])
  })

  it('computes statistics', () => {
    const stats = computeStats(model, 2)
    expect(stats).toMatchObject({ users: 5, connections: 4, unconnected: 1, components: 2, largestComponent: 4 })
    expect(stats.averageDegree).toBeCloseTo(1.6)
    expect(stats.density).toBeCloseTo(0.4)
    expect(names(stats.topUsers)).toEqual(['carol', 'alice'])
  })

  it('explores neighborhoods, paths and mutual connections', () => {
    expect(names(neighborhood(model, dave, 1))).toEqual(['dave', 'carol'])
    expect(neighborhood(model, dave, 2).size).toBe(4)
    expect(names(shortestPath(model, alice, dave)!)).toEqual(['alice', 'carol', 'dave'])
    expect(shortestPath(model, alice, erin)).toBeNull()
    expect(mutualCounts(model, alice)).toEqual(new Map([[bob, 1], [carol, 1]]))
  })
})

describe('filters', () => {
  const visible = (patch: object, selected: number | null = null) => {
    const flags = computeVisibility(model, { ...DEFAULT_FILTERS, ...patch }, selected)
    return names([0, 1, 2, 3, 4].filter((i) => flags[i]))
  }

  it('shows everyone by default', () => {
    expect(visible({})).toHaveLength(5)
  })

  it('filters by depth, connection count and isolation', () => {
    expect(visible({ maxDepth: 1 })).toEqual(['alice', 'bob', 'carol'])
    expect(visible({ minConnections: 2 })).toEqual(['alice', 'bob', 'carol'])
    expect(visible({ hideUnconnected: true })).toEqual(['alice', 'bob', 'carol', 'dave'])
    // Hiding carol (3 links) leaves dave with no visible neighbor.
    expect(visible({ maxDepth: 2, minConnections: 1, hideUnconnected: true })).toContain('dave')
  })

  it('focuses on the selected user', () => {
    expect(visible({ focusHops: 1 }, dave)).toEqual(['carol', 'dave'])
    expect(visible({ focusHops: 1, minConnections: 2 }, dave)).toEqual(['carol', 'dave'])
    expect(visible({ focusHops: 2 }, null)).toHaveLength(5)
  })

  it('counts only connections between visible users', () => {
    const flags = computeVisibility(model, { ...DEFAULT_FILTERS, maxDepth: 1 }, null)
    expect(countVisible(model, flags)).toEqual({ users: 3, connections: 3 })
  })
})

describe('search', () => {
  it('ranks exact matches first and ignores @ and case', () => {
    expect(names(searchUsers(model, '@CAROL'))).toEqual(['carol'])
    expect(names(searchUsers(model, 'a'))).toEqual(['alice', 'carol', 'dave'])
    expect(names(searchUsers(model, '4'))).toEqual(['dave'])
    expect(searchUsers(model, '   ')).toEqual([])
    expect(searchUsers(model, 'zzz')).toEqual([])
  })
})

describe('layout', () => {
  it('returns deterministic, finite, separated positions', () => {
    const positions = computeLayout(toLayoutRequest(model))
    expect(positions).toHaveLength(10)
    expect([...positions].every(Number.isFinite)).toBe(true)
    expect(computeLayout(toLayoutRequest(model))).toEqual(positions)
    for (let i = 0; i < 5; i++) {
      for (let j = i + 1; j < 5; j++) {
        const distance = Math.hypot(positions[2 * i] - positions[2 * j], positions[2 * i + 1] - positions[2 * j + 1])
        expect(distance).toBeGreaterThan(10)
      }
    }
  })

  it('handles an empty graph', () => {
    const empty = buildModel(parseGraph({ metadata: {}, nodes: [], edges: [] }))
    expect(computeLayout(toLayoutRequest(empty))).toHaveLength(0)
    expect(computeStats(empty)).toMatchObject({ users: 0, density: 0, components: 0 })
  })
})
