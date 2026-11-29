import { readResponse } from './media'

export interface Project {
  id: string
  name: string
}

export interface ImageEdit {
  id: string
  projectId: string
  sourceId: string
  sourceName: string
  name: string
  createdAt: string
  previewUrl: string
}

export interface ImageAdjustments {
  brightness: number
  contrast: number
  saturation: number
  rotation: number
  flip: boolean
  crop: 'original' | 'square' | 'landscape' | 'portrait'
}

const activeProjectKey = 'fotofix.active-project'

export function readActiveProject(): string | null {
  try {
    return localStorage.getItem(activeProjectKey)
  } catch {
    return null
  }
}

export function saveActiveProject(project: Project | null) {
  try {
    if (project) localStorage.setItem(activeProjectKey, project.id)
    else localStorage.removeItem(activeProjectKey)
  } catch {
    // The selection still applies for this session.
  }
}

function jsonRequest(body: object, signal?: AbortSignal): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  }
}

export async function listProjects(signal: AbortSignal): Promise<Project[]> {
  return readResponse(await fetch('/api/projects', { signal }), 'Could not load projects.')
}

export async function createProject(name: string): Promise<Project> {
  return readResponse(await fetch('/api/projects', jsonRequest({ name })), 'Could not create the project.')
}

export async function listProjectEdits(projectId: string, signal: AbortSignal): Promise<ImageEdit[]> {
  return readResponse(await fetch(`/api/projects/${projectId}/edits`, { signal }), 'Could not load saved edits.')
}

export async function previewImageEdit(projectId: string, sourceId: string, adjustments: ImageAdjustments, signal: AbortSignal) {
  const response = await fetch(`/api/projects/${projectId}/preview`, jsonRequest({ sourceId, adjustments }, signal))
  if (!response.ok) await readResponse(response, 'Could not preview this edit.')
  return response.blob()
}

export async function saveImageEdit(projectId: string, sourceId: string, adjustments: ImageAdjustments): Promise<ImageEdit> {
  const response = await fetch(`/api/projects/${projectId}/edits`, jsonRequest({ sourceId, adjustments }))
  return readResponse(response, 'Could not save this edit.')
}
