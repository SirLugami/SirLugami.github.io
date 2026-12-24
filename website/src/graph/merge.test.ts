import { describe, expect, it } from 'vitest'
import { mergeGraphs } from './merge'
import { parseGraph } from './schema'

const user = (id: string, overrides: Record<string, unknown> = {}) => ({
  id,
  username: `user${id}`,
  displayName: `User ${id}`,
  ...overrides,
})

describe('mergeGraphs', () => {
  const datasetA = parseGraph({
    metadata: { source: 'collector', seed_id: '1', generated_at: '2026-01-03T00:00:00Z' },
    nodes: [
      user('1', { depth: 0, status: 'expanded', lastCheckedAt: '2026-01-02T00:00:00Z', sources: ['a.json'] }),
      user('2', { username: null, displayName: null, depth: 1, status: 'not_expanded', sources: ['a.json'] }),
      user('3', { depth: 3, status: 'temporary_error' }),
    ],
    edges: [
      { source: '1', target: '2', sources: ['a.json'] },
      { source: '2', target: '3' },
    ],
  })
  const datasetB = parseGraph({
    metadata: { source: 'collector', seed_id: '4', generated_at: '2026-01-04T00:00:00Z' },
    nodes: [
      // Older, weaker duplicate of user 1: must not overwrite the expanded original.
      user('1', { displayName: 'Alice Impostor', depth: 2, status: 'temporary_error', lastCheckedAt: '2026-01-01T00:00:00Z' }),
      user('2', { username: 'bob', displayName: 'Bob', depth: 1, status: 'expanded', lastCheckedAt: '2026-01-04T00:00:00Z', sources: ['b.json'] }),
      user('3', { depth: 3, status: 'temporary_error' }),
      user('4', { depth: 2, status: 'permission_denied' }),
    ],
    edges: [
      { source: '2', target: '1' }, // duplicate of 1-2, reversed
      { source: '3', target: '4', sources: ['b.json'], collectedAt: '2026-01-04T00:00:00Z' },
    ],
  })

  it('returns a single dataset unchanged', () => {
    expect(mergeGraphs([{ data: datasetA, label: 'a.json' }])).toBe(datasetA)
  })

  it('deduplicates users and edges and keeps the minimum depth', () => {
    const merged = mergeGraphs([
      { data: datasetA, label: 'a.json' },
      { data: datasetB, label: 'b.json' },
    ])
    expect(merged.nodes.map((n) => n.id)).toEqual(['1', '2', '3', '4'])
    expect(merged.edges).toHaveLength(3)
    const byId = new Map(merged.nodes.map((n) => [n.id, n]))
    expect(byId.get('1')).toMatchObject({ status: 'expanded', depth: 0 })
    expect(byId.get('1')?.displayName).not.toBe('Alice Impostor')
    // The named, expanded duplicate fills in the unnamed placeholder.
    expect(byId.get('2')).toMatchObject({ username: 'bob', status: 'expanded', depth: 1 })
    expect(byId.get('2')?.unnamed).toBeUndefined()
    expect(byId.get('2')?.sources).toEqual(['a.json', 'b.json'])
    expect(byId.get('3')?.status).toBe('temporary_error')
    expect(byId.get('4')?.status).toBe('permission_denied')
    const edge34 = merged.edges.find((e) => [e.source, e.target].sort().join() === '3,4')
    expect(edge34).toMatchObject({ sources: ['b.json'], collectedAt: '2026-01-04T00:00:00Z' })
    expect(merged.metadata).toMatchObject({
      coverage: 'multi_source',
      seedId: '1',
      sources: ['a.json', 'b.json'],
      source: 'collector',
    })
    expect(merged.metadata.seedIds).toContain('4')
  })

  it('lets a newer real name win, and keeps the older one otherwise', () => {
    const older = parseGraph({ nodes: [user('2', { username: 'bob', lastCheckedAt: '2026-01-05T00:00:00Z' })], edges: [] })
    const newer = parseGraph({ nodes: [user('2', { username: 'robert', lastCheckedAt: '2026-01-06T00:00:00Z' })], edges: [] })
    const stale = parseGraph({ nodes: [user('2', { username: 'bobby', lastCheckedAt: '2026-01-01T00:00:00Z' })], edges: [] })
    const merged = mergeGraphs([
      { data: datasetB, label: 'b.json' },
      { data: older, label: 'older.json' },
      { data: stale, label: 'stale.json' },
      { data: newer, label: 'newer.json' },
    ])
    expect(merged.nodes.find((n) => n.id === '2')?.username).toBe('robert')
  })

  it('never lets missing data overwrite present data', () => {
    const sparse = parseGraph({
      nodes: [{ id: '4' }],
      edges: [],
    })
    const merged = mergeGraphs([
      { data: datasetB, label: 'b.json' },
      { data: sparse, label: 'sparse.json' },
    ])
    const four = merged.nodes.find((n) => n.id === '4')
    expect(four).toMatchObject({ username: 'user4', status: 'permission_denied', depth: 2 })
  })
})
