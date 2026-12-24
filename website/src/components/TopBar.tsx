import type { ReactNode } from 'react'
import { Icon, Logo } from './Icons'

interface Props {
  search?: ReactNode
  status?: ReactNode
  onImport: () => void
  /** Shown while a local file is open. */
  onShowPublished?: () => void
  onTogglePanel?: () => void
  panelOpen?: boolean
}

export function TopBar({ search, status, onImport, onShowPublished, onTogglePanel, panelOpen }: Props) {
  return (
    <header className="topbar">
      <div className="topbar-brand">
        {onTogglePanel && (
          <button
            type="button"
            className="icon-button panel-toggle"
            aria-label="Statistics and filters"
            aria-expanded={panelOpen}
            onClick={onTogglePanel}
          >
            <Icon name="sliders" />
          </button>
        )}
        <Logo />
        <h1>Roblox Social Graph</h1>
      </div>
      <div className="topbar-search">{search}</div>
      <div className="topbar-actions">
        {status}
        {onShowPublished && (
          <button type="button" className="button ghost" onClick={onShowPublished} title="Back to the published graph">
            <Icon name="refresh" />
            <span className="button-label">Published data</span>
          </button>
        )}
        <button type="button" className="button" onClick={onImport} title="Open local graph JSON file(s); select several to merge them">
          <Icon name="upload" />
          <span className="button-label">Import JSON</span>
        </button>
      </div>
    </header>
  )
}
