import { readResponse } from './media'
import type { ImageAdjustments } from './projects'

export interface PhotoOverlay {
  text: string
  icon: 'none' | 'flower' | 'heart' | 'sparkles' | 'mountain' | 'norway' | 'denmark' | 'sweden'
  position: `${'top' | 'bottom'}-${'left' | 'center' | 'right'}`
  size: 'small' | 'medium' | 'large'
  appearance: 'rose' | 'paper' | 'dusk'
}

export interface ProjectItem {
  id: string
  projectId: string
  sourceId: string
  name: string
  extension: string
  kind: 'image' | 'video'
  size: number
  title: string
  caption: string
  style: 'classic' | 'playful' | 'artsy'
  adjustments: ImageAdjustments
  overlay: PhotoOverlay | null
  previewUrl: string
  thumbnailUrl?: string | null
  originalUrl: string
}

function itemsUrl(projectId: string) {
  return `/api/projects/${encodeURIComponent(projectId)}/items`
}

function request(method: string, body: object, signal?: AbortSignal): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal }
}

export async function listProjectItems(projectId: string, signal: AbortSignal): Promise<ProjectItem[]> {
  return readResponse(await fetch(itemsUrl(projectId), { signal }), 'Could not load the project media.')
}

export async function addProjectItems(projectId: string, sourceIds: string[]): Promise<{ items: ProjectItem[]; added: number }> {
  const response = await fetch(itemsUrl(projectId), request('POST', { sourceIds }))
  return readResponse(response, 'Could not add the selection to the project.')
}

export async function orderProjectItems(projectId: string, itemIds: string[]): Promise<ProjectItem[]> {
  const response = await fetch(`${itemsUrl(projectId)}/order`, request('PATCH', { itemIds }))
  return readResponse(response, 'Could not change the album order.')
}

export async function removeProjectItem(projectId: string, itemId: string): Promise<ProjectItem[]> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}`, { method: 'DELETE' })
  return readResponse(response, 'Could not remove this copy.')
}

export async function updateProjectItem(projectId: string, itemId: string,
  patch: Partial<Pick<ProjectItem, 'title' | 'caption' | 'style' | 'adjustments' | 'overlay'>>): Promise<ProjectItem> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}`, request('PATCH', patch))
  return readResponse(response, 'Could not save the changes.')
}

export async function previewProjectItem(projectId: string, itemId: string, adjustments: ImageAdjustments,
  overlay: PhotoOverlay | null, signal: AbortSignal): Promise<Blob> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}/preview`, request('POST', { adjustments, overlay }, signal))
  if (!response.ok) await readResponse(response, 'Could not render the preview.')
  return response.blob()
}
