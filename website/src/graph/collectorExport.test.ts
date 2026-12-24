/**
 * The contract with the Python collector: `collector/tests/test_exporter.py`
 * asserts that the collector still produces exactly this fixture.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { nodeColor, PERMISSION_DENIED_COLOR, TEMPORARY_ERROR_COLOR, UNAVAILABLE_COLOR } from './appearance'
import { toElements } from './cytoscapeConfig'
import { buildModel, edgeInfoBetween, mutualKnown } from './model'
import { parseGraphText } from './schema'

const text = readFileSync(resolve(process.cwd(), 'src/test/collectorExport.fixture.json'), 'utf8')

describe('collector export', () => {
  const data = parseGraphText(text)
  const byId = new Map(data.nodes.map((node) => [node.id, node]))

  it('imports without warnings', () => {
    expect(data.warnings).toEqual([])
    expect(data.metadata).toMatchObject({ source: 'collector', seedId: '5001', coverage: 'owner_friends_only' })
    expect(data.nodes).toHaveLength(5)
    expect(data.edges.every((edge) => edge.source === '5001')).toBe(true)
  })

  it('keeps account statuses and marks only unavailable accounts red', () => {
    expect(data.nodes.map((node) => node.status)).toEqual([
      'expanded',
      'not_expanded',
      'friend_not_available',
      'not_expanded',
      'temporary_error',
    ])
    const colors = data.nodes.map((node) => nodeColor(node.depth, node.status))
    expect(colors.filter((color) => color === UNAVAILABLE_COLOR)).toHaveLength(1)
    expect(byId.get('5003')?.profileUrl).toBeUndefined()
    // The other failure states have their own colors and canvas outlines.
    expect(nodeColor(1, 'permission_denied')).toBe(PERMISSION_DENIED_COLOR)
    expect(nodeColor(1, 'temporary_error')).toBe(TEMPORARY_ERROR_COLOR)
    expect(nodeColor(1, 'not_expanded')).toBe(nodeColor(1, 'expanded')) // depth color, pale outline ring
    const elements = toElements(buildModel(data), new Float32Array(10))
    const classes = elements.filter((e) => e.group === 'nodes').map((e) => e.classes ?? '')
    expect(classes.some((c) => c.includes('status- temporary_error') || c.includes('status-temporary_error'))).toBe(true)
    expect(classes.some((c) => c.includes('status-not_expanded'))).toBe(true)
    expect(classes.some((c) => c.includes('status-friend_not_available'))).toBe(true)
  })

  it('carries per-user and per-relationship provenance', () => {
    const owner = byId.get('5001')!
    expect(owner.sources?.some((s) => s.includes('friends/find'))).toBe(true)
    expect(owner.lastCheckedAt).toBeTruthy()
    const model = buildModel(data)
    expect(edgeInfoBetween(model, 0, 1)?.sources?.[0]).toContain('friends/find')
    expect(edgeInfoBetween(model, 0, 1)?.collectedAt).toBeTruthy()
  })

  it('labels accounts without a name by ID instead of inventing one', () => {
    expect(byId.get('5003')).toMatchObject({ unnamed: true, displayName: 'User 5003' })
    expect(byId.get('5002')?.unnamed).toBeUndefined()
  })

  it('does not treat unknown mutual friends as zero', () => {
    const model = buildModel(data)
    expect(mutualKnown(model, 0, 1)).toBe(false)
  })
})
