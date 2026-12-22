import cytoscape from 'cytoscape'
import { useEffect, useImperativeHandle, useRef, type Ref } from 'react'
import { nodeKey, stylesheet, toElements } from '../graph/cytoscapeConfig'
import type { GraphModel } from '../graph/model'

export interface GraphCanvasHandle {
  zoomIn(): void
  zoomOut(): void
  /** Fit the given users (or everything visible) into view. */
  fit(indices?: number[]): void
  center(index: number): void
}

interface Props {
  ref?: Ref<GraphCanvasHandle>
  model: GraphModel
  positions: Float32Array
  /** 1 = visible, 0 = filtered out, per node. */
  visibility: Uint8Array
  selected: number | null
  path: number[] | null
  showLabels: boolean
  onSelect: (index: number | null) => void
}

const MAX_FIT_ZOOM = 1.6

export default function GraphCanvas(props: Props) {
  const { ref, model, positions, visibility, selected, path, showLabels, onSelect } = props
  const container = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const selectRef = useRef(onSelect)
  useEffect(() => {
    selectRef.current = onSelect
  })

  useEffect(() => {
    const element = container.current!
    const large = model.edges.length > 3000
    const cy = cytoscape({
      container: element,
      elements: toElements(model, positions),
      style: stylesheet(model.edges.length),
      layout: { name: 'preset' },
      minZoom: 0.02,
      maxZoom: 4,
      autounselectify: true,
      boxSelectionEnabled: false,
      // Keep large graphs responsive while panning and zooming.
      hideEdgesOnViewport: large,
      textureOnViewport: large,
      pixelRatio: model.nodes.length > 4000 ? 1 : 'auto',
    })
    cyRef.current = cy
    showAll(cy, cy.elements(), false)

    cy.on('tap', 'node', (event) => selectRef.current(event.target.data('index') as number))
    cy.on('tap', (event) => {
      if (event.target === cy) selectRef.current(null)
    })
    cy.on('dbltap', 'node', (event) => showAll(cy, event.target.closedNeighborhood(), true))
    cy.on('mouseover', 'node', (event) => {
      event.target.addClass('hover')
      element.style.cursor = 'pointer'
    })
    cy.on('mouseout', 'node', (event) => {
      event.target.removeClass('hover')
      element.style.cursor = ''
    })

    const observer = new ResizeObserver(() => cy.resize())
    observer.observe(element)
    return () => {
      observer.disconnect()
      cy.destroy()
      cyRef.current = null
    }
  }, [model, positions])

  useEffect(() => {
    const cy = cyRef.current
    cy?.batch(() => {
      cy.nodes().forEach((node) => {
        node.toggleClass('hidden', visibility[node.data('index') as number] === 0)
      })
    })
  }, [model, positions, visibility])

  useEffect(() => {
    const cy = cyRef.current
    cy?.batch(() => highlight(cy, selected, path))
  }, [model, positions, selected, path])

  useEffect(() => {
    cyRef.current?.nodes().toggleClass('no-label', !showLabels)
  }, [model, positions, showLabels])

  useImperativeHandle(ref, () => {
    const zoomBy = (factor: number) => {
      const cy = cyRef.current
      if (!cy) return
      cy.stop()
      cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } })
    }
    return {
      zoomIn: () => zoomBy(1.35),
      zoomOut: () => zoomBy(1 / 1.35),
      fit: (indices) => {
        const cy = cyRef.current
        if (!cy) return
        const elements = indices
          ? indices.reduce((all, i) => all.union(cy.getElementById(nodeKey(i))), cy.collection())
          : cy.elements()
        showAll(cy, elements, true)
      },
      // Deferred one frame so a newly opened panel has resized the canvas first.
      center: (index) => {
        requestAnimationFrame(() => {
          const cy = cyRef.current
          if (!cy) return
          cy.resize()
          const { x, y } = cy.getElementById(nodeKey(index)).position()
          const zoom = Math.max(cy.zoom(), 1)
          animateView(cy, zoom, { x: cy.width() / 2 - zoom * x, y: cy.height() / 2 - zoom * y })
        })
      },
    }
  }, [])

  return <div ref={container} className="graph-canvas" aria-label="Friendship graph" role="img" />
}

function showAll(cy: cytoscape.Core, elements: cytoscape.CollectionReturnValue, animate: boolean): void {
  const visible = elements.filter(':visible')
  if (visible.empty()) return
  const box = visible.boundingBox()
  const padding = Math.min(48, cy.width() * 0.08)
  const fit = Math.min((cy.width() - 2 * padding) / box.w, (cy.height() - 2 * padding) / box.h, MAX_FIT_ZOOM)
  const zoom = Math.max(fit, cy.minZoom())
  const pan = { x: cy.width() / 2 - (zoom * (box.x1 + box.x2)) / 2, y: cy.height() / 2 - (zoom * (box.y1 + box.y2)) / 2 }
  if (animate) animateView(cy, zoom, pan)
  else cy.viewport({ zoom, pan })
}

function animateView(cy: cytoscape.Core, zoom: number, pan: cytoscape.Position): void {
  cy.stop()
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) cy.viewport({ zoom, pan })
  else cy.animate({ zoom, pan }, { duration: 350, easing: 'ease-out-cubic' })
}

/** Emphasise the selected user's direct connections, or a path between two users. */
function highlight(cy: cytoscape.Core, selected: number | null, path: number[] | null): void {
  cy.elements().removeClass('dim neighbor current active on-path')
  if (selected === null && !path) return
  cy.elements().addClass('dim')

  if (path) {
    path.forEach((index, step) => {
      const node = cy.getElementById(nodeKey(index))
      node.removeClass('dim').addClass('on-path')
      if (step > 0) node.edgesWith(cy.getElementById(nodeKey(path[step - 1]))).removeClass('dim').addClass('on-path')
    })
  } else if (selected !== null) {
    const node = cy.getElementById(nodeKey(selected))
    // Friendships among the neighbors stay visible too: they show how the circle is linked.
    const circle = node.closedNeighborhood('node').union(node)
    circle.removeClass('dim')
    circle.edgesWith(circle).removeClass('dim')
    node.neighborhood('node').addClass('neighbor')
    node.connectedEdges().addClass('active')
  }
  if (selected !== null) cy.getElementById(nodeKey(selected)).removeClass('dim').addClass('current')
}
