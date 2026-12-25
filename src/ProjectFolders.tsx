import { useState } from 'react'
import { LuFolder, LuFolderOpen, LuFolderPlus, LuLayers, LuTrash2 } from 'react-icons/lu'
import type { LibraryFolder } from './libraryFolders'
import type { ProjectItem } from './projectMedia'

export type FolderView = 'all' | string | null
export const dragType = 'application/x-fotofix-project-item'

export function folderTree(folders: LibraryFolder[]) {
  const children = new Map<string | null, LibraryFolder[]>()
  for (const folder of folders) {
    const siblings = children.get(folder.parentId) ?? []
    siblings.push(folder)
    children.set(folder.parentId, siblings)
  }
  const tree: (LibraryFolder & { depth: number; path: string })[] = []
  function visit(parent: string | null, depth: number, prefix: string) {
    const siblings = children.get(parent) ?? []
    for (const folder of siblings.sort((a, b) => a.name.localeCompare(b.name))) {
      const path = prefix + folder.name
      tree.push({ ...folder, depth, path })
      visit(folder.id, depth + 1, path + ' / ')
    }
  }
  visit(null, 0, '')
  return tree
}

export function ProjectFolders({ tree, items, view, disabled, onOpen, onCreate, onDelete, onMove }: {
  tree: ReturnType<typeof folderTree>
  items: ProjectItem[]
  view: FolderView
  disabled: boolean
  onOpen: (id: FolderView) => void
  onCreate: (name: string) => void
  onDelete: (folder: LibraryFolder) => void
  onMove: (item: string, destination: string | null) => void
}) {
  const [target, setTarget] = useState<string>()
  const current = tree.find(folder => folder.id === view)
  const counts = new Map<string | null, number>()
  for (const { folderId } of items) counts.set(folderId, (counts.get(folderId) ?? 0) + 1)
  const empty = current && !counts.has(current.id) && !tree.some(folder => folder.parentId === current.id)
  return <nav className="project-folders" aria-label="Project folders">
    <div className="flex items-center gap-1">
      <button type="button" className="library-action" disabled={disabled} onClick={() => {
        const name = window.prompt(current ? `New folder in “${current.path}”` : 'New project folder')
        if (name?.trim()) onCreate(name.trim())
      }}><LuFolderPlus size={15} /> {current ? 'New subfolder' : 'New folder'}</button>
      {empty && <button type="button" className="icon-button ml-auto" disabled={disabled}
        title="Delete empty folder" aria-label="Delete empty folder" onClick={() => onDelete(current)}>
        <LuTrash2 size={15} /></button>}
    </div>
    {!!tree.length && <div className="project-tree">
      <button type="button" disabled={disabled} aria-current={view === 'all'} onClick={() => onOpen('all')}>
        <LuLayers /><span>All media</span>{items.length}
      </button>
      {[{ id: null, name: 'Unfiled', path: 'Unfiled', depth: 0 }, ...tree].map(({ id, name, path, depth }) => {
        const Icon = view === id ? LuFolderOpen : LuFolder
        return <button type="button" key={id ?? ''} title={path} disabled={disabled}
          aria-current={view === id} onClick={() => onOpen(id)}
          style={{ paddingLeft: 8 + Math.min(depth, 5) * 12 }}
          data-target={target === (id ?? '') || undefined}
          onDragOver={event => {
            if (disabled || !event.dataTransfer.types.includes(dragType)) return
            event.preventDefault()
            event.dataTransfer.dropEffect = 'move'
            setTarget(id ?? '')
          }}
          onDragLeave={() => setTarget(undefined)}
          onDrop={event => {
            const item = event.dataTransfer.getData(dragType)
            setTarget(undefined)
            if (disabled || !item) return
            event.preventDefault()
            onMove(item, id)
          }}>
          <Icon /><span>{name}</span>{counts.get(id) ?? 0}
        </button>
      })}
    </div>}
  </nav>
}
