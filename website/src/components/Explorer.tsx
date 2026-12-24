/**
 * The dashboard for one loaded graph. App remounts it (via `key`) for every new
 * dataset, so selection and filters never refer to stale node indices.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { computeVisibility, countVisible, DEFAULT_FILTERS, type Filters } from '../graph/filters'
import { buildModel, computeStats, shortestPath } from '../graph/model'
import type { GraphData } from '../graph/types'
import type { DataSource } from '../hooks/useGraphData'
import { useHotkeys } from '../hooks/useHotkeys'
import { useLayout } from '../hooks/useLayout'
import type { Notify } from '../hooks/useNotices'
import { DataStatus } from './DataStatus'
import { DetailsPanel } from './DetailsPanel'
import { FilterPanel } from './FilterPanel'
import GraphCanvas, { type GraphCanvasHandle } from './GraphCanvas'
import { Legend, ZoomControls } from './GraphOverlays'
import { SearchBox } from './SearchBox'
import { StateOverlay } from './StateOverlay'
import { format, MostConnected, MostMutual, StatsPanel } from './StatsPanel'
import { TopBar } from './TopBar'

interface Props {
  data: GraphData
  source: DataSource
  onImport: () => void
  onShowPublished: () => void
  notify: Notify
}

export function Explorer({ data, source, onImport, onShowPublished, notify }: Props) {
  const model = useMemo(() => buildModel(data), [data])
  const stats = useMemo(() => computeStats(model), [model])
  const layout = useLayout(model)
  const [selected, setSelected] = useState<number | null>(null)
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS)
  const [showLabels, setShowLabels] = useState(true)
  const [path, setPath] = useState<number[] | null>(null)
  const [panelOpen, setPanelOpen] = useState(false) // drawer on small screens
  const graph = useRef<GraphCanvasHandle>(null)
  const searchInput = useRef<HTMLInputElement>(null)

  const visibility = useMemo(() => computeVisibility(model, filters, selected), [model, filters, selected])
  const visibleCounts = useMemo(() => countVisible(model, visibility), [model, visibility])

  /** Resets filters if they would hide any of the given users. */
  function reveal(indices: number[], selection: number): void {
    const next = computeVisibility(model, filters, selection)
    if (indices.every((i) => next[i])) return
    setFilters(DEFAULT_FILTERS)
    notify({ id: 'filters-reset', tone: 'info', title: 'Filters were reset to show this user.' })
  }

  /** Selection from search or a list: make sure the user is visible and centered. */
  function selectUser(index: number): void {
    setSelected(index)
    setPath(null)
    setPanelOpen(false)
    reveal([index], index)
    graph.current?.center(index)
  }

  function selectOnCanvas(index: number | null): void {
    setSelected(index)
    setPath(null)
    setPanelOpen(false)
    if (index === null) setFilters((f) => (f.focusHops ? { ...f, focusHops: 0 } : f))
  }

  function findPath(target: number): void {
    if (selected === null) return
    const found = shortestPath(model, selected, target)
    if (!found) {
      setPath(null)
      const names = [model.nodes[selected].displayName, model.nodes[target].displayName]
      notify({ id: 'no-path', tone: 'info', title: `No chain of friendships links ${names[0]} and ${names[1]}.` })
      return
    }
    reveal(found, selected)
    setPath(found)
  }

  useEffect(() => {
    if (path) graph.current?.fit(path)
  }, [path])

  // Refit when focus mode starts, ends, or moves to another user.
  const wasFocused = useRef(false)
  useEffect(() => {
    const focused = filters.focusHops > 0 && selected !== null
    if (focused || wasFocused.current) graph.current?.fit()
    wasFocused.current = focused
  }, [filters.focusHops, selected])

  useHotkeys({
    '/': () => searchInput.current?.focus(),
    Escape: () => {
      if (panelOpen) setPanelOpen(false)
      else if (path) setPath(null)
      else selectOnCanvas(null)
    },
    '+': () => graph.current?.zoomIn(),
    '=': () => graph.current?.zoomIn(),
    '-': () => graph.current?.zoomOut(),
    f: () => graph.current?.fit(),
    '0': () => graph.current?.fit(),
  })

  const empty = model.nodes.length === 0

  return (
    <div className="app">
      <TopBar
        search={
          <SearchBox
            model={model}
            inputRef={searchInput}
            label="Search users"
            placeholder="Search by username…  ( / )"
            onPick={selectUser}
          />
        }
        status={<DataStatus source={source} metadata={data.metadata} />}
        onImport={onImport}
        onShowPublished={source.kind === 'file' ? onShowPublished : undefined}
        onTogglePanel={() => setPanelOpen((open) => !open)}
        panelOpen={panelOpen}
      />

      <main className="workspace">
        <aside className={`sidebar${panelOpen ? ' open' : ''}`} aria-label="Statistics and filters">
          <StatsPanel model={model} stats={stats} />
          <FilterPanel
            model={model}
            filters={filters}
            onChange={setFilters}
            showLabels={showLabels}
            onShowLabels={setShowLabels}
            hasSelection={selected !== null}
            visibleUsers={visibleCounts.users}
          />
          <MostConnected model={model} stats={stats} onPick={selectUser} />
          <MostMutual model={model} stats={stats} onPick={selectUser} />
          <p className="disclaimer">Unofficial project, not affiliated with Roblox Corporation.</p>
        </aside>
        {panelOpen && <div className="scrim" onClick={() => setPanelOpen(false)} />}

        <div className="stage-column">
          <div className="stage">
            {empty ? (
              <StateOverlay tone="empty" title="This graph has no users yet">
                <p>Open an export from the collector. The file stays in your browser.</p>
                <button type="button" className="button" onClick={onImport}>
                  Import JSON
                </button>
              </StateOverlay>
            ) : layout.status === 'computing' ? (
              <StateOverlay tone="loading" title={`Arranging ${format(model.nodes.length)} users…`} progress={layout.progress} />
            ) : (
              <>
                <GraphCanvas
                  ref={graph}
                  model={model}
                  positions={layout.positions}
                  visibility={visibility}
                  selected={selected}
                  path={path}
                  showLabels={showLabels}
                  onSelect={selectOnCanvas}
                />
                {visibleCounts.users === 0 && (
                  <StateOverlay tone="empty" title="No users match these filters">
                    <button type="button" className="button" onClick={() => setFilters(DEFAULT_FILTERS)}>
                      Reset filters
                    </button>
                  </StateOverlay>
                )}
                <div className="stage-footer">
                  <Legend model={model} />
                  <p className="stage-count">
                    {format(visibleCounts.users)} users · {format(visibleCounts.connections)} connections
                  </p>
                </div>
                <ZoomControls
                  onZoomIn={() => graph.current?.zoomIn()}
                  onZoomOut={() => graph.current?.zoomOut()}
                  onFit={() => graph.current?.fit()}
                />
              </>
            )}
          </div>
        </div>

        {selected !== null && (
          <DetailsPanel
            key={selected}
            model={model}
            index={selected}
            path={path}
            focused={filters.focusHops > 0}
            onSelect={selectUser}
            onClose={() => selectOnCanvas(null)}
            onCenter={() => graph.current?.center(selected)}
            onToggleFocus={() => setFilters((f) => ({ ...f, focusHops: f.focusHops ? 0 : 1 }))}
            onFindPath={findPath}
            onClearPath={() => setPath(null)}
          />
        )}
      </main>
    </div>
  )
}
