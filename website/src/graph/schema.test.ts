import { describe, expect, it } from 'vitest'
import { exportDocument } from '../test/fixtures'
import { GraphFormatError, parseGraph, parseGraphText } from './schema'

describe('parseGraph', () => {
  it('reads the collector format', () => {
    const data = parseGraphText('\uFEFF' + JSON.stringify(exportDocument()))
    expect(data.warnings).toEqual([])
    expect(data.nodes).toHaveLength(5)
    expect(data.edges).toHaveLength(4)
    expect(data.metadata).toEqual({
      generatedAt: '2026-12-01T12:00:00Z',
      crawlDepth: 3,
      source: 'collector',
      seedId: '1',
    })
    expect(data.nodes[0]).toMatchObject({ id: '1', username: 'alice', profileUrl: expect.stringContaining('/1/') })
  })

  it('accepts numeric IDs and fills in missing names', () => {
    const data = parseGraph({ nodes: [{ id: 7 }, { id: 8, username: 'x' }], edges: [{ source: 7, target: '8' }] })
    expect(data.nodes[0]).toEqual({ id: '7', username: 'user_7', displayName: 'user_7' })
    expect(data.edges).toEqual([{ source: '7', target: '8' }])
    expect(data.warnings.join(' ')).toContain('no "username"')
    expect(data.warnings.join(' ')).toContain('no "metadata"')
  })

  it.each([
    ['not JSON', '{oops', 'not a valid JSON'],
    ['an array', '[]', 'Expected a JSON object'],
    ['missing edges', '{"nodes": []}', '"edges" is missing'],
    ['missing both', '{}', '"nodes" and "edges" are missing'],
    ['only broken users', '{"nodes": [{"name": "x"}], "edges": []}', 'None of the entries'],
  ])('rejects %s', (_, text, message) => {
    expect(() => parseGraphText(text)).toThrow(GraphFormatError)
    expect(() => parseGraphText(text)).toThrow(message)
  })

  it('skips bad entries and reports them', () => {
    const doc = exportDocument()
    const data = parseGraph({
      ...doc,
      nodes: [
        ...doc.nodes,
        doc.nodes[0],
        'nonsense',
        { id: '6', username: 'mallory', profileUrl: 'javascript:alert(1)' },
      ],
      edges: [...doc.edges, { source: '2', target: '1' }, { source: '2', target: '2' }, { source: '1', target: '99' }],
    })
    expect(data.nodes.map((n) => n.id)).toEqual(['1', '2', '3', '4', '5', '6'])
    expect(data.nodes[5].profileUrl).toBeUndefined()
    expect(data.edges).toHaveLength(4)
    const warnings = data.warnings.join('\n')
    for (const expected of [
      'duplicate users',
      'invalid user entries',
      'roblox.com',
      'duplicate connections',
      'self-connections',
      'unknown users',
      'total_users is 5, but the file lists 8',
    ]) {
      expect(warnings).toContain(expected)
    }
  })

  it('maps legacy collector statuses to the canonical expansion statuses', () => {
    const data = parseGraph({
      nodes: [
        { id: '1', username: 'a', status: 'accessible' },
        { id: '2', username: 'b', status: 'inaccessible' },
        { id: '3', username: 'c', status: 'permission_denied' },
        { id: '4', username: 'd', status: 'friend_not_available' },
        { id: '5', username: 'e', status: 'something_else' },
      ],
      edges: [],
    })
    expect(data.nodes.map((n) => n.status)).toEqual([
      'expanded',
      'friend_not_available',
      'permission_denied',
      'friend_not_available',
      undefined,
    ])
    expect(data.warnings.join(' ')).toContain('unknown expansion status')
  })

  it('reads provenance and last-checked fields without inventing them', () => {
    const data = parseGraph({
      nodes: [
        {
          id: '1',
          username: 'a',
          status: 'expanded',
          sources: ['collector'],
          source: 'friends/find',
          lastCheckedAt: '2026-01-02T00:00:00Z',
        },
        { id: '2', username: 'b', lastCheckedAt: 'not a date' },
      ],
      edges: [{ source: '1', target: '2', sources: ['collector'], collectedAt: '2026-01-01T00:00:00Z' }],
    })
    expect(data.nodes[0].sources).toEqual(['collector', 'friends/find'])
    expect(data.nodes[0].lastCheckedAt).toBe('2026-01-02T00:00:00Z')
    expect(data.nodes[1].sources).toBeUndefined()
    expect(data.nodes[1].lastCheckedAt).toBeUndefined()
    expect(data.edges[0]).toMatchObject({ sources: ['collector'], collectedAt: '2026-01-01T00:00:00Z' })
  })

  it('ignores a seed that is not in the graph', () => {
    const doc = exportDocument()
    const data = parseGraph({ ...doc, metadata: { ...doc.metadata, seed_id: '42', source: 'elsewhere' } })
    expect(data.metadata.seedId).toBeUndefined()
    expect(data.metadata.source).toBeUndefined()
  })
})
