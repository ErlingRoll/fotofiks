import { readResponse } from './media'

export interface LibraryFolder {
  id: string
  parentId: string | null
  name: string
}

export interface DeletedLibraryEntries {
  folderIds: string[]
  itemIds: string[]
}

export type LibraryDeleteTarget =
  | { kind: 'folder'; id: string; name: string }
  | { kind: 'file'; id: string; name: string; paired: boolean }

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

export async function deleteLibraryEntries(
  target: { folderId: string } | { itemIds: string[] }, currentFolder: string | null,
): Promise<DeletedLibraryEntries> {
  const folder = 'folderId' in target
  const response = await fetch(folder ? `/api/media/folders/${encodeURIComponent(target.folderId)}` : '/api/media', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folderId: currentFolder, ...(folder ? {} : { itemIds: target.itemIds }) }),
  })
  return readResponse(response, 'Could not delete the library entry.')
}
