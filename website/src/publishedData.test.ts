/**
 * Guards the data that gets deployed: a broken file fails CI before it can
 * replace the live site, and identified exports are refused.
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

  it('is not an identified export', () => {
    expect(
      data.metadata.source,
      'public/data/graph.json holds real usernames. Publish the output of "export --public" instead.',
    ).not.toBe('collector')
  })
})
