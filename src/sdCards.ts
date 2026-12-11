import { readResponse, type ImportResponse } from './media'
import type { SavedSdCard } from './settings'

export interface SdCard extends SavedSdCard {
  drive: string
}

export interface ConnectedCards {
  supported: boolean
  cards: SdCard[]
}

interface CardFile {
  name: string
  path: string
}

export class SdCardDisconnectedError extends Error {
  constructor() {
    super('The selected SD card is disconnected. Reconnect it to continue.')
  }
}

export async function listSdCards(signal: AbortSignal): Promise<ConnectedCards> {
  return readResponse(await fetch('/api/sd-cards', { signal }), 'Could not check for SD cards.')
}

export async function listCardFiles(cardId: string): Promise<CardFile[]> {
  const url = `/api/sd-cards/${encodeURIComponent(cardId)}/media`
  return readResponse(await fetch(url, { cache: 'no-store' }), 'Could not find files on the SD card.')
}

export async function importCardFile(cardId: string, file: CardFile, folderId: string | null): Promise<ImportResponse> {
  const query = new URLSearchParams({ path: file.path })
  if (folderId) query.set('folderId', folderId)
  const response = await fetch(`/api/sd-cards/${encodeURIComponent(cardId)}/import?${query}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
  })
  if (response.status === 410) throw new SdCardDisconnectedError()
  return readResponse(response, 'Could not import this SD card file.')
}
