/**
 * Guards the data that gets deployed: a broken file fails CI before it can
 * replace the live site, and only synthetic demo data may be published.
 * Publishing anything else is a deliberate change to this test.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { parseGraphText } from './graph/schema'

describe('public/data/graph.json', () => {
  const data = parseGraphText(readFileSync(resolve(process.cwd(), 'public/data/graph.json'), 'utf8'))

  it('is a valid graph', () => {
    expect(data.warnings).toEqual([])
  })

  it('is synthetic demo data, not real users', () => {
    expect(
      data.metadata.source,
      'public/data/graph.json is not demo data. Restore it with "python collector/demo_data.py".',
    ).toBe('demo')
  })

  it('is not a real export from the collector', () => {
    const raw = JSON.parse(readFileSync(resolve(process.cwd(), 'public/data/graph.json'), 'utf8'))
    expect(raw.metadata.real_data).not.toBe(true)
  })
})
