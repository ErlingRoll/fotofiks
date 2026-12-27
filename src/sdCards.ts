import { readResponse, type ImportResponse } from './media'
import type { SavedSdCard } from './settings'

export interface SdCard extends SavedSdCard {
  drive: string
}

export interface ConnectedCards {
  supported: boolean
  cards: SdCard[]
  mountChoices?: SdCard[]
  mountWarning?: string
}

interface CardFile {
  name: string
  path: string
  size: number
}

export class SdCardDisconnectedError extends Error {
  constructor() {
    super('The selected SD card is disconnected. Reconnect it to continue.')
  }
}

export async function listSdCards(signal: AbortSignal, selectedId?: string): Promise<ConnectedCards> {
  const selected = selectedId && /^linux-[0-9a-f]{64}$/.test(selectedId) ? selectedId : 'auto'
  return readResponse(await fetch('/api/sd-cards', {
    signal, method: 'POST', headers: { 'X-Fotofix-Card': selected },
  }), 'Could not check for SD cards.')
}

export async function listCardFiles(cardId: string): Promise<CardFile[]> {
  const url = `/api/sd-cards/${encodeURIComponent(cardId)}/media`
  return readResponse(await fetch(url, { cache: 'no-store' }), 'Could not find files on the SD card.')
}

export async function importCardFile(cardId: string, file: CardFile, folderId: string | null, checkFirst: boolean): Promise<ImportResponse> {
  const query = new URLSearchParams({ path: file.path })
  if (checkFirst) query.set('checkFirst', '1')
  if (folderId) query.set('folderId', folderId)
  const response = await fetch(`/api/sd-cards/${encodeURIComponent(cardId)}/import?${query}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
  })
  if (response.status === 410) throw new SdCardDisconnectedError()
  return readResponse(response, 'Could not import this SD card file.')
}
