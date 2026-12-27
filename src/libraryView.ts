import type { LibraryItem } from './media'

export const initialFilters = { query: '', album: '', tag: '', kind: '', membership: '' }
export type LibraryFilters = typeof initialFilters
export const orders = {
  newest: 'Newest first', oldest: 'Oldest first', name: 'Name A–Z', reverse: 'Name Z–A', size: 'Largest first',
}
export type LibraryOrder = keyof typeof orders

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

export function isArchived(item: LibraryItem) {
  return item.versions.some(file => file.archived)
}

export function orderLibrary(items: LibraryItem[], order: LibraryOrder) {
  // groupMedia preserves newest import first, including the arrival of a companion file.
  if (order === 'newest') return items
  if (order === 'oldest') return items.slice().reverse()
  if (order === 'size') {
    const bytes = (item: LibraryItem) => item.versions.reduce((sum, file) => sum + file.size, 0)
    return items.slice().sort((a, b) => bytes(b) - bytes(a))
  }
  const direction = order === 'name' ? 1 : -1
  return items.slice().sort((a, b) => direction * collator.compare(a.versions[0].name, b.versions[0].name))
}

export function filterLibrary(items: LibraryItem[], filters: LibraryFilters, projectSources: Set<string> | null) {
  const { query, album, tag, kind, membership } = filters
  const text = query.trim().toLowerCase()
  return items.filter((item) =>
    (!text || item.versions.some((version) => version.name.toLowerCase().includes(text)) ||
      item.tags.some((name) => name.toLowerCase().includes(text)) ||
      item.albums.some((name) => name.toLowerCase().includes(text))) &&
    (!kind || (kind === 'raw' ? item.versions.some((file) => file.extension === '.arw') : item.versions[0].kind === kind)) &&
    (!membership || !projectSources || item.versions.some((file) => projectSources.has(file.id)) === (membership === 'in')) &&
    (!album || item.albums.includes(album)) &&
    (!tag || (tag === 'untagged' ? item.tags.length === 0 : item.tags.includes(tag.slice(1)))),
  )
}

export function checkRange(current: Set<string>, visible: LibraryItem[], anchor: string | null, id: string, checked: boolean) {
  const next = new Set(current)
  const start = anchor ? visible.findIndex((item) => item.id === anchor) : -1
  const end = visible.findIndex((item) => item.id === id)
  const targets = start < 0 || end < 0 ? [{ id }] : visible.slice(Math.min(start, end), Math.max(start, end) + 1)
  for (const item of targets) {
    if (checked) next.add(item.id)
    else next.delete(item.id)
  }
  return next
}
