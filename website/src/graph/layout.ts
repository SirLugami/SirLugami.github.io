/** Force-directed layout with d3-force. Runs in a worker for responsiveness. */
import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationNodeDatum,
} from 'd3-force'
import type { GraphModel } from './model'
import { nodeSize } from './appearance'

export interface LayoutRequest {
  count: number
  /** Flat list of node index pairs. */
  links: Uint32Array
  radii: Float32Array
}

export function toLayoutRequest(model: GraphModel): LayoutRequest {
  const links = new Uint32Array(model.edges.length * 2)
  model.edges.forEach(([a, b], i) => {
    links[2 * i] = a
    links[2 * i + 1] = b
  })
  const radii = new Float32Array(model.neighbors.map((list) => nodeSize(list.length) / 2))
  return { count: model.nodes.length, links, radii }
}

/** Returns x/y pairs for each node. Deterministic for identical input. */
export function computeLayout(request: LayoutRequest, onProgress?: (fraction: number) => void): Float32Array {
  const { count, links, radii } = request
  const nodes: Array<SimulationNodeDatum & { index: number }> = Array.from({ length: count }, (_, index) => ({
    index,
  }))
  const edges = []
  for (let i = 0; i < links.length; i += 2) edges.push({ source: links[i], target: links[i + 1] })

  const ticks = count <= 1500 ? 320 : count <= 6000 ? 220 : 140
  const simulation = forceSimulation(nodes)
    .force('link', forceLink(edges).distance(55))
    .force('charge', forceManyBody().strength(-210).distanceMax(900).theta(count > 3000 ? 1.2 : 0.9))
    .force('x', forceX(0).strength(0.07))
    .force('y', forceY(0).strength(0.07))
    .force('collide', forceCollide<SimulationNodeDatum & { index: number }>((node) => radii[node.index] + 6))
    .alphaDecay(1 - Math.pow(0.001, 1 / ticks))
    .stop()

  for (let tick = 0; tick < ticks; tick++) {
    simulation.tick()
    if (onProgress && tick % 10 === 0) onProgress(tick / ticks)
  }

  const positions = new Float32Array(count * 2)
  nodes.forEach((node, i) => {
    positions[2 * i] = node.x ?? 0
    positions[2 * i + 1] = node.y ?? 0
  })
  return positions
}
