/** Cytoscape elements and stylesheet. */
import type cytoscape from 'cytoscape'
import { nodeColor, nodeSize, nodeStatusClass } from './appearance'
import { degree, type GraphModel } from './model'

export const nodeKey = (index: number): string => `n${index}`

export function toElements(model: GraphModel, positions: Float32Array): cytoscape.ElementDefinition[] {
  // Hubs keep their labels visible further zoomed out.
  const hubCount = Math.min(12, Math.ceil(model.nodes.length * 0.08))
  const hubDegree =
    model.neighbors.map((list) => list.length).sort((a, b) => b - a)[hubCount - 1] ?? Number.POSITIVE_INFINITY

  const nodes: cytoscape.ElementDefinition[] = model.nodes.map((node, index) => ({
    group: 'nodes',
    data: {
      id: nodeKey(index),
      index,
      label: node.displayName,
      color: nodeColor(node.depth, node.status),
      size: nodeSize(degree(model, index)),
    },
    position: { x: positions[2 * index], y: positions[2 * index + 1] },
    classes: [
      degree(model, index) >= Math.max(hubDegree, 3) ? 'hub' : '',
      index === model.seedIndex ? 'seed' : '',
      nodeStatusClass(node.status),
    ].join(' '),
  }))

  const edges: cytoscape.ElementDefinition[] = model.edges.map(([a, b], i) => ({
    group: 'edges',
    data: { id: `e${i}`, source: nodeKey(a), target: nodeKey(b) },
  }))

  return [...nodes, ...edges]
}

export function stylesheet(edgeCount: number): cytoscape.StylesheetJson {
  // Fainter edges for dense graphs keep the nodes readable.
  const edgeOpacity = edgeCount > 5000 ? 0.35 : edgeCount > 1000 ? 0.45 : 0.55

  return [
    {
      selector: 'node',
      style: {
        width: 'data(size)',
        height: 'data(size)',
        'background-color': 'data(color)',
        'border-width': 1.5,
        'border-color': '#0a0d13',
        label: 'data(label)',
        color: '#c9d2e3',
        'font-family': 'ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif',
        'font-size': 11,
        'text-valign': 'bottom',
        'text-margin-y': 5,
        'text-outline-color': '#0a0d13',
        'text-outline-width': 2,
        // Overview shows hubs and the seed; other names appear when zooming in.
        'min-zoomed-font-size': 12,
      },
    },
    { selector: 'node.hub', style: { 'min-zoomed-font-size': 6 } },
    { selector: 'node.seed', style: { 'border-width': 4, 'border-color': '#fbe3a6', 'min-zoomed-font-size': 4 } },
    // Expansion-status outline rings, so depth colors stay readable: a pale
    // ring means the friend list was not collected / not checked successfully.
    { selector: 'node.status-not_expanded', style: { 'border-color': '#e2e8f0', 'border-width': 2.5 } },
    { selector: 'node.status-temporary_error', style: { 'border-color': '#fef9c3', 'border-width': 3 } },
    { selector: 'node.status-permission_denied', style: { 'border-color': '#ffe4cf', 'border-width': 3 } },
    { selector: 'node.status-friend_not_available', style: { 'border-color': '#fecaca', 'border-width': 2.5 } },
    { selector: 'node.hover', style: { 'border-width': 3, 'border-color': '#ffffff', 'min-zoomed-font-size': 0 } },
    {
      selector: 'edge',
      style: {
        width: 1,
        'line-color': '#4a5670',
        'line-opacity': edgeOpacity,
        'curve-style': 'haystack',
        'haystack-radius': 0,
      },
    },
    { selector: 'node.dim', style: { opacity: 0.16, 'text-opacity': 0 } },
    { selector: 'edge.dim', style: { opacity: 0.12 } },
    { selector: 'node.neighbor', style: { 'min-zoomed-font-size': 7, 'z-index': 10 } },
    { selector: 'edge.active', style: { 'line-color': '#8ab4ff', 'line-opacity': 0.9, width: 1.8, 'z-index': 10 } },
    {
      selector: 'node.current',
      style: {
        'border-width': 4,
        'border-color': '#ffffff',
        'font-size': 13,
        'font-weight': 'bold',
        'min-zoomed-font-size': 0,
        'z-index': 30,
      },
    },
    { selector: 'node.on-path', style: { 'border-width': 3, 'border-color': '#ffd76a', 'min-zoomed-font-size': 0 } },
    { selector: 'edge.on-path', style: { 'line-color': '#ffd76a', 'line-opacity': 1, width: 3.5, 'z-index': 20 } },
    { selector: 'node.no-label', style: { 'text-opacity': 0 } },
    { selector: '.hidden', style: { display: 'none' } },
  ]
}
