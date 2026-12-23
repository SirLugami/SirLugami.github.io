import type { GraphModel, GraphStats } from '../graph/model'
import { UserList } from './UserSummary'

export function StatsPanel({ model, stats }: { model: GraphModel; stats: GraphStats }) {
  const depth = model.metadata.crawlDepth ?? model.maxDepth
  const tiles: Array<[string, string, string?]> = [
    ['Users', format(stats.users)],
    ['Connections', format(stats.connections)],
    ['Avg. per user', stats.averageDegree.toFixed(1)],
    ['Unconnected', format(stats.unconnected)],
    ['Groups', format(stats.components), 'Separate clusters of users linked to each other'],
    ['Largest group', format(stats.largestComponent)],
    ['Crawl depth', depth === null ? '–' : String(depth)],
    ['Density', `${(stats.density * 100).toFixed(1)}%`, 'Share of all possible connections that exist'],
  ]
  return (
    <section className="panel-section" aria-labelledby="stats-heading">
      <h2 id="stats-heading">Overview</h2>
      {model.metadata.coverage === 'owner_friends_only' && (
        <p className="hint coverage-note">
          Only the owner’s friend list was collected. Links between friends are unknown, not absent.
        </p>
      )}
      <dl className="stat-grid">
        {tiles.map(([label, value, hint]) => (
          <div key={label} className="stat" title={hint}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

export function MostConnected({ model, stats, onPick }: { model: GraphModel; stats: GraphStats; onPick: (i: number) => void }) {
  if (stats.topUsers.length === 0) return null
  return (
    <section className="panel-section" aria-labelledby="top-heading">
      <h2 id="top-heading">Most connected</h2>
      <UserList model={model} indices={stats.topUsers} onPick={onPick} />
    </section>
  )
}

export function format(value: number): string {
  return value.toLocaleString()
}
