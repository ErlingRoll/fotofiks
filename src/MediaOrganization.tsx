import { useId, useState, type FormEvent } from 'react'
import {
  LuFolder as Folder, LuPlus as Plus, LuSearch as Search, LuTag as Tag, LuX as X,
} from 'react-icons/lu'
import type { LabelChange, LibraryItem, MediaLabels } from './media'

export interface LibraryFilters {
  query: string
  album: string
  tag: string
}

export const initialFilters: LibraryFilters = { query: '', album: '', tag: '' }

export function filterLibrary(items: LibraryItem[], { query, album, tag }: LibraryFilters) {
  const text = query.trim().toLowerCase()
  return items.filter((item) =>
    item.versions.some((version) => version.name.toLowerCase().includes(text)) &&
    (!album || item.albums.includes(album)) &&
    (!tag || (tag === 'untagged' ? item.tags.length === 0 : item.tags.includes(tag.slice(1)))),
  )
}

function sortedNames(names: Iterable<string>) {
  return [...names].sort((first, second) => first.localeCompare(second))
}

export function libraryLabels(items: LibraryItem[]): MediaLabels {
  return {
    albums: sortedNames(new Set(items.flatMap((item) => item.albums))),
    tags: sortedNames(new Set(items.flatMap((item) => item.tags))),
  }
}

export function LibraryFilterControls({ filters, labels, onChange }: {
  filters: LibraryFilters
  labels: MediaLabels
  onChange: (filters: LibraryFilters) => void
}) {
  const activeTag = filters.tag.startsWith(':') ? filters.tag.slice(1) : ''
  return (
    <div className="library-filters" role="group" aria-label="Filter library">
      <div className="library-search">
        <Search size={15} aria-hidden="true" />
        <input
          className="field"
          type="search"
          aria-label="Search by filename"
          placeholder="Search by filename"
          value={filters.query}
          onChange={(event) => onChange({ ...filters, query: event.currentTarget.value })}
        />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <select className="field" aria-label="Filter by album" value={filters.album}
          onChange={(event) => onChange({ ...filters, album: event.currentTarget.value })}>
          <option value="">All albums</option>
          {filters.album && !labels.albums.includes(filters.album) && <option>{filters.album}</option>}
          {labels.albums.map((name) => <option key={name}>{name}</option>)}
        </select>
        <select className="field" aria-label="Filter by tag" value={filters.tag}
          onChange={(event) => onChange({ ...filters, tag: event.currentTarget.value })}>
          <option value="">All tags</option>
          <option value="untagged">Untagged</option>
          {activeTag && !labels.tags.includes(activeTag) && <option value={filters.tag}>{activeTag}</option>}
          {labels.tags.map((name) => <option key={name} value={`:${name}`}>{name}</option>)}
        </select>
      </div>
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
      {bulk && (
        <p className="text-xs font-semibold text-muted" role="status">
          {items.length ? `${items.length} selected` : 'Select items in the library to organize them.'}
        </p>
      )}
      {items.length > 0 && (
        <div className="organization-editors">
          <LabelEditor kind="tag" items={items} suggestions={labels.tags} disabled={disabled} onChange={onChange} />
          <LabelEditor kind="album" items={items} suggestions={labels.albums} disabled={disabled} onChange={onChange} />
        </div>
      )}
    </section>
  )
}
