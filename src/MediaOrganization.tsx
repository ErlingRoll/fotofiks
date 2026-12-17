import { useId, useState, type FormEvent } from 'react'
import {
  LuArrowDownUp as Sort, LuFolder as Folder, LuGrid3X3 as Grid, LuPlus as Plus, LuSearch as Search,
  LuSlidersHorizontal as Filters, LuTag as Tag, LuX as X,
} from 'react-icons/lu'
import type { LabelChange, LibraryItem, MediaLabels } from './media'
import { initialFilters, orders, type LibraryFilters, type LibraryOrder } from './libraryView'

function sortedNames(names: Iterable<string>) {
  return [...names].sort((first, second) => first.localeCompare(second))
}

export function libraryLabels(items: LibraryItem[]): MediaLabels {
  return {
    albums: sortedNames(new Set(items.flatMap((item) => item.albums))),
    tags: sortedNames(new Set(items.flatMap((item) => item.tags))),
  }
}

export function LibraryFilterControls({ filters, labels, onChange, order, onOrder, compact, onCompact, hasProject }: {
  filters: LibraryFilters
  labels: MediaLabels
  onChange: (filters: LibraryFilters) => void
  order: LibraryOrder
  onOrder: (order: LibraryOrder) => void
  compact: boolean
  onCompact: (compact: boolean) => void
  hasProject: boolean
}) {
  const activeTag = filters.tag.startsWith(':') ? filters.tag.slice(1) : ''
  const count = [filters.album, filters.tag, filters.kind, filters.membership].filter(Boolean).length
  const [expanded, setExpanded] = useState(false)
  return (
    <div className="library-filters" role="group" aria-label="Filter library">
      <div className="library-search">
        <Search size={15} aria-hidden="true" />
        <input className="field" type="search" aria-label="Search by filename, tag or album"
          placeholder="Search files, tags or albums" value={filters.query}
          onChange={(event) => onChange({ ...filters, query: event.currentTarget.value })} />
      </div>
      <button type="button" className="button button-secondary library-filter-toggle"
        aria-expanded={expanded} aria-label={count ? `Filters, ${count} active` : 'Filters'} title="Filters"
        onClick={() => setExpanded(!expanded)}>
        <Filters size={15} aria-hidden="true" /><span>Filters</span>{count || null}
      </button>
      <label className="library-sort" title={`Sort by · ${orders[order]}`}>
        <Sort size={15} aria-hidden="true" />
        <select className="field" aria-label="Sort files" value={order}
          onChange={(event) => onOrder(event.target.value as LibraryOrder)}>
          {Object.entries(orders).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <button className="icon-button" type="button" aria-label="Compact grid" aria-pressed={compact}
        title={compact ? 'Larger thumbnails' : 'Compact grid'} onClick={() => onCompact(!compact)}>
        <Grid size={17} aria-hidden="true" />
      </button>
      {expanded && (
        <div className="library-filter-options">
          <select className="field" aria-label="Media type" value={filters.kind}
            onChange={(event) => onChange({ ...filters, kind: event.target.value })}>
            <option value="">All media</option>
            <option value="image">Photos</option>
            <option value="video">Videos</option>
            <option value="raw">RAW available</option>
          </select>
          <select className="field" aria-label="Filter by album" value={filters.album}
            onChange={(event) => onChange({ ...filters, album: event.target.value })}>
            <option value="">All albums</option>
            {filters.album && !labels.albums.includes(filters.album) && <option>{filters.album}</option>}
            {labels.albums.map((name) => <option key={name}>{name}</option>)}
          </select>
          <select className="field" aria-label="Filter by tag" value={filters.tag}
            onChange={(event) => onChange({ ...filters, tag: event.target.value })}>
            <option value="">All tags</option>
            <option value="untagged">Untagged</option>
            {activeTag && !labels.tags.includes(activeTag) && <option value={filters.tag}>{activeTag}</option>}
            {labels.tags.map((name) => <option key={name} value={`:${name}`}>{name}</option>)}
          </select>
          {hasProject && (
            <select className="field" aria-label="Project membership" value={filters.membership}
              onChange={(event) => onChange({ ...filters, membership: event.target.value })}>
              <option value="">Any project status</option>
              <option value="in">In this project</option>
              <option value="out">Not in this project</option>
            </select>
          )}
          {(count > 0 || filters.query) && (
            <button type="button" className="library-action" onClick={() => onChange(initialFilters)}>
              <X size={14} aria-hidden="true" /> Clear filters
            </button>
          )}
        </div>
      )}
    </div>
  )
}

type EditLabels = (change: LabelChange) => Promise<boolean>

function LabelEditor({ kind, items, suggestions, disabled, onChange }: {
  kind: LabelChange['kind']
  items: LibraryItem[]
  suggestions: string[]
  disabled: boolean
  onChange: EditLabels
}) {
  const [name, setName] = useState('')
  const suggestionsId = useId()
  const field = kind === 'album' ? 'albums' : 'tags'
  const Icon = kind === 'album' ? Folder : Tag
  const counts = new Map<string, number>()
  for (const item of items) {
    for (const label of item[field]) counts.set(label, (counts.get(label) ?? 0) + 1)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!name.trim() || disabled) return
    if (await onChange({ kind, action: 'add', name })) setName('')
  }

  return (
    <div className="min-w-0">
      <h3 className="organization-heading">
        <Icon size={15} aria-hidden="true" />
        {kind === 'album' ? 'Albums' : 'Tags'}
      </h3>
      <form className="organization-form" onSubmit={submit}>
        <input
          className="field"
          aria-label={`${kind === 'album' ? 'Album' : 'Tag'} name`}
          placeholder={`Enter ${kind === 'album' ? 'an' : 'a'} ${kind} name`}
          list={suggestionsId}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          maxLength={128}
          readOnly={disabled}
        />
        <datalist id={suggestionsId}>
          {suggestions.map((label) => <option key={label} value={label} />)}
        </datalist>
        <button className="button button-secondary" type="submit" disabled={disabled || !name.trim()}>
          <Plus size={14} aria-hidden="true" />
          Add {kind}
        </button>
      </form>
      {counts.size > 0 && (
        <ul className="organization-labels" aria-label={`Assigned ${field}`}>
          {sortedNames(counts.keys()).map((label) => {
            const count = counts.get(label)
            return (
              <li key={label} className="organization-label">
                <span className="truncate" title={label}>{label}</span>
                {count !== items.length && <span className="text-muted">{count}/{items.length}</span>}
                <button className="icon-button" type="button" disabled={disabled}
                  aria-label={`Remove ${kind} ${label}`}
                  onClick={() => void onChange({ kind, action: 'remove', name: label })}>
                  <X size={13} aria-hidden="true" />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function MediaOrganization({ items, labels, bulk, disabled, onChange }: {
  items: LibraryItem[]
  labels: MediaLabels
  bulk: boolean
  disabled: boolean
  onChange: EditLabels
}) {
  return (
    <section className="organization-panel" aria-label="Organize media">
      {bulk && !items.length && <p className="text-xs text-muted">Select files to organize them together.</p>}
      {items.length > 0 && (
        <div className="organization-editors">
          <LabelEditor kind="tag" items={items} suggestions={labels.tags} disabled={disabled} onChange={onChange} />
          <LabelEditor kind="album" items={items} suggestions={labels.albums} disabled={disabled} onChange={onChange} />
        </div>
      )}
    </section>
  )
}
