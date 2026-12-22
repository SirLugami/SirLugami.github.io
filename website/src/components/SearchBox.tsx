import { useId, useMemo, useState, type KeyboardEvent, type Ref } from 'react'
import type { GraphModel } from '../graph/model'
import { searchUsers } from '../graph/search'
import { Icon } from './Icons'
import { UserSummary } from './UserSummary'

interface Props {
  model: GraphModel
  label: string
  placeholder: string
  onPick: (index: number) => void
  inputRef?: Ref<HTMLInputElement>
}

/** Accessible combobox over usernames, display names and IDs. */
export function SearchBox({ model, label, placeholder, onPick, inputRef }: Props) {
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const results = useMemo(() => searchUsers(model, query), [model, query])
  const listId = useId()
  const showList = open && query.trim() !== ''

  function pick(index: number, input: HTMLElement | null) {
    setQuery('')
    setOpen(false)
    input?.blur()
    onPick(index)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setOpen(true)
      setActive((value) => Math.min(value + 1, results.length - 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((value) => Math.max(value - 1, 0))
    } else if (event.key === 'Enter' && results[active] !== undefined) {
      event.preventDefault()
      pick(results[active], event.currentTarget)
    } else if (event.key === 'Escape') {
      event.preventDefault()
      if (query) setQuery('')
      else event.currentTarget.blur()
    }
  }

  return (
    <div className="search">
      <Icon name="search" />
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-label={label}
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList && results.length > 0 ? `${listId}-${active}` : undefined}
        placeholder={placeholder}
        value={query}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => {
          setQuery(event.target.value)
          setActive(0)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {showList && (
        <ul className="search-results" role="listbox" id={listId}>
          {results.length === 0 && <li className="search-empty">No users match “{query.trim()}”</li>}
          {results.map((index, i) => (
            <li
              key={index}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActive(i)}
              onClick={() => pick(index, document.activeElement as HTMLElement | null)}
            >
              <UserSummary model={model} index={index} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
