/** Controls and legend floating over the graph canvas. */
import { depthLabel, nodeColor, DEPTH_COLORS, UNAVAILABLE_COLOR } from '../graph/appearance'
import type { GraphModel } from '../graph/model'
import { Icon } from './Icons'

export function ZoomControls(props: { onZoomIn: () => void; onZoomOut: () => void; onFit: () => void }) {
  return (
    <div className="zoom-controls" role="toolbar" aria-label="Graph view" aria-orientation="vertical">
      <button type="button" className="icon-button" aria-label="Zoom in" title="Zoom in (+)" onClick={props.onZoomIn}>
        <Icon name="plus" />
      </button>
      <button type="button" className="icon-button" aria-label="Zoom out" title="Zoom out (−)" onClick={props.onZoomOut}>
        <Icon name="minus" />
      </button>
      <button type="button" className="icon-button" aria-label="Fit to screen" title="Fit to screen (F)" onClick={props.onFit}>
        <Icon name="fit" />
      </button>
    </div>
  )
}

export function Legend({ model }: { model: GraphModel }) {
  const unavailable = model.nodes.some((node) => node.status === 'inaccessible')
  if (model.maxDepth === null && !unavailable) return null
  const depths = model.maxDepth === null ? 0 : Math.min(model.maxDepth + 1, DEPTH_COLORS.length)
  return (
    <ul className="legend" aria-label="Node colors">
      {Array.from({ length: depths }, (_, depth) => (
        <li key={depth}>
          <span className="dot" style={{ background: nodeColor(depth) }} aria-hidden="true" />
          {depthLabel(depth)}
          {depth === DEPTH_COLORS.length - 1 && model.maxDepth !== null && model.maxDepth > depth && '+'}
        </li>
      ))}
      {unavailable && (
        <li>
          <span className="dot" style={{ background: UNAVAILABLE_COLOR }} aria-hidden="true" />
          Unavailable
        </li>
      )}
    </ul>
  )
}
