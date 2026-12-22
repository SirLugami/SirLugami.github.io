import type { DataSource } from '../hooks/useGraphData'
import type { GraphMetadata } from '../graph/types'

interface Description {
  tone: 'demo' | 'published' | 'local' | 'warning'
  label: string
  detail: string
}

export function describeSource(source: DataSource, metadata: GraphMetadata): Description {
  const contents = { demo: 'demo data', anonymized: 'anonymized', collector: 'identified' }
  if (source.kind === 'file') {
    const kind = metadata.source ? ` · ${contents[metadata.source]}` : ''
    return { tone: 'local', label: 'Local file', detail: `${source.name}${kind}` }
  }
  switch (metadata.source) {
    case 'demo':
      return { tone: 'demo', label: 'Demo data', detail: 'Synthetic, not real users' }
    case 'anonymized':
      return { tone: 'published', label: 'Published', detail: 'Anonymized export' }
    case 'collector':
      return { tone: 'warning', label: 'Published', detail: 'Identified data' }
    default:
      return { tone: 'published', label: 'Published', detail: 'data/graph.json' }
  }
}

export function DataStatus({ source, metadata }: { source: DataSource; metadata: GraphMetadata }) {
  const { tone, label, detail } = describeSource(source, metadata)
  const generated = metadata.generatedAt
    ? new Date(metadata.generatedAt).toLocaleDateString(undefined, { dateStyle: 'medium' })
    : null
  const hint = source.kind === 'file' ? 'Read in your browser only; nothing is uploaded.' : 'Loaded from this site.'

  return (
    <div className={`data-status tone-${tone}`} role="status" aria-label="Data source" title={hint}>
      <span className="status-dot" aria-hidden="true" />
      <div>
        <strong>{label}</strong>
        <span>
          {detail}
          {generated && ` · ${generated}`}
        </span>
      </div>
    </div>
  )
}
