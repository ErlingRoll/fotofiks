import type { LibraryFolder } from './libraryFolders'
import { readResponse } from './media'
import type { ImageAdjustments } from './projects'

export interface CaptionPoint { x: number; y: number }

export interface PhotoOverlay {
  text: string
  icon: 'none' | 'flower' | 'heart' | 'sparkles' | 'mountain' | 'norway' | 'denmark' | 'sweden'
  position: `${'top' | 'bottom'}-${'left' | 'center' | 'right'}`
  size: 'small' | 'medium' | 'large'
  appearance: 'rose' | 'paper' | 'dusk'
  point?: CaptionPoint
}

export interface PhotoDraft {
  url: string
  width: number
  height: number
  caption: { url: string; x: number; y: number; width: number; height: number; margin: number } | null
}

export interface ProjectItem {
  id: string
  folderId: string | null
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
  editedUrl: string | null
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

function albumCoverUrl(projectId: string) {
  return `/api/projects/${encodeURIComponent(projectId)}/album/cover`
}

export async function getAlbumCover(projectId: string, signal: AbortSignal): Promise<string | null> {
  const response = await fetch(albumCoverUrl(projectId), { signal })
  return (await readResponse<{ coverItemId: string | null }>(response, 'Could not load the album cover.')).coverItemId
}

export async function setAlbumCover(projectId: string, coverItemId: string | null): Promise<string | null> {
  const response = await fetch(albumCoverUrl(projectId), request('PATCH', { coverItemId }))
  return (await readResponse<{ coverItemId: string | null }>(response, 'Could not save the album cover.')).coverItemId
}

export async function addProjectItems(projectId: string, sourceIds: string[], folderId: string | null,
  afterItemId: string | null): Promise<{ items: ProjectItem[]; added: number }> {
  const response = await fetch(itemsUrl(projectId), request('POST', { sourceIds, folderId, afterItemId }))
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
  patch: Partial<Pick<ProjectItem, 'title' | 'caption' | 'style' | 'folderId' | 'adjustments' | 'overlay'>> & { naviSuggestion?: ImageAdjustments }): Promise<ProjectItem> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}`, request('PATCH', patch))
  return readResponse(response, 'Could not save the changes.')
}

export async function previewProjectItem(projectId: string, itemId: string, adjustments: ImageAdjustments,
  overlay: PhotoOverlay | null, signal: AbortSignal): Promise<Blob> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}/preview`, request('POST', { adjustments, overlay }, signal))
  if (!response.ok) await readResponse(response, 'Could not render the preview.')
  return response.blob()
}

export async function previewPhotoLayers(projectId: string, itemId: string, adjustments: ImageAdjustments,
  overlay: PhotoOverlay | null, signal: AbortSignal): Promise<PhotoDraft> {
  const response = await fetch(`${itemsUrl(projectId)}/${itemId}/preview?layers=1`, request('POST', { adjustments, overlay }, signal))
  return readResponse(response, 'Could not render the photo preview.')
}

function foldersUrl(projectId: string) {
  return `/api/projects/${encodeURIComponent(projectId)}/folders`
}

export async function listProjectFolders(projectId: string, signal: AbortSignal): Promise<LibraryFolder[]> {
  return readResponse(await fetch(foldersUrl(projectId), { signal }), 'Could not load project folders.')
}

export async function createProjectFolder(projectId: string, name: string, parentId: string | null): Promise<LibraryFolder> {
  const response = await fetch(foldersUrl(projectId), request('POST', { name, parentId }))
  return readResponse(response, 'Could not create the folder.')
}

export async function deleteProjectFolder(projectId: string, id: string) {
  return readResponse(await fetch(`${foldersUrl(projectId)}/${id}`, { method: 'DELETE' }), 'Could not delete the folder.')
}
