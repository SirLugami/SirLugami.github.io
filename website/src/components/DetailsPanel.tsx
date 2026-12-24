import { useMemo, useState } from 'react'
import { STATUS_LABELS, depthLabel, nodeColor } from '../graph/appearance'
import {
  compareNames,
  degree,
  edgeInfoBetween,
  friendListKnown,
  mutualCounts,
  mutualFriends,
  mutualKnown,
  type GraphModel,
} from '../graph/model'
import { Icon } from './Icons'
import { SearchBox } from './SearchBox'
import { format } from './StatsPanel'
import { UserList } from './UserSummary'

const LIST_LIMIT = 100

interface Props {
  model: GraphModel
  index: number
  path: number[] | null
  focused: boolean
  onSelect: (index: number) => void
  onClose: () => void
  onCenter: () => void
  onToggleFocus: () => void
  onFindPath: (target: number) => void
  onClearPath: () => void
}

export function DetailsPanel(props: Props) {
  const { model, index, path, focused, onSelect } = props
  const node = model.nodes[index]
  const [showAll, setShowAll] = useState(false)
  const mutual = useMemo(() => mutualCounts(model, index), [model, index])
  const connections = useMemo(
    () =>
      [...model.neighbors[index]].sort(
        (a, b) =>
          (mutual.get(b) ?? 0) - (mutual.get(a) ?? 0) ||
          degree(model, b) - degree(model, a) ||
          compareNames(model, a, b),
      ),
    [model, index, mutual],
  )
  const anonymized = model.metadata.source === 'anonymized'
  const color = nodeColor(node.depth, node.status)
  const mutualLabel = (other: number) => {
    const count = mutual.get(other) ?? 0
    const base = mutualKnown(model, index, other)
      ? `${count} mutual`
      : count > 0
        ? `≥ ${count} mutual`
        : 'mutual unknown'
    const info = edgeInfoBetween(model, index, other)
    const firstSource = info?.sources?.[0]
    if (!firstSource) return base
    const extra = (info?.sources?.length ?? 1) > 1 ? ` +${(info?.sources?.length ?? 1) - 1}` : ''
    return `${base} · ${shortSource(firstSource)}${extra}`
  }
  const nodeSource = node.sources?.length ? node.sources.join(', ') : model.metadata.source
  const checkedDate = node.lastCheckedAt
    ? new Date(node.lastCheckedAt).toLocaleDateString(undefined, { dateStyle: 'medium' })
    : undefined

  return (
    <aside className="details" aria-label="User details">
      <header className="details-header">
        <span className="avatar" style={{ color, borderColor: color }} aria-hidden="true">
          {initials(node.displayName)}
        </span>
        <div className="details-names">
          <h2>{node.displayName}</h2>
          <p>{node.unnamed ? 'Name not available' : `@${node.username}`}</p>
        </div>
        <button type="button" className="icon-button" aria-label="Close details" onClick={props.onClose}>
          <Icon name="close" />
        </button>
      </header>

      <div className="chips">
        {node.depth !== undefined && (
          <span className="chip">{node.depth === 0 ? 'Seed user' : `${depthLabel(node.depth)} from seed`}</span>
        )}
        <span className="chip">
          {format(connections.length)} {connections.length === 1 ? 'connection' : 'connections'}
        </span>
        {node.status !== undefined && (
          <span className={`chip${node.status === 'friend_not_available' ? ' chip-unavailable' : ''}`}>
            {node.status === 'expanded' ? 'Friend list collected' : STATUS_LABELS[node.status]}
          </span>
        )}
      </div>

      <dl className="facts">
        <dt>User ID</dt>
        <dd className="mono">{anonymized ? 'Hidden' : node.id}</dd>
        {node.friendCount !== undefined && (
          <>
            <dt title="Includes friends who are not part of this graph">Roblox friends</dt>
            <dd>{format(node.friendCount)}</dd>
          </>
        )}
        {node.status !== undefined && (
          <>
            <dt>Friend list</dt>
            <dd>{STATUS_LABELS[node.status]}</dd>
          </>
        )}
        {nodeSource && (
          <>
            <dt>Data source</dt>
            <dd>{nodeSource}</dd>
          </>
        )}
        {checkedDate && (
          <>
            <dt>Last checked</dt>
            <dd>{checkedDate}</dd>
          </>
        )}
      </dl>
      {anonymized && <p className="hint">Names and IDs are replaced in this public export.</p>}

      <div className="button-row">
        {node.profileUrl && (
          <a className="button" href={node.profileUrl} target="_blank" rel="noopener noreferrer">
            <Icon name="external" />
            Roblox profile
          </a>
        )}
        <button type="button" className="button ghost" onClick={props.onCenter}>
          <Icon name="target" />
          Center
        </button>
        <button type="button" className="button ghost" aria-pressed={focused} onClick={props.onToggleFocus}>
          <Icon name="focus" />
          Focus
        </button>
      </div>

      <section className="panel-section" aria-labelledby="path-heading">
        <h3 id="path-heading">Find path to another user</h3>
        <SearchBox model={model} label="Find path to user" placeholder="Type a name…" onPick={props.onFindPath} />
        {path && (
          <>
            <div className="section-title">
              <span className="hint">
                {path.length - 1} {path.length === 2 ? 'step' : 'steps'} apart
              </span>
              <button type="button" className="link-button" onClick={props.onClearPath}>
                Clear path
              </button>
            </div>
            <UserList model={model} indices={path} onPick={onSelect} meta={(i) => (i === index ? 'start' : '')} />
          </>
        )}
      </section>

      {model.seedIndex !== null && model.seedIndex !== index && (
        <MutualFriends model={model} index={index} seed={model.seedIndex} onSelect={onSelect} />
      )}

      <section className="panel-section" aria-labelledby="connections-heading">
        <h3 id="connections-heading">Connections</h3>
        {connections.length === 0 ? (
          <p className="hint">No connections to other users in this graph.</p>
        ) : (
          <>
            {node.status !== undefined && node.status !== 'expanded' && (
              <p className="hint">Only links from collected friend lists are shown.</p>
            )}
            <UserList
              model={model}
              indices={showAll ? connections : connections.slice(0, LIST_LIMIT)}
              onPick={onSelect}
              meta={mutualLabel}
            />
            {!showAll && connections.length > LIST_LIMIT && (
              <button type="button" className="link-button" onClick={() => setShowAll(true)}>
                Show all {format(connections.length)}
              </button>
            )}
          </>
        )}
      </section>
    </aside>
  )
}

