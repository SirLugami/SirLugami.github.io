import { STATUS_LABELS } from '../graph/appearance'
import { DEFAULT_FILTERS, isFiltering, type Filters } from '../graph/filters'
import type { GraphModel } from '../graph/model'
import { EXPANSION_STATUSES } from '../graph/types'
import { format } from './StatsPanel'

interface Props {
  model: GraphModel
  filters: Filters
  onChange: (filters: Filters) => void
  showLabels: boolean
  onShowLabels: (value: boolean) => void
  hasSelection: boolean
  visibleUsers: number
}

export function FilterPanel(props: Props) {
  const { model, filters, onChange, showLabels, onShowLabels, hasSelection, visibleUsers } = props
  const update = (patch: Partial<Filters>) => onChange({ ...filters, ...patch })
  // Cap the buttons so very deep merged datasets do not crowd the panel.
  const depthSteps = model.maxDepth !== null && model.maxDepth > 1 ? range(1, Math.min(model.maxDepth - 1, 9)) : []
  const sliderMax = Math.min(model.maxDegree, 30)
  const statusCounts = EXPANSION_STATUSES.map((status) => ({
    status,
    count: model.nodes.filter((node) => (node.status ?? 'expanded') === status).length,
  })).filter((entry) => entry.count > 0)
  const hasStatuses = model.nodes.some((node) => node.status !== undefined)
  const toggleStatus = (status: (typeof EXPANSION_STATUSES)[number]) =>
    update({
      statuses: filters.statuses.includes(status)
        ? filters.statuses.filter((s) => s !== status)
        : [...filters.statuses, status],
    })

  return (
    <section className="panel-section" aria-labelledby="filter-heading">
      <div className="section-title">
        <h2 id="filter-heading">Filters</h2>
        {isFiltering(filters) && (
          <button type="button" className="link-button" onClick={() => onChange(DEFAULT_FILTERS)}>
            Reset
          </button>
        )}
      </div>

      {depthSteps.length > 0 && (
        <div className="field">
          <span className="field-label">Distance from seed</span>
          <Segmented
            label="Distance from seed"
            value={filters.maxDepth}
            options={[...depthSteps.map((d) => ({ value: d as number | null, label: `≤ ${d}` })), { value: null, label: 'All' }]}
            onChange={(maxDepth) => update({ maxDepth })}
          />
        </div>
      )}

      {hasStatuses && statusCounts.length > 1 && (
        <fieldset className="field status-filter">
          <legend className="field-label">Expansion status</legend>
          {statusCounts.map(({ status, count }) => (
            <label key={status} className="status-option">
              <input
                type="checkbox"
                checked={filters.statuses.includes(status)}
                onChange={() => toggleStatus(status)}
              />
              <span>{STATUS_LABELS[status]}</span>
              <span className="status-count">{format(count)}</span>
            </label>
          ))}
          {filters.statuses.length > 0 && (
            <span className="hint">Showing only the checked statuses.</span>
          )}
        </fieldset>
      )}

      {sliderMax > 1 && (
        <label className="field">
          <span className="field-label">
            Minimum connections <output>{filters.minConnections}</output>
          </span>
          <input
            type="range"
            min={0}
            max={sliderMax}
            value={filters.minConnections}
            onChange={(event) => update({ minConnections: Number(event.target.value) })}
          />
        </label>
      )}

      <div className="field">
        <span className="field-label">Focus on selected user</span>
        <Segmented
          label="Focus on selected user"
          value={filters.focusHops}
          disabled={!hasSelection}
          options={[
            { value: 0, label: 'Off' },
            { value: 1, label: '1 step' },
            { value: 2, label: '2 steps' },
          ]}
          onChange={(focusHops) => update({ focusHops })}
        />
        {!hasSelection && <span className="hint">Select a user to focus on their circle.</span>}
      </div>

      <Toggle
        label="Hide unconnected users"
        checked={filters.hideUnconnected}
        onChange={(hideUnconnected) => update({ hideUnconnected })}
      />
      <Toggle label="Show names" checked={showLabels} onChange={onShowLabels} />

      {visibleUsers < model.nodes.length && (
        <p className="hint">
          Showing {format(visibleUsers)} of {format(model.nodes.length)} users.
        </p>
      )}
    </section>
  )
}

function Segmented<T extends number | null>(props: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (value: T) => void
  disabled?: boolean
}) {
  return (
    <div className="segmented" role="group" aria-label={props.label}>
      {props.options.map((option) => (
        <button
          key={String(option.value)}
          type="button"
          aria-pressed={option.value === props.value}
          disabled={props.disabled}
          onClick={() => props.onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <span>{label}</span>
      <input type="checkbox" role="switch" checked={checked} onChange={(event) => onChange(event.target.checked)} />
    </label>
  )
}

function range(from: number, to: number): number[] {
  return Array.from({ length: to - from + 1 }, (_, i) => from + i)
}
