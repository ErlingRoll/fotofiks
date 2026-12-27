export interface MediaLabels {
  albums: string[]
  tags: string[]
}

export interface PhotoPoint {
  lat: number
  lng: number
}

export interface MediaItem extends MediaLabels {
  archived?: boolean
  location?: PhotoPoint | null
  id: string
  name: string
  extension: string
  kind: 'image' | 'video'
  size: number
  importedAt: string
  folderId: string | null
  captureKey: string | null
  previewUrl: string | null
  fallbackUrl?: string
  thumbnailUrl: string | null
}

export interface LibraryItem extends MediaLabels {
  id: string
  versions: [MediaItem] | [jpeg: MediaItem, raw: MediaItem]
}

export interface ImportResponse {
  item: MediaItem
  duplicate: boolean
}

const extensions = [
  '.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif', '.arw',
  '.mp4', '.m4v', '.mov', '.webm',
]

export const acceptedFiles = extensions.join(',')

export function isMediaFile(file: File) {
  const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  return extensions.includes(extension)
}

export async function listMedia(): Promise<MediaItem[]> {
  const response = await fetch('/api/media')
  if (!response.ok) throw new Error('Could not load the library.')
  return response.json()
}

// Web Crypto needs a complete buffer. Stream larger files as usual, and
// keep imports working in browsers without Web Crypto (e.g. plain HTTP).
async function fileDigest(file: File) {
  if (file.size > 64 * 1024 * 1024 || !globalThis.crypto?.subtle) return null
  try {
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
  } catch {
    return null
  }
}

export async function importMedia(file: File, folderId: string | null, checkFirst: boolean): Promise<ImportResponse> {
  if (checkFirst) {
    const digest = await fileDigest(file)
    if (digest) {
      const check = new URLSearchParams({ digest })
      if (folderId) check.set('folderId', folderId)
      const response = await fetch(`/api/media/check?${check}`, { method: 'POST' })
      if (response.ok) {
        const existing: ImportResponse | null = await response.json()
        if (existing?.duplicate && existing.item.id === digest) return existing
      }
    }
  }
  const query = new URLSearchParams({ name: file.name })
  if (folderId) query.set('folderId', folderId)
  const response = await fetch(`/api/media?${query}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  })

  return readResponse(response, 'Could not import the file.')
}

export async function setArchived(itemIds: string[], archived: boolean) {
  const response = await fetch('/api/media/archive', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ itemIds, archived }),
  })
  if (!response.ok) await readResponse(response, 'Could not update the archive.')
}

export interface LabelChange {
  kind: 'album' | 'tag'
  action: 'add' | 'remove'
  name: string
}

export async function changeMediaLabels(itemIds: string[], change: LabelChange): Promise<Record<string, MediaLabels>> {
  const response = await fetch('/api/media/labels', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ itemIds, ...change }),
  })
  return readResponse(response, 'Could not save the organization change.')
}

export async function readResponse<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail ?? fallback)
  }
  return response.json()
}

export function mergeMedia(current: MediaItem[], incoming: MediaItem[]) {
  const byId = new Map(current.map((item) => [item.id, item]))
  for (const item of incoming) byId.set(item.id, item)
  return [...byId.values()].sort((a, b) => b.importedAt.localeCompare(a.importedAt) || a.id.localeCompare(b.id))
}

export function groupMedia(items: MediaItem[]): LibraryItem[] {
  const byCapture = new Map<string, MediaItem[]>()
  const keyFor = (item: MediaItem) => `${item.folderId ?? ''}:${item.captureKey}`
  for (const item of items) {
    if (!item.captureKey) continue
    const key = keyFor(item)
    const matching = byCapture.get(key)
    if (matching) matching.push(item)
    else byCapture.set(key, [item])
  }

  return items.flatMap<LibraryItem>((item) => {
    const matches = item.captureKey ? byCapture.get(keyFor(item)) : undefined
    if (matches?.length === 2) {
      const [newer, earlier] = matches
      const [raw, jpeg] = newer.extension === '.arw' ? [newer, earlier] : [earlier, newer]
      if (raw.extension === '.arw' && (jpeg.extension === '.jpg' || jpeg.extension === '.jpeg')) {
        if (item.id !== newer.id) return []
        return [{
          // Keep the first imported file's identity when its companion arrives later.
          id: earlier.id,
          versions: [jpeg, raw],
          albums: [...new Set([...jpeg.albums, ...raw.albums])],
          tags: [...new Set([...jpeg.tags, ...raw.tags])],
        }]
      }
    }
    return [{ id: item.id, versions: [item], albums: item.albums, tags: item.tags }]
  })
}

export function displayedVersion(item: LibraryItem, rawPreferences: Set<string>): MediaItem {
  const [primary, raw] = item.versions
  return raw && rawPreferences.has(raw.id) ? raw : primary
}

export function formatType(extension: string) {
  if (extension === '.jpg' || extension === '.jpeg') return 'JPEG'
  if (extension === '.arw') return 'RAW'
  return extension.slice(1).toUpperCase()
}

export function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`
}
