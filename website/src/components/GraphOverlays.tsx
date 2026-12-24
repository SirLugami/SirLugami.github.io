/** Controls and legend floating over the graph canvas. */
import {
  DEPTH_COLORS,
  FRIEND_NOT_AVAILABLE_COLOR,
  PERMISSION_DENIED_COLOR,
  STATUS_LABELS,
  TEMPORARY_ERROR_COLOR,
  depthLabel,
  nodeColor,
} from '../graph/appearance'
import type { GraphModel } from '../graph/model'
import { EXPANSION_STATUSES, type ExpansionStatus } from '../graph/types'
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

const STATUS_DOT_COLORS: Partial<Record<ExpansionStatus, string>> = {
  friend_not_available: FRIEND_NOT_AVAILABLE_COLOR,
  permission_denied: PERMISSION_DENIED_COLOR,
  temporary_error: TEMPORARY_ERROR_COLOR,
}

export function Legend({ model }: { model: GraphModel }) {
  const present = EXPANSION_STATUSES.filter((status) => model.nodes.some((node) => node.status === status))
  const depths = model.maxDepth === null ? 0 : Math.min(model.maxDepth + 1, DEPTH_COLORS.length)
  if (depths === 0 && present.length === 0) return null
  return (
    <ul className="legend" aria-label="Node colors">
      {Array.from({ length: depths }, (_, depth) => (
        <li key={depth}>
          <span className="dot" style={{ background: nodeColor(depth) }} aria-hidden="true" />
          {depthLabel(depth)}
          {depth === DEPTH_COLORS.length - 1 && model.maxDepth !== null && model.maxDepth > depth && '+'}
        </li>
      ))}
      {present
        .filter((status) => status !== 'expanded')
        .map((status) => (
          <li key={status}>
            {status === 'not_expanded' ? (
              <span className="dot dot-dashed" aria-hidden="true" />
            ) : (
              <span className="dot" style={{ background: STATUS_DOT_COLORS[status] }} aria-hidden="true" />
            )}
            {STATUS_LABELS[status]}
          </li>
        ))}
    </ul>
  )
}
