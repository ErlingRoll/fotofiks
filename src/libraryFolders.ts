import { readResponse, type MediaItem } from './media'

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

export function countFolderFiles(folders: LibraryFolder[], files: MediaItem[]): Map<string | null, number> {
  const children = new Map<string | null, LibraryFolder[]>()
  for (const folder of folders) {
    const siblings = children.get(folder.parentId)
    if (siblings) siblings.push(folder)
    else children.set(folder.parentId, [folder])
  }

  const totals = new Map<string | null, number>()
  for (const { folderId } of files) totals.set(folderId, (totals.get(folderId) ?? 0) + 1)

  const ordered = [...(children.get(null) ?? [])]
  for (const { id } of ordered) {
    for (const child of children.get(id) ?? []) ordered.push(child)
  }

  // Add each subtree to its parent after processing its descendants.
  for (const { id, parentId } of ordered.reverse()) {
    totals.set(parentId, (totals.get(parentId) ?? 0) + (totals.get(id) ?? 0))
  }
  return totals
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
