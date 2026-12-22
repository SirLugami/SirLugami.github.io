/** Controls and legend floating over the graph canvas. */
import { depthLabel, nodeColor, DEPTH_COLORS } from '../graph/appearance'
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
  if (model.maxDepth === null) return null
  const depths = Math.min(model.maxDepth + 1, DEPTH_COLORS.length)
  return (
    <ul className="legend" aria-label="Node colors: distance from seed">
      {Array.from({ length: depths }, (_, depth) => (
        <li key={depth}>
          <span className="dot" style={{ background: nodeColor(depth) }} aria-hidden="true" />
          {depthLabel(depth)}
          {depth === DEPTH_COLORS.length - 1 && model.maxDepth !== null && model.maxDepth > depth && '+'}
        </li>
      ))}
    </ul>
  )
}