/** Who the selected user and the seed (the owner of a collector export) both know. */
function MutualFriends(props: { model: GraphModel; index: number; seed: number; onSelect: (index: number) => void }) {
  const { model, index, seed, onSelect } = props
  const [showAll, setShowAll] = useState(false)
  const shared = useMemo(() => mutualFriends(model, index, seed), [model, index, seed])
  const complete = mutualKnown(model, index, seed)
  const uncollected = friendListKnown(model, index) ? seed : index

  return (
    <section className="panel-section" aria-labelledby="mutual-heading">
      <h3 id="mutual-heading">Mutual friends with {model.nodes[seed].displayName}</h3>
      {!complete && (
        <p className="hint">
          {shared.length > 0 ? 'Possibly incomplete' : 'Unknown'}: the friend list of{' '}
          {model.nodes[uncollected].displayName} was not collected.
        </p>
      )}
      {complete && shared.length === 0 && <p className="hint">No mutual friends in this graph.</p>}
      {shared.length > 0 && (
        <UserList model={model} indices={showAll ? shared : shared.slice(0, LIST_LIMIT)} onPick={onSelect} />
      )}
      {!showAll && shared.length > LIST_LIMIT && (
        <button type="button" className="link-button" onClick={() => setShowAll(true)}>
          Show all {format(shared.length)}
        </button>
      )}
    </section>
  )
}

/** Shorten collector provenance labels for the connections list. */
function shortSource(source: string): string {
  if (source.includes('friends/find')) return 'friends/find'
  if (source.includes('Get User')) return 'Get User'
  return source.length > 24 ? `${source.slice(0, 23)}…` : source
}

function initials(name: string): string {
  const words = name.split(/[\s_]+/).filter(Boolean)
  const letters = words.length > 1 ? [words[0], words[words.length - 1]] : words
  return letters.map((word) => [...word][0]?.toUpperCase() ?? '').join('') || '?'
}
