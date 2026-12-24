import { useCallback, useEffect, useRef, useState } from 'react'
import { mergeGraphs } from '../graph/merge'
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

  /**
   * Reads local files in the browser. One file replaces the current graph
   * (the original behavior); several files are merged into one graph with
   * users and edges deduplicated. On failure the current graph is kept.
   */
  const importFiles = useCallback(async (files: File[]): Promise<GraphFormatError | null> => {
    try {
      if (files.length === 0) return null
      for (const file of files) {
        if (file.size > MAX_FILE_BYTES) {
          throw new GraphFormatError(
            `${file.name} is larger than ${MAX_FILE_BYTES / 1024 / 1024} MB.`,
          )
        }
      }
      const inputs = await Promise.all(
        files.map(async (file) => ({ label: file.name, data: parseGraphText(await file.text()) })),
      )
      const data = mergeGraphs(inputs)
      const version = ++generation.current
      const name = files.length === 1 ? files[0].name : files.map((file) => file.name).join(' + ')
      setState({ status: 'ready', data, source: { kind: 'file', name }, version })
      return null
    } catch (error) {
      return asFormatError(error)
    }
  }, [])

  const importFile = useCallback(
    async (file: File): Promise<GraphFormatError | null> => importFiles([file]),
    [importFiles],
  )

  useEffect(() => {
    void loadPublished()
  }, [loadPublished])

  return { state, loadPublished, importFile, importFiles }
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
