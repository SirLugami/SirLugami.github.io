import { useEffect, useState } from 'react'
import { computeLayout, toLayoutRequest } from '../graph/layout'
import type { LayoutMessage } from '../graph/layout.worker'
import type { GraphModel } from '../graph/model'

export type LayoutState = { status: 'computing'; progress: number } | { status: 'ready'; positions: Float32Array }

/** Computes node positions in a web worker so the page stays responsive. */
export function useLayout(model: GraphModel): LayoutState {
  const [result, setResult] = useState<{ model: GraphModel; state: LayoutState } | null>(null)

  useEffect(() => {
    const request = toLayoutRequest(model)
    const done = (positions: Float32Array) => setResult({ model, state: { status: 'ready', positions } })
    const inline = () => done(computeLayout(request))

    if (typeof Worker === 'undefined') {
      inline()
      return
    }
    const worker = new Worker(new URL('../graph/layout.worker.ts', import.meta.url), { type: 'module' })
    worker.onmessage = (event: MessageEvent<LayoutMessage>) => {
      if (event.data.type === 'progress') {
        setResult({ model, state: { status: 'computing', progress: event.data.value } })
      } else {
        done(event.data.positions)
        worker.terminate()
      }
    }
    worker.onerror = () => {
      worker.terminate()
      inline()
    }
    worker.postMessage(request)
    return () => worker.terminate()
  }, [model])

  return result?.model === model ? result.state : { status: 'computing', progress: 0 }
}
