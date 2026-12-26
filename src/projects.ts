import type { Development } from './DevelopControls'
import { readResponse } from './media'

export interface Project {
  id: string
  name: string
  review?: string
  selected?: number
  captures?: number
  skipped?: number
  located?: number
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

export interface ImageAdjustments extends Development {
  brightness: number
  contrast: number
  saturation: number
  warmth: number
  rotation: number
  flip: boolean
  crop: 'original' | 'square' | 'landscape' | 'portrait'
  preset: 'original' | 'clean' | 'golden' | 'film' | 'noir' | 'vivid' | 'custom'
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

export async function listProjects(signal: AbortSignal): Promise<Project[]> {
  return readResponse(await fetch('/api/projects', { signal }), 'Could not load projects.')
}

export async function createProject(name: string): Promise<Project> {
  const response = await fetch('/api/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
  return readResponse(response, 'Could not create the project.')
}

export async function listProjectEdits(projectId: string, signal: AbortSignal): Promise<ImageEdit[]> {
  return readResponse(await fetch(`/api/projects/${projectId}/edits`, { signal }), 'Could not load saved edits.')
}
