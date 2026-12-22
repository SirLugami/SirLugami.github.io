import { useCallback, useEffect, useRef, useState } from 'react'
import { GraphFormatError, MAX_FILE_BYTES, parseGraphText } from '../graph/schema'
import type { GraphData } from '../graph/types'

export type DataSource = { kind: 'published' } | { kind: 'file'; name: string }

export type GraphState =
  | { status: 'loading' }
  | { status: 'error'; error: GraphFormatError }
  | { status: 'ready'; data: GraphData; source: DataSource; version: number }

/** Relative to Vite's base, so it works locally and on GitHub Pages. */
export const PUBLISHED_URL = `${import.meta.env.BASE_URL}data/graph.json`

export function useGraphData() {
  const [state, setState] = useState<GraphState>({ status: 'loading' })
  // Every load gets a number; late results of superseded loads are ignored.
  const generation = useRef(0)

  const loadPublished = useCallback(async () => {
    const request = ++generation.current
    setState({ status: 'loading' })
    try {
      const data = await fetchPublished()
      if (generation.current === request) {
        setState({ status: 'ready', data, source: { kind: 'published' }, version: request })
      }
    } catch (error) {
      if (generation.current === request) setState({ status: 'error', error: asFormatError(error) })
    }
  }, [])

  /** Reads a local file in the browser. On failure the current graph is kept. */
  const importFile = useCallback(async (file: File): Promise<GraphFormatError | null> => {
    try {
      if (file.size > MAX_FILE_BYTES) {
        throw new GraphFormatError(`The file is larger than ${MAX_FILE_BYTES / 1024 / 1024} MB.`)
      }
      const data = parseGraphText(await file.text())
      const version = ++generation.current
      setState({ status: 'ready', data, source: { kind: 'file', name: file.name }, version })
      return null
    } catch (error) {
      return asFormatError(error)
    }
  }, [])

  useEffect(() => {
    void loadPublished()
  }, [loadPublished])

  return { state, loadPublished, importFile }
}

async function fetchPublished(): Promise<GraphData> {
  let response: Response
  try {
    // Revalidate so a freshly deployed export shows up without a hard reload.
    response = await fetch(PUBLISHED_URL, { cache: 'no-cache' })
  } catch {
    throw new GraphFormatError('The published graph could not be downloaded. Check your connection.')
  }
  if (response.status === 404 || response.headers.get('content-type')?.includes('text/html')) {
    throw new GraphFormatError('No published graph was found at data/graph.json.')
  }
  if (!response.ok) {
    throw new GraphFormatError(`The published graph could not be loaded (HTTP ${response.status}).`)
  }
  return parseGraphText(await response.text())
}

function asFormatError(error: unknown): GraphFormatError {
  if (error instanceof GraphFormatError) return error
  return new GraphFormatError('The graph could not be read.', [error instanceof Error ? error.message : String(error)])
}
