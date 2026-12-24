import { nodeColor } from '../graph/appearance'
import { degree, type GraphModel } from '../graph/model'

/** One-line representation of a user, used in search results and lists. */
export function UserSummary({ model, index, meta }: { model: GraphModel; index: number; meta?: string }) {
  const node = model.nodes[index]
  const count = degree(model, index)
  return (
    <>
      <span className="dot" style={{ background: nodeColor(node.depth, node.status) }} aria-hidden="true" />
      <span className="user-names">
        <span className="user-display">{node.displayName}</span>
        <span className="user-handle">
          {node.unnamed ? 'Name not available' : `@${node.username}`}
          {node.status === 'inaccessible' && ' · unavailable'}
        </span>
      </span>
      <span className="user-meta">{meta ?? `${count} ${count === 1 ? 'link' : 'links'}`}</span>
    </>
  )
}

interface ListProps {
  model: GraphModel
  indices: number[]
  onPick: (index: number) => void
  meta?: (index: number) => string
}

export function UserList({ model, indices, onPick, meta }: ListProps) {
  return (
    <ul className="user-list">
      {indices.map((index) => (
        <li key={index}>
          <button type="button" onClick={() => onPick(index)}>
            <UserSummary model={model} index={index} meta={meta?.(index)} />
          </button>
        </li>
      ))}
    </ul>
  )
}
