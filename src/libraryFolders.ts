import { readResponse } from './media'

export interface LibraryFolder {
  id: string
  parentId: string | null
  name: string
}

export async function listFolders(): Promise<LibraryFolder[]> {
  return readResponse(await fetch('/api/media/folders'), 'Could not load library folders.')
}

export async function createFolder(parentId: string | null, name: string): Promise<LibraryFolder> {
  const response = await fetch('/api/media/folders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ parentId, name }),
  })
  return readResponse(response, 'Could not create the folder.')
}

export async function moveFiles(itemIds: string[], folderId: string | null): Promise<void> {
  const response = await fetch('/api/media/folder', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ itemIds, folderId }),
  })
  if (!response.ok) await readResponse(response, 'Could not move the file.')
}
