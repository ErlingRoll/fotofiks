export interface SavedSdCard {
  id: string
  label: string
}

interface Settings {
  sdCard: SavedSdCard | null
}

const key = 'fotofix.settings'
const rawPreviewsKey = 'fotofix.raw-previews'

export function readSettings(): Settings {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null')?.sdCard
    if (typeof saved?.id === 'string' && typeof saved.label === 'string') {
      return { sdCard: { id: saved.id, label: saved.label } }
    }
  } catch {
    // A new selection can replace missing or unreadable settings.
  }
  return { sdCard: null }
}

export function saveSettings(settings: Settings) {
  localStorage.setItem(key, JSON.stringify(settings))
}

export function readRawPreferences(): Set<string> {
  try {
    const saved = JSON.parse(localStorage.getItem(rawPreviewsKey) ?? 'null')
    if (Array.isArray(saved)) return new Set(saved.filter((id) => typeof id === 'string'))
  } catch {
    // Fall back to JPEG when saved preferences cannot be loaded.
  }
  return new Set()
}

export function saveRawPreferences(preferences: Set<string>) {
  try {
    localStorage.setItem(rawPreviewsKey, JSON.stringify([...preferences]))
  } catch {
    // The selection still applies for the current session.
  }
}
