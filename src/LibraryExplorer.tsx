import {
  LuChevronRight as ChevronRight, LuFolder as Folder, LuFolderInput as FolderInput,
  LuFolderPlus as FolderPlus,
} from 'react-icons/lu'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { createFolder, type LibraryFolder } from './libraryFolders'

type FolderAction =
  | { kind: 'create'; parentId: string | null }
  | { kind: 'move'; itemId: string }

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
  const dialog = useRef<HTMLDialogElement>(null)
  const [value, setValue] = useState(creating ? '' : folderId ?? '')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const destinations = creating ? [] : Array.from(byId.values(), ({ id }) => ({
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
    <dialog className="folder-dialog" ref={dialog} aria-labelledby="folder-dialog-title" onClose={onClose}
      onCancel={(event) => { if (saving) event.preventDefault() }}>
      <form onSubmit={submit}>
        <h3 id="folder-dialog-title">{creating ? 'New folder' : 'Move to folder'}</h3>
        {creating ? (
          <label>
            Folder name <span className="text-muted">in {parent?.name ?? 'Library'}</span>
            <input className="field" autoFocus required maxLength={80} value={value} disabled={saving}
              onChange={(event) => setValue(event.target.value)} />
          </label>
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
          <button className="button button-secondary" type="button" disabled={saving}
            onClick={() => dialog.current?.close()}>Cancel</button>
          <button className="button button-primary" type="submit"
            disabled={saving || (creating ? !value.trim() : value === (folderId ?? ''))}>
            {creating ? (saving ? 'Creating…' : 'Create') : (saving ? 'Moving…' : 'Move')}
          </button>
        </div>
      </form>
    </dialog>
  )
}

export default function LibraryExplorer({ folders, folderId, ready, children, onNavigate, onCreated, onMove }: {
  folders: LibraryFolder[]
  folderId: string | null
  ready: boolean
  children: ReactNode
  onNavigate: (id: string | null) => void
  onCreated: (folder: LibraryFolder) => void
  onMove: (itemId: string, folderId: string | null) => Promise<void>
}) {
  const list = useRef<HTMLDivElement>(null)
  const path = useRef<HTMLElement>(null)
  const menuElement = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; parentId: string | null; itemId?: string } | null>(null)
  const [action, setAction] = useState<FolderAction | null>(null)
  const byId = new Map(folders.map((folder) => [folder.id, folder]))
  const trail = folderTrail(folderId, byId)
  const subfolders = folders.filter((folder) => folder.parentId === folderId)
  const menuItemId = menu?.itemId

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
    const bounds = trigger.getBoundingClientRect()
    opener.current = trigger
    setMenu({
      x: event.clientX || bounds.left,
      y: event.clientY || bounds.top,
      parentId: trigger.dataset.folderId ?? folderId,
      itemId: event.target.closest<HTMLElement>('[data-library-item]')?.dataset.libraryItem,
    })
  }

  function begin(next: FolderAction) {
    setMenu(null)
    setAction(next)
  }

  function navigate(id: string | null) {
    if (id === folderId) return
    onNavigate(id)
    list.current?.focus({ preventScroll: true })
  }

  return (
    <>
      <div className="explorer-toolbar">
        <nav className="folder-path" ref={path} aria-label="Library path">
          <button type="button" title="Library" aria-current={folderId === null ? 'page' : undefined}
            onClick={() => navigate(null)}>Library</button>
          {trail.map(({ id, name }) => (
            <span key={id}>
              <ChevronRight size={12} aria-hidden="true" />
              <button type="button" title={name} aria-current={id === folderId ? 'page' : undefined}
                onClick={() => navigate(id)}>{name}</button>
            </span>
          ))}
        </nav>
        <button type="button" className="icon-button" aria-label="New folder" title="New folder" disabled={!ready}
          onClick={(event) => {
            opener.current = event.currentTarget
            begin({ kind: 'create', parentId: folderId })
          }}><FolderPlus size={17} aria-hidden="true" /></button>
      </div>
      <div className="library-list" ref={list} tabIndex={0} role="region" aria-label="Folder contents"
        onContextMenu={openMenu}>
        {subfolders.map(({ id, name }) => (
          <button key={id} type="button" className="library-entry folder-entry" data-folder-id={id} title={name}
            onClick={() => navigate(id)}>
            <Folder size={19} aria-hidden="true" />
            <span className="truncate">{name}</span>
            <ChevronRight size={14} className="ml-auto" aria-hidden="true" />
          </button>
        ))}
        {children}
      </div>
      {menu && createPortal(
        <div className="folder-menu" ref={menuElement} role="menu" aria-label="Folder actions"
          onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setMenu(null) }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault()
              setMenu(null)
              restoreFocus()
            }
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault()
              const buttons = Array.from(event.currentTarget.querySelectorAll('button'))
              const direction = event.key === 'ArrowDown' ? 1 : -1
              const current = buttons.findIndex((button) => button === document.activeElement)
              buttons[(current + direction + buttons.length) % buttons.length]?.focus()
            }
          }}>
          <button type="button" role="menuitem" onClick={() => begin({ kind: 'create', parentId: menu.parentId })}>
            <FolderPlus size={16} aria-hidden="true" /> New folder
          </button>
          {menuItemId && folders.length > 0 && (
            <button type="button" role="menuitem" onClick={() => begin({ kind: 'move', itemId: menuItemId })}>
              <FolderInput size={16} aria-hidden="true" /> Move to folder
            </button>
          )}
        </div>, document.body,
      )}
      {action && (
        <FolderDialog action={action} folderId={folderId} byId={byId}
          onSubmit={async (value) => {
            if (action.kind === 'create') onCreated(await createFolder(action.parentId, value))
            else await onMove(action.itemId, value || null)
          }}
          onClose={() => {
            setAction(null)
            restoreFocus()
          }} />
      )}
    </>
  )
}
