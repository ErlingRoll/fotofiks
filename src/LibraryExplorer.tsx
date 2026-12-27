import {
  LuArrowUp as ArrowUp, LuChevronRight as ChevronRight, LuCopyPlus as CopyPlus, LuEye as Eye,
  LuFolderInput as FolderInput, LuFolderPlus as FolderPlus, LuFolderUp as FolderUp, LuTrash2 as Trash,
} from 'react-icons/lu'
import { useEffect, useLayoutEffect, useRef, useState, type DragEvent, type FormEvent, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { toast } from 'react-toastify'
import { createFolder, type LibraryDeleteTarget, type LibraryFolder } from './libraryFolders'

type FolderAction =
  | { kind: 'create'; parentId: string | null }
  | { kind: 'move'; itemId: string }
  | { kind: 'delete'; target: LibraryDeleteTarget }

function FolderArtwork({ parent = false }: { parent?: boolean }) {
  return (
    <span className="library-card-art" aria-hidden="true">
      <span className="library-folder-shape">
        {parent && <ArrowUp size={24} strokeWidth={2.4} />}
      </span>
    </span>
  )
}

function fileCountLabel(count: number) {
  return count === 1 ? '1 file' : `${count.toLocaleString()} files`
}

function folderTrail(id: string | null, byId: Map<string, LibraryFolder>) {
  const trail: LibraryFolder[] = []
  let folder = id === null ? undefined : byId.get(id)
  while (folder) {
    trail.push(folder)
    folder = folder.parentId === null ? undefined : byId.get(folder.parentId)
  }
  return trail.reverse()
}

function FolderDialog({ action, folderId, byId, onSubmit, onClose }: {
  action: FolderAction
  folderId: string | null
  byId: Map<string, LibraryFolder>
  onSubmit: (value: string) => Promise<void>
  onClose: () => void
}) {
  const creating = action.kind === 'create'
  const deleting = action.kind === 'delete'
  const dialog = useRef<HTMLDialogElement>(null)
  const [value, setValue] = useState(creating ? '' : folderId ?? '')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const destinations = action.kind !== 'move' ? [] : Array.from(byId.values(), ({ id }) => ({
    id, path: folderTrail(id, byId).map(({ name }) => name).join(' / '),
  })).sort((a, b) => a.path.localeCompare(b.path))
  const parent = creating && action.parentId !== null ? byId.get(action.parentId) : undefined

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setError('')
    try {
      await onSubmit(value)
      dialog.current?.close()
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Could not update the library.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <dialog className="folder-dialog" ref={dialog} aria-labelledby="folder-dialog-title"
      aria-describedby={deleting ? 'folder-delete-description' : undefined} onClose={onClose}
      onCancel={(event) => { if (saving) event.preventDefault() }}>
      <form onSubmit={submit}>
        <h3 id="folder-dialog-title">{creating ? 'New folder' : deleting ? 'Delete from Library?' : 'Move to folder'}</h3>
        {creating ? (
          <label>
            Folder name <span className="text-muted">in {parent?.name ?? 'Library'}</span>
            <input className="field" autoFocus required maxLength={80} value={value} disabled={saving}
              onChange={(event) => setValue(event.target.value)} />
          </label>
        ) : deleting ? (
          <p id="folder-delete-description">
            Move <strong>{action.target.name}</strong>{action.target.kind === 'folder' ? ' and everything inside it'
              : action.target.paired ? ' and its paired JPEG or RAW version' : ''} to Fotofix’s trash?
          </p>
        ) : (
          <label>
            Destination
            <select className="field" autoFocus value={value} disabled={saving} onChange={(event) => setValue(event.target.value)}>
              <option value="">Library</option>
              {destinations.map(({ id, path }) => <option key={id} value={id}>{path}</option>)}
            </select>
          </label>
        )}
        {error && <p className="folder-error" role="alert">{error}</p>}
        <div className="folder-dialog-actions">
          <button className="button button-secondary" type="button" disabled={saving} autoFocus={deleting}
            onClick={() => dialog.current?.close()}>Cancel</button>
          <button className={`button ${deleting ? 'button-danger' : 'button-primary'}`} type="submit"
            disabled={saving || (creating && !value.trim()) || (action.kind === 'move' && value === (folderId ?? ''))}>
            {creating ? (saving ? 'Creating…' : 'Create') : deleting ? (saving ? 'Deleting…' : 'Delete') : (saving ? 'Moving…' : 'Move')}
          </button>
        </div>
      </form>
    </dialog>
  )
}

export default function LibraryExplorer({
  folders, folderId, fileCounts, ready, importing, count, actions, controls, children,
  onNavigate, onCreated, onMove, onDropImport, onBrowse, onPreview, onAdd, allowFolderDeletion, onDelete,
}: {
  folders: LibraryFolder[]
  folderId: string | null
  fileCounts: Map<string | null, number>
  ready: boolean
  importing: boolean
  count: ReactNode
  actions: ReactNode
  controls: ReactNode
  children: ReactNode
  onNavigate: (id: string | null) => void
  onCreated: (folder: LibraryFolder) => void
  onMove: (itemId: string, folderId: string | null, useChecked?: boolean) => Promise<void>
  onDropImport: (files: File[], folderId: string | null) => void
  onPreview: (itemId: string) => void
  onBrowse: (itemId: string) => void
  onAdd?: (itemId: string) => void
  allowFolderDeletion: boolean
  onDelete: (target: LibraryDeleteTarget) => Promise<void>
}) {
  const list = useRef<HTMLDivElement>(null)
  const path = useRef<HTMLElement>(null)
  const menuElement = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const draggedItem = useRef<string | null>(null)
  const [dropFolder, setDropFolder] = useState<string | null>(null)
  const [menu, setMenu] = useState<{
    x: number; y: number; folderId?: string; file?: LibraryDeleteTarget & { kind: 'file' }; parentTile: boolean
  } | null>(null)
  const [action, setAction] = useState<FolderAction | null>(null)
  const byId = new Map(folders.map((folder) => [folder.id, folder]))
  const trail = folderTrail(folderId, byId)
  const subfolders = folders.filter((folder) => folder.parentId === folderId)
  const parentId = trail.at(-1)?.parentId ?? null
  const parentName = trail.at(-2)?.name ?? 'Library'
  const menuItemId = menu?.file?.id
  const menuFolder = allowFolderDeletion && subfolders.find((folder) => folder.id === menu?.folderId)
  const deleteTarget: LibraryDeleteTarget | undefined = menu?.file ??
    (menuFolder ? { kind: 'folder', id: menuFolder.id, name: menuFolder.name } : undefined)

  useLayoutEffect(() => {
    const element = path.current
    if (element) element.scrollLeft = element.scrollWidth
  }, [folderId])

  useLayoutEffect(() => {
    const element = menuElement.current
    if (!menu || !element) return
    const { width, height } = element.getBoundingClientRect()
    element.style.left = `${Math.max(4, Math.min(menu.x, window.innerWidth - width - 4))}px`
    element.style.top = `${Math.max(4, Math.min(menu.y, window.innerHeight - height - 4))}px`
    element.querySelector('button')?.focus()
  }, [menu])

  useEffect(() => {
    if (!menu) return
    function dismiss(event: PointerEvent) {
      if (event.target instanceof Node && !menuElement.current?.contains(event.target)) setMenu(null)
    }
    const resize = () => setMenu(null)
    document.addEventListener('pointerdown', dismiss)
    window.addEventListener('resize', resize)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      window.removeEventListener('resize', resize)
    }
  }, [menu])

  function restoreFocus() {
    const target = opener.current
    if (target?.isConnected) target.focus()
    else list.current?.focus()
  }

  function openMenu(event: MouseEvent<HTMLDivElement>) {
    if (!ready || !(event.target instanceof Element)) return
    event.preventDefault()
    const trigger = event.target.closest<HTMLElement>('button, input') ?? event.currentTarget
    const file = event.target.closest<HTMLElement>('[data-library-item]')
    const bounds = trigger.getBoundingClientRect()
    opener.current = trigger
    setMenu({
      x: event.clientX || bounds.left,
      y: event.clientY || bounds.top,
      folderId: trigger.dataset.folderId,
      parentTile: trigger.hasAttribute('data-parent-tile'),
      file: file?.dataset.libraryItem ? {
        kind: 'file', id: file.dataset.libraryItem, name: file.dataset.libraryName ?? 'This file',
        paired: file.hasAttribute('data-library-paired'),
      } : undefined,
    })
  }

  function begin(next: FolderAction) {
    setMenu(null)
    setAction(next)
  }

  function navigate(id: string | null) {
    if (id === folderId) return
    onNavigate(id)
    if (list.current) list.current.scrollTop = 0
    list.current?.focus({ preventScroll: true })
  }

  function startDrag(event: DragEvent<HTMLDivElement>) {
    if (!(event.target instanceof Element)) return
    const item = event.target.closest<HTMLElement>('[data-library-item]')
    if (!ready || !item?.dataset.libraryItem) return
    draggedItem.current = item.dataset.libraryItem
    setMenu(null)
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('application/x-fotofix-media', item.dataset.libraryItem)
  }

  function endDrag() {
    draggedItem.current = null
    setDropFolder(null)
  }

  function dropTarget(id: string | null) {
    return {
      'data-drop-active': dropFolder === (id ?? '') || undefined,
      onDragOver: (event: DragEvent<HTMLButtonElement>) => {
        const moving = draggedItem.current !== null
        const importingFiles = event.dataTransfer.types.includes('Files')
        if (!ready || !(moving ? id !== folderId : importingFiles && !importing)) return
        event.preventDefault()
        event.stopPropagation()
        event.dataTransfer.dropEffect = moving ? 'move' : 'copy'
        setDropFolder(id ?? '')
      },
      onDragLeave: (event: DragEvent<HTMLButtonElement>) => {
        if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) return
        setDropFolder(null)
      },
      onDrop: (event: DragEvent<HTMLButtonElement>) => {
        const source = draggedItem.current
        endDrag()
        if (!ready) return
        if (source && id !== folderId) {
          event.preventDefault()
          event.stopPropagation()
          void onMove(source, id, true).catch((error: unknown) => {
            toast.error(error instanceof Error ? error.message : 'Could not move the files.')
          })
        } else if (event.dataTransfer.types.includes('Files')) {
          event.preventDefault()
          event.stopPropagation()
          onDropImport(Array.from(event.dataTransfer.files), id)
        }
      },
    }
  }

  return (
    <>
      <div className="explorer-toolbar">
        <nav className="folder-path" ref={path} aria-label="Library path">
          <button type="button" title="Library" aria-current={folderId === null ? 'page' : undefined} {...dropTarget(null)}
            onClick={() => navigate(null)}>Library</button>
          {trail.map(({ id, name }) => (
            <span key={id}>
              <ChevronRight size={12} aria-hidden="true" />
              <button type="button" title={name} aria-current={id === folderId ? 'page' : undefined} {...dropTarget(id)}
                onClick={() => navigate(id)}>{name}</button>
            </span>
          ))}
          {count}
        </nav>
        <button type="button" className="library-action" aria-label="New folder" title="New folder" disabled={!ready}
          onClick={(event) => {
            opener.current = event.currentTarget
            begin({ kind: 'create', parentId: folderId })
          }}><FolderPlus size={16} aria-hidden="true" /><span>New folder</span></button>
        {actions}
      </div>
      {controls}
      <div className="library-grid-scroll" ref={list} tabIndex={0} role="region" aria-label="Folder contents"
        onKeyDown={(event) => {
          if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
          const target = event.target
          if (!(target instanceof HTMLButtonElement) || !target.matches('.library-card')) return
          const grid = event.currentTarget.querySelector('.library-grid')!
          const cards = Array.from(grid.querySelectorAll<HTMLButtonElement>('.library-card'))
          const index = cards.indexOf(target)
          const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length
          const destination = {
            ArrowLeft: index - 1, ArrowRight: index + 1, ArrowUp: index - columns,
            ArrowDown: index + columns, Home: 0, End: cards.length - 1,
          }[event.key]
          if (destination === undefined) return
          event.preventDefault()
          const card = cards[destination]
          if (!card) return
          card.focus()
          const id = card.closest<HTMLElement>('[data-library-item]')?.dataset.libraryItem
          if (id) onBrowse(id)
        }}
        onContextMenu={openMenu} onDragStart={startDrag} onDragEnd={endDrag}>
        <div className="library-grid">
          {folderId !== null && (
            <button type="button" className="library-card folder-card parent-folder-card" data-parent-tile
              aria-label={`Parent folder: ${parentName}`} title={`Go up to ${parentName}`}
              aria-describedby="library-parent-file-total"
              {...dropTarget(parentId)} onClick={() => navigate(parentId)}>
              <FolderArtwork parent />
              <span className="library-card-info">
                <span className="block truncate"><span className="parent-folder-dots" aria-hidden="true">..</span> {parentName}</span>
                <span id="library-parent-file-total" className="library-card-meta">{fileCountLabel(fileCounts.get(parentId) ?? 0)}</span>
              </span>
            </button>
          )}
          {subfolders.map(({ id, name }) => (
            <button key={id} type="button" className="library-card folder-card" data-folder-id={id} title={name}
              aria-label={name} aria-describedby={`library-folder-file-total-${id}`}
              {...dropTarget(id)} onClick={() => navigate(id)}>
              <FolderArtwork />
              <span className="library-card-info">
                <span className="block truncate">{name}</span>
                <span id={`library-folder-file-total-${id}`} className="library-card-meta">{fileCountLabel(fileCounts.get(id) ?? 0)}</span>
              </span>
            </button>
          ))}
          {children}
        </div>
      </div>
      {menu && createPortal(
        <div className="folder-menu" ref={menuElement} role="menu" aria-label={menuItemId ? 'File actions' : 'Folder actions'}
          onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setMenu(null) }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault()
              setMenu(null)
              restoreFocus()
            }
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault()
              const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
              const direction = event.key === 'ArrowDown' ? 1 : -1
              const current = buttons.findIndex((button) => button === document.activeElement)
              buttons[(current + direction + buttons.length) % buttons.length]?.focus()
            }
          }}>
          {menu.parentTile ? (
            <button type="button" role="menuitem" onClick={() => {
              setMenu(null)
              navigate(parentId)
            }}>
              <FolderUp size={16} aria-hidden="true" /> Open parent folder
            </button>
          ) : menuItemId ? (
            <>
              <button type="button" role="menuitem" onClick={() => {
                setMenu(null)
                onPreview(menuItemId)
              }}>
                <Eye size={16} aria-hidden="true" /> Preview
              </button>
              {folders.length > 0 && (
                <button type="button" role="menuitem" onClick={() => begin({ kind: 'move', itemId: menuItemId })}>
                  <FolderInput size={16} aria-hidden="true" /> Move to folder
                </button>
              )}
              {onAdd && <button type="button" role="menuitem" onClick={() => {
                setMenu(null)
                onAdd(menuItemId)
              }}>
                <CopyPlus size={16} aria-hidden="true" /> Add copy to project
              </button>}
            </>
          ) : (
            <button type="button" role="menuitem" onClick={() => begin({ kind: 'create', parentId: menu.folderId ?? folderId })}>
              <FolderPlus size={16} aria-hidden="true" /> New folder
            </button>
          )}
          {!menu.parentTile && deleteTarget && (
            <button className="menu-danger" type="button" role="menuitem" onClick={() => begin({ kind: 'delete', target: deleteTarget })}>
              <Trash size={16} aria-hidden="true" /> Delete
            </button>
          )}
        </div>, document.body,
      )}
      {action && (
        <FolderDialog action={action} folderId={folderId} byId={byId}
          onSubmit={async (value) => {
            if (action.kind === 'create') onCreated(await createFolder(action.parentId, value))
            else if (action.kind === 'move') await onMove(action.itemId, value || null)
            else await onDelete(action.target)
          }}
          onClose={() => {
            setAction(null)
            restoreFocus()
          }} />
      )}
    </>
  )
}
