import { computeLayout, type LayoutRequest } from './layout'

export type LayoutMessage = { type: 'progress'; value: number } | { type: 'done'; positions: Float32Array }

self.onmessage = (event: MessageEvent<LayoutRequest>) => {
  const positions = computeLayout(event.data, (value) => {
    self.postMessage({ type: 'progress', value } satisfies LayoutMessage)
  })
  self.postMessage({ type: 'done', positions } satisfies LayoutMessage, { transfer: [positions.buffer] })
}
