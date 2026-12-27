import PhotoLocation from './PhotoLocation'
import {
  LuArchive as Archive, LuArchiveRestore as Restore, LuAperture as Aperture, LuArrowDown as ArrowDown, LuArrowDownToLine as ArrowDownToLine,
  LuArrowUp as ArrowUp, LuChevronDown as ChevronDown,
  LuCircleAlert as CircleAlert, LuClapperboard as Clapperboard, LuCopyPlus as CopyPlus,
  LuFolderOpen as FolderOpen, LuMaximize2 as Expand, LuCheckCheck as InProject,
  LuImage as ImageIcon, LuImages as Images, LuListChecks as ListChecks, LuLoaderCircle as LoaderCircle,
  LuPanelsTopLeft as PanelsTopLeft, LuPencil as Pencil, LuPlus as Plus,
  LuMapPin as MapPin, LuTag as Tag, LuTrash2 as Trash, LuX as X,
} from 'react-icons/lu'
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react'
import { toast, type Id } from 'react-toastify'
import AlbumControls from './AlbumControls'
import AlbumUpdate from './AlbumUpdate'
import { ProjectItemEditor } from './ImageEditor'
import LibraryExplorer from './LibraryExplorer'
import {
  countFolderFiles, deleteLibraryEntries, listFolders, moveFiles, type LibraryDeleteTarget, type LibraryFolder,
} from './libraryFolders'
import ShootAlbum from './ShootAlbum'
import LibraryWorkspace from './LibraryWorkspace'
import LibraryViewer from './LibraryViewer'
import { libraryLabels, LibraryFilterControls, MediaOrganization } from './MediaOrganization'
import { checkRange, filterLibrary, initialFilters, isArchived, orderLibrary, type LibraryOrder } from './libraryView'
import { ProjectEditPicker, ProjectPicker } from './ProjectControls'
import SdCardSource from './SdCardSource'
import {
  acceptedFiles, changeMediaLabels, displayedVersion, formatSize, formatType, groupMedia,
  importMedia, isMediaFile, listMedia, mergeMedia, setArchived,
  type ImportResponse, type LabelChange, type LibraryItem, type MediaItem,
} from './media'
import { readActiveProject, saveActiveProject, type ImageEdit, type Project } from './projects'
import Navi from './Navi'
import NaviSelection from './NaviSelection'
import { ProjectFolders, folderTree, type FolderView } from './ProjectFolders'
import { createProjectFolder, deleteProjectFolder, listProjectFolders, updateProjectItem } from './projectMedia'
import { addProjectItems, getAlbumCover, listProjectItems, orderProjectItems, removeProjectItem, setAlbumCover, type ProjectItem } from './projectMedia'
import { importCardFile, listCardFiles, SdCardDisconnectedError, type SdCard } from './sdCards'
import { readRawPreferences, saveRawPreferences } from './settings'
import { AlbumPosition, ProjectRows } from './ProjectOrder'

type ImportProgress = { message: string } | {
  completed: number
  total: number
  filename: string
}

interface ImportSource {
  name: string
  size: number
  copy: (checkFirst: boolean) => Promise<ImportResponse>
}

interface ImportResult {
  added: number
  duplicates: number
  skipped: number
  failures: string[]
  note?: string
}

function LibraryEntry({ item, version, selected, inProject, onSelect, onExpand }: {
  item: LibraryItem
  version: MediaItem
  selected: boolean
  inProject: boolean
  onSelect: (range: boolean) => void
  onExpand: () => void
}) {
  const Icon = version.kind === 'video' ? Clapperboard : ImageIcon
  const thumbnail = version.thumbnailUrl ?? item.versions[0].thumbnailUrl
  return (
    <button
      className={`library-card ${selected ? 'is-selected' : ''}`}
      type="button"
      draggable
      onClick={(event) => onSelect(event.shiftKey)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          onExpand()
        }
      }}
      aria-current={selected || undefined}
      title={`${version.name} · Enter to expand`}
    >
      <span className="library-card-art">
        {thumbnail
          ? <img src={thumbnail} alt="" loading="lazy" decoding="async" draggable={false} />
          : <Icon size={32} aria-hidden="true" />}
      </span>
      <span className="library-card-info">
        <span className="block truncate">{version.name}</span>
        <span className="library-card-meta">
          <span>{formatType(version.extension)} · {formatSize(version.size)}</span>
          {inProject && <InProject size={15} className="ml-auto shrink-0 text-accent" aria-label="In this project" title="In this project" />}
          {item.versions.some(file => file.location) && <MapPin size={13} className="shrink-0 text-accent" aria-label="Geotagged" />}
          {item.tags.length > 0 && <Tag size={13} className="shrink-0 text-accent" aria-label="Tagged" />}
        </span>
      </span>
    </button>
  )
}

function MediaPreview({ item }: {
  item: Pick<MediaItem, 'kind' | 'name' | 'previewUrl' | 'fallbackUrl'> & Partial<Pick<MediaItem, 'thumbnailUrl'>>
}) {
  const [failed, setFailed] = useState(false)
  const [usingFallback, setUsingFallback] = useState(!item.previewUrl)
  const url = usingFallback ? item.fallbackUrl : item.previewUrl
  if (failed || !url) {
    return (
      <div className="empty-copy">
        <CircleAlert size={30} className="mb-4 text-muted" aria-hidden="true" />
        <h2>Preview unavailable</h2>
        <p>{item.kind === 'video' ? 'This video couldn’t be played.' : 'This image couldn’t be displayed.'}</p>
      </div>
    )
  }

  return item.kind === 'video' ? (
    <video
      className="preview-media"
      src={url}
      poster={item.thumbnailUrl ?? undefined}
      aria-label={item.name}
      controls
      playsInline
      preload={item.thumbnailUrl ? 'none' : 'metadata'}
      onError={() => {
        if (item.fallbackUrl && !usingFallback) setUsingFallback(true)
        else setFailed(true)
      }}
    />
  ) : (
    <img
      className="preview-media"
      src={url}
      alt={item.name}
      onError={() => setFailed(true)}
    />
  )
}

function StudioEmpty({ title, description, children, icon: Icon = Images }: {
  title: string
  description?: string
  children?: ReactNode
  icon?: typeof Images
}) {
  return (
    <div className="empty-copy">
      <div className="drop-mark" aria-hidden="true">
        <span className="drop-mark-back" />
        <span className="drop-mark-front"><Icon size={30} strokeWidth={1.45} /></span>
      </div>
      <h2>{title}</h2>
      {description && <p>{description}</p>}
      {children}
    </div>
  )
}

function ImportNotice({ progress, result, onDismiss }: {
  progress: ImportProgress | null
  result: ImportResult | null
  onDismiss: () => void
}) {
  return (
    <div aria-live="polite">
      {progress && (
        <div className="notice">
          <LoaderCircle size={17} className="shrink-0 animate-spin text-accent" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            {'message' in progress ? (
              <p className="font-semibold">{progress.message}</p>
            ) : (
              <>
                <p className="font-semibold">Importing {progress.completed + 1} of {progress.total}</p>
                <p className="truncate text-muted">{progress.filename}</p>
              </>
            )}
          </div>
        </div>
      )}
      {!progress && result && (
        <div className="notice items-start">
          <div className="min-w-0 flex-1">
            <p className="font-semibold">
              {result.note ?? (result.added === 1 ? '1 file imported' : `${result.added} files imported`)}
            </p>
            {(result.duplicates > 0 || result.skipped > 0 || result.failures.length > 0) && (
              <p className="text-muted">
                {[
                  result.duplicates > 0 ? `${result.duplicates} already imported` : '',
                  result.skipped > 0 ? `${result.skipped} unsupported` : '',
                  result.failures.length > 0 ? `${result.failures.length} failed` : '',
                ].filter(Boolean).join(' · ')}
              </p>
            )}
            {result.failures.length > 0 && (
              <ul className="mt-2 max-h-24 space-y-1 overflow-y-auto text-muted">
                {result.failures.map((failure, index) => <li key={index}>{failure}</li>)}
              </ul>
            )}
          </div>
          <button className="icon-button -mr-1 -mt-1" type="button" onClick={onDismiss} aria-label="Dismiss import result">
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      )}
    </div>
  )
}

export default function App() {
  const [files, setFiles] = useState<MediaItem[]>([])
  const [folders, setFolders] = useState<LibraryFolder[]>([])
  const [folderId, setFolderId] = useState<string | null>(null)
  const [rawPreferences, setRawPreferences] = useState(readRawPreferences)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [view, setView] = useState<'library' | 'project'>(() => readActiveProject() ? 'project' : 'library')
  const [project, setProject] = useState<Project | null>(null)
  const [projectFolders, setProjectFolders] = useState<LibraryFolder[]>([])
  const [folderView, setFolderView] = useState<FolderView>('all')
  const tree = useMemo(() => folderTree(projectFolders), [projectFolders])
  const destination = folderView === 'all' ? null : folderView
  const [projectItems, setProjectItems] = useState<ProjectItem[] | null>(null)
  const [coverItemId, setCoverItemId] = useState<string | null>(null)
  const [projectError, setProjectError] = useState('')
  const [projectAttempt, setProjectAttempt] = useState(0)
  const [projectRevision, setProjectRevision] = useState(0)
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null)
  const [working, setWorking] = useState(false)
  const [creatingProject, setCreatingProject] = useState(false)
  const [editorItem, setEditorItem] = useState<ProjectItem | null>(null)
  const [selectedEdit, setSelectedEdit] = useState<ImageEdit | null>(null)
  const [showArchive, setShowArchive] = useState(false)
  const [archiving, setArchiving] = useState(false)
  const [filters, setFilters] = useState(initialFilters)
  const [order, setOrder] = useState<LibraryOrder>('newest')
  const [compact, setCompact] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const anchor = useRef<string | null>(null)
  const [bulkMode, setBulkMode] = useState(false)
  const [checkedIds, setCheckedIds] = useState<Set<string>>(() => new Set())
  const [savingLabels, setSavingLabels] = useState(false)
  const [loading, setLoading] = useState(true)
  const [failedToLoad, setFailedToLoad] = useState(false)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState<ImportProgress | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const editButton = useRef<HTMLButtonElement>(null)
  const restoreEditFocus = useRef(false)
  const folderInput = useRef<HTMLInputElement>(null)
  const libraryPreviewTitle = useRef<HTMLHeadingElement>(null)
  const activeLibraryFolder = useRef<string | null>(null)
  const importMenu = useRef<HTMLDetailsElement>(null)
  const dragDepth = useRef(0)
  const importing = useRef(false)
  const movingLibraryFiles = useRef(false)
  const updatingLabels = useRef(false)
  const mutatingProject = useRef(false)
  const projectNotices = useRef(new Set<Id>())
  const activeProjectId = useRef<string | null>(null)
  const allItems = useMemo(() => groupMedia(files), [files])
  const activeItems = useMemo(() => allItems.filter(item => !isArchived(item)), [allItems])
  const archivedItems = useMemo(() => allItems.filter(isArchived), [allItems])
  const items = showArchive ? archivedItems : activeItems
  const folderFileCounts = useMemo(() => countFolderFiles(folders, items.flatMap(item => item.versions)), [folders, items])
  const labels = useMemo(() => libraryLabels(items), [items])
  const folderItems = useMemo(() => items.filter((item) => item.versions[0].folderId === folderId), [items, folderId])
  const projectSources = useMemo(() => projectItems && new Set(projectItems.map(({ sourceId }) => sourceId)), [projectItems])
  const visibleItems = useMemo(() => orderLibrary(filterLibrary(folderItems, filters, projectSources), order),
    [folderItems, filters, projectSources, order])
  const hasSubfolders = folders.some((folder) => folder.parentId === folderId)
  const selected = visibleItems.find((item) => item.versions.some((version) => version.id === selectedId))
    ?? visibleItems[0]
  const preview = selected && displayedVersion(selected, rawPreferences)
  const pairedRaw = selected?.versions[1]
  const checkedItems = useMemo(() => orderLibrary(items.filter((item) => checkedIds.has(item.id)), order), [items, checkedIds, order])
  const editItems = bulkMode ? checkedItems : selected ? [selected] : []
  const visibleChecked = visibleItems.filter((item) => checkedIds.has(item.id))
  const hiddenCount = checkedItems.length - visibleChecked.length
  const allVisibleChecked = visibleItems.length > 0 && visibleChecked.length === visibleItems.length
  const previewIndex = visibleItems.indexOf(selected)
  const visibleCopies = useMemo(() => folderView === 'all' ? projectItems
    : projectItems?.filter(item => item.folderId === folderView), [projectItems, folderView])
  const currentItem = visibleCopies?.find((item) => item.id === selectedProjectId) ?? visibleCopies?.[0]
  const currentIndex = currentItem && visibleCopies ? visibleCopies.indexOf(currentItem) : -1
  const photoEditorOpen = editorItem?.kind === 'image'
  const projectPreviewName = selectedEdit?.name ?? (currentItem?.title || currentItem?.name)
  const projectId = project?.id

  useEffect(() => {
    if (!editorItem && restoreEditFocus.current) {
      restoreEditFocus.current = false
      editButton.current?.focus()
    }
  }, [editorItem])

  useEffect(() => {
    let active = true
    Promise.all([listMedia(), listFolders()])
      .then(([media, loadedFolders]) => {
        if (active) {
          setFiles((current) => mergeMedia(media, current))
          setFolders(loadedFolders)
        }
      })
      .catch(() => {
        if (active) setFailedToLoad(true)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [loadAttempt])

  useEffect(() => {
    if (!projectId) return
    const controller = new AbortController()
    Promise.all([listProjectItems(projectId, controller.signal), getAlbumCover(projectId, controller.signal),
      listProjectFolders(projectId, controller.signal)]).then(([loaded, cover, directories]) => {
      if (!controller.signal.aborted) {
        setProjectFolders(directories)
        setProjectItems(loaded)
        setCoverItemId(cover)
      }
    }).catch((error) => {
      if (!controller.signal.aborted) setProjectError(error instanceof Error ? error.message : 'Could not load project media.')
    })
    return () => controller.abort()
  }, [projectAttempt, projectId])

  const chooseProject = useCallback((next: Project | null) => {
    const nextId = next?.id ?? null
    if (activeProjectId.current !== nextId) {
      activeProjectId.current = nextId
      setProjectFolders([])
      setFolderView('all')
      setProjectItems(null)
      setFilters((current) => ({ ...current, membership: '' }))
      setCoverItemId(null)
      setProjectError('')
      setSelectedProjectId(null)
      setSelectedEdit(null)
      setEditorItem(null)
    }
    setProject(next)
    saveActiveProject(next)
  }, [])

  function openReviewedAlbum(album: Project) {
    chooseProject(album)
    setView('project')
    setBulkMode(false)
    clearSelection()
  }

  function handleProjectCreated(next: Project) {
    chooseProject(next)
    if (view !== 'library' || !checkedItems.length) {
      setExpanded(false)
      setView('project')
    }
  }

  function clearSelection() {
    anchor.current = null
    setCheckedIds(new Set())
  }

  function viewOriginal(sourceId: string) {
    const item = allItems.find(({ versions }) => versions.some(({ id }) => id === sourceId))
    if (item) {
      setShowArchive(isArchived(item))
      navigateFolder(item.versions[0].folderId)
      if (!filterLibrary([item], filters, projectSources).length) setFilters(initialFilters)
      setSelectedId(sourceId)
      const raw = item.versions[1]
      if (raw) chooseVersion(raw.id, raw.id === sourceId)
    }
    setBulkMode(false)
    clearSelection()
    openLibrary()
  }

  function closeEditor() {
    restoreEditFocus.current = true
    setEditorItem(null)
  }

  function navigateFolder(id: string | null) {
    if (id === folderId) return
    anchor.current = null
    activeLibraryFolder.current = id
    setFolderId(id)
    setSelectedId(null)
  }

  function switchArchive(open: boolean) {
    clearSelection()
    setSelectedId(null)
    setFilters(initialFilters)
    setShowArchive(open)
  }

  // A checked photo can become a project member while Hide already added is on.
  useEffect(() => {
    if (filters.membership !== 'out' || !projectSources || !checkedItems.length) return
    const remaining = checkedItems.filter(item => !item.versions.some(file => projectSources.has(file.id)))
    if (remaining.length !== checkedItems.length) {
      setCheckedIds(new Set(remaining.map(item => item.id)))
      anchor.current = null
    }
  }, [filters.membership, projectSources, checkedItems])

  async function archiveSelection() {
    if (archiving || !editItems.length) return
    const ids = new Set(editItems.flatMap(item => item.versions.map(file => file.id)))
    const archived = !showArchive
    setArchiving(true)
    try {
      await setArchived([...ids], archived)
      setFiles(current => current.map(file => ids.has(file.id) ? { ...file, archived } : file))
      setCheckedIds(current => new Set([...current].filter(id => !ids.has(id))))
      anchor.current = null
      toast.success(`${editItems.length} ${editItems.length === 1 ? 'item' : 'items'} ${archived ? 'archived' : 'restored'}.`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update the archive.')
    } finally {
      setArchiving(false)
    }
  }

  async function moveLibraryItem(itemId: string, destination: string | null, useChecked = false) {
    const item = folderItems.find(({ id }) => id === itemId)
    if (!item) throw new Error('This file is no longer available.')
    if (movingLibraryFiles.current) throw new Error('A file move is already in progress.')
    const moving = useChecked && bulkMode && checkedIds.has(itemId)
      ? visibleChecked : [item]
    const ids = new Set(moving.flatMap(({ versions }) => versions.map(({ id }) => id)))
    movingLibraryFiles.current = true
    try {
      await moveFiles([...ids], destination)
      setFiles((current) => current.map((file) => ids.has(file.id) ? { ...file, folderId: destination } : file))
      setCheckedIds((current) => {
        const next = new Set(current)
        for (const { id } of moving) next.delete(id)
        return next
      })
      toast.success(moving.length > 1 ? `${moving.length} files moved.`
        : item.versions.length > 1 ? 'JPEG and RAW moved.' : 'File moved.')
    } finally {
      movingLibraryFiles.current = false
    }
  }

  async function deleteFromLibrary(target: LibraryDeleteTarget) {
    const item = target.kind === 'file' ? folderItems.find(({ id }) => id === target.id) : undefined
    if (target.kind === 'file' && !item) throw new Error('This file is no longer available.')
    const request = target.kind === 'folder' ? { folderId: target.id } : { itemIds: item?.versions.map(({ id }) => id) ?? [] }
    const deleted = await deleteLibraryEntries(request, folderId)
    const fileIds = new Set(deleted.itemIds)
    const folderIds = new Set(deleted.folderIds)
    setFiles((current) => current.filter(({ id }) => !fileIds.has(id)))
    setFolders((current) => current.filter(({ id }) => !folderIds.has(id)))
    setCheckedIds((current) => new Set([...current].filter((id) => !fileIds.has(id))))
    setSelectedId((current) => current && fileIds.has(current) ? null : current)
    toast.success(target.kind === 'folder' ? 'Folder moved to trash.' : 'File moved to trash.')
  }

  function projectNotice(message: string, type: 'success' | 'info' = 'success') {
    const id: Id = toast[type](message, { onClose: () => { projectNotices.current.delete(id) } })
    projectNotices.current.add(id)
  }

  function showSavedItem(item: ProjectItem) {
    closeEditor()
    setProjectItems((current) => current?.map((entry) => entry.id === item.id ? item : entry) ?? null)
    setProjectRevision((current) => current + 1)
    projectNotice('Changes saved.')
  }

  async function mutateProject(action: () => Promise<void>) {
    if (mutatingProject.current || creatingProject) return
    mutatingProject.current = true
    setWorking(true)
    try {
      await action()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update the project.')
    } finally {
      mutatingProject.current = false
      setWorking(false)
    }
  }

  function chooseProjectMedia() {
    if (photoEditorOpen && working) return
    if (showArchive) switchArchive(false)
    setBulkMode(true)
    openLibrary()
  }

  function openLibrary() {
    if (photoEditorOpen && working) return
    // Remember the highlighted row, including the default first row. Choosing
    // another project in the Library clears this selection and appends instead.
    if (view === 'project') setSelectedProjectId(selectedEdit ? null : currentItem?.id ?? null)
    for (const id of projectNotices.current) toast.dismiss(id)
    setEditorItem(null)
    setView('library')
  }

  function addSelection(selection: LibraryItem[]) {
    if (!project || !projectItems || !selection.length) return
    const ids = selection.map((item) => displayedVersion(item, rawPreferences).id)
    void mutateProject(async () => {
      const result = await addProjectItems(project.id, ids, destination, selectedProjectId)
      const firstNewItem = result.items.find((item) => !projectItems.some(({ id }) => item.id === id))
      if (result.added) setProjectRevision((current) => current + 1)
      setProjectItems(result.items)
      const selected = firstNewItem ?? result.items.find(({ sourceId }) => ids.includes(sourceId))
      if (selected && folderView !== 'all') setFolderView(selected.folderId)
      setSelectedProjectId(selected?.id ?? null)
      setSelectedEdit(null)
      setBulkMode(false)
      clearSelection()
      setExpanded(false)
      setView('project')
      if (result.added) projectNotice(result.added === 1 ? 'Copy added to the project.' : `${result.added} copies added to the project.`)
      else projectNotice('The selection is already in this project.', 'info')
    })
  }

  function openProjectFolder(id: FolderView) {
    setFolderView(id)
    setSelectedProjectId(null)
    setSelectedEdit(null)
  }

  function createDirectory(name: string) {
    if (!project) return
    void mutateProject(async () => {
      const folder = await createProjectFolder(project.id, name, destination)
      setProjectFolders(current => [...current, folder])
      openProjectFolder(folder.id)
    })
  }

  function deleteDirectory(folder: LibraryFolder) {
    if (!project || !window.confirm(`Delete empty folder “${folder.name}”?`)) return
    void mutateProject(async () => {
      await deleteProjectFolder(project.id, folder.id)
      setProjectFolders(current => current.filter(entry => entry.id !== folder.id))
      openProjectFolder(folder.parentId ?? 'all')
    })
  }

  function fileItem(id: string, folderId: string | null) {
    const item = visibleCopies?.find(entry => entry.id === id)
    if (!project || !item || item.folderId === folderId || editorItem) return
    void mutateProject(async () => {
      const updated = await updateProjectItem(project.id, id, { folderId })
      setProjectItems(current => current?.map(entry => entry.id === id ? updated : entry) ?? null)
      projectNotice(`Moved to ${tree.find(folder => folder.id === folderId)?.path ?? 'Unfiled'}.`)
    })
  }

  function moveItem(from: number, to: number) {
    if (!project || !projectItems || editorItem || !visibleCopies?.[from]) return
    if (from === to || !visibleCopies[to]) return
    const ordered = visibleCopies.map(({ id }) => id)
    const [moving] = ordered.splice(from, 1)
    ordered.splice(to, 0, moving)
    // Keep every other folder's slots in the exported album unchanged.
    let index = 0
    const ids = projectItems.map(item => folderView === 'all' || item.folderId === folderView ? ordered[index++] : item.id)
    void mutateProject(async () => {
      setSelectedProjectId(moving)
      setSelectedEdit(null)
      setProjectItems(await orderProjectItems(project.id, ids))
      setProjectRevision((current) => current + 1)
    })
  }

  function removeItem() {
    if (!project || !currentItem || working) return
    if (!window.confirm(`Remove “${currentItem.title || currentItem.name}” from this project?`)) return
    void mutateProject(async () => {
      const remaining = await removeProjectItem(project.id, currentItem.id)
      setProjectItems(remaining)
      setCoverItemId((current) => current && remaining.some(({ id }) => id === current) ? current : null)
      const visible = remaining.filter(item => folderView === 'all' || item.folderId === folderView)
      setSelectedProjectId((visible[currentIndex] ?? visible.at(-1))?.id ?? null)
      setProjectRevision((current) => current + 1)
      projectNotice('Copy removed from the project.')
    })
  }

  function toggleCover() {
    if (!project || currentItem?.kind !== 'image') return
    const nextCover = coverItemId === currentItem.id ? null : currentItem.id
    void mutateProject(async () => {
      setCoverItemId(await setAlbumCover(project.id, nextCover))
      setProjectRevision((current) => current + 1)
      projectNotice(nextCover ? 'Album cover updated.' : 'Album cover cleared.')
    })
  }

  function chooseVersion(rawId: string, showRaw: boolean) {
    const preferences = new Set(rawPreferences)
    if (showRaw) preferences.add(rawId)
    else preferences.delete(rawId)
    setRawPreferences(preferences)
    saveRawPreferences(preferences)
  }

  function toggleChecked(id: string, checked: boolean, range = false) {
    const from = range ? anchor.current : null
    if (!from) anchor.current = id
    setCheckedIds((current) => checkRange(current, visibleItems, from, id, checked))
  }

  function expandPreview(id: string) {
    setSelectedId(id)
    setExpanded(true)
  }

  function dismissPreview() {
    setExpanded(false)
    requestAnimationFrame(() => {
      const card = document.querySelector<HTMLButtonElement>('.library-card.is-selected')
      card?.focus({ preventScroll: true })
      card?.scrollIntoView({ block: 'nearest' })
    })
  }

  async function editLabels(change: LabelChange) {
    if (!editItems.length || updatingLabels.current) return false
    updatingLabels.current = true
    setSavingLabels(true)
    try {
      const updated = await changeMediaLabels(editItems.flatMap((item) => item.versions.map(({ id }) => id)), change)
      setFiles((current) => current.map((item) => updated[item.id] ? { ...item, ...updated[item.id] } : item))
      return true
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not save the organization change.')
      return false
    } finally {
      updatingLabels.current = false
      setSavingLabels(false)
    }
  }

  async function importSources(load: () => Promise<ImportSource[]>, skipped: number, message?: string) {
    if (importing.current) return
    if (showArchive) switchArchive(false)
    importing.current = true
    setResult(null)
    if (message) setProgress({ message })
    const summary: ImportResult = { added: 0, duplicates: 0, skipped, failures: [] }
    const sizes = new Set(files.map((file) => file.size))
    const known = new Set(files.map((file) => file.id))
    let previewedNewItem = false
    const pending: MediaItem[] = []
    function flush() {
      if (!pending.length) return
      const batch = pending.splice(0)
      setFiles((current) => mergeMedia(current, batch))
    }
    let timer: ReturnType<typeof setTimeout> | undefined
    try {
      const sources = await load()
      if (!sources.length && message) summary.note = 'No supported photos or videos found on this card.'
      // Show the first file immediately, then coalesce fast results. A timer
      // keeps the filename accurate even when the next file takes a long time.
      let index = 0
      function update() {
        timer = undefined
        flush()
        setProgress({ completed: index, total: sources.length, filename: sources[index].name })
      }
      for (; index < sources.length; index++) {
        const source = sources[index]
        if (index === 0) update()
        else if (timer === undefined) timer = setTimeout(update, 200)
        try {
          const { item, duplicate } = await source.copy(sizes.has(source.size))
          if (!duplicate || !known.has(item.id)) pending.push(item)
          known.add(item.id)
          sizes.add(item.size)
          if (duplicate) {
            summary.duplicates += 1
          } else {
            summary.added += 1
            if (!previewedNewItem && item.folderId === activeLibraryFolder.current) {
              flush()
              setSelectedId(item.id)
              previewedNewItem = true
            }
          }
        } catch (error) {
          const reason = error instanceof Error ? error.message : 'Could not import the file.'
          summary.failures.push(`${source.name}: ${reason}`)
          if (error instanceof SdCardDisconnectedError) break
        }
      }
    } catch (error) {
      summary.failures.push(error instanceof Error ? error.message : 'Could not read the import source.')
    } finally {
      clearTimeout(timer)
      flush()
      importing.current = false
      setProgress(null)
      setResult(summary)
    }
  }

  function importFiles(files: File[], destination = folderId) {
    if (!files.length) return
    if (!importing.current) openLibrary()
    const supported = files.filter(isMediaFile)
    void importSources(async () => supported.map((file) => ({
      name: file.name,
      size: file.size,
      copy: (checkFirst) => importMedia(file, destination, checkFirst),
    })), files.length - supported.length)
  }

  function importSdCard(card: SdCard) {
    void importSources(async () => (await listCardFiles(card.id)).map((file) => ({
      name: file.name,
      size: file.size,
      copy: (checkFirst) => importCardFile(card.id, file, folderId, checkFirst),
    })), 0, 'Reading SD card…')
  }

  function pickFiles(input: HTMLInputElement) {
    const files = Array.from(input.files ?? [])
    input.value = ''
    importFiles(files)
  }

  function dragEnter(event: DragEvent) {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current += 1
    setDragging(true)
  }

  function dragLeave() {
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setDragging(false)
  }

  function importDroppedFiles(files: File[], destination = folderId) {
    dragDepth.current = 0
    setDragging(false)
    importFiles(files, destination)
  }

  function dropFiles(event: DragEvent) {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    importDroppedFiles(Array.from(event.dataTransfer.files))
  }

  const selectWithNavi = view === 'project' && project && projectItems && (
    <NaviSelection key={project.id} project={project} items={projectItems} coverItemId={coverItemId}
      afterItemId={selectedEdit ? null : currentItem?.id ?? null}
      all={activeItems} visible={showArchive ? [] : visibleItems} checked={showArchive ? [] : checkedItems} folder={tree.find(entry => entry.id === destination)}
      disabled={working || creatingProject || !!editorItem || !!progress} loading={loading} failed={failedToLoad}
      onApplied={(result, message) => {
        const previous = new Set(projectItems.map(item => item.id))
        const added = result.items.find(item => !previous.has(item.id))
        setProjectItems(result.items)
        setCoverItemId(result.coverItemId)
        setSelectedEdit(null)
        if (added) {
          setSelectedProjectId(added.id)
          if (folderView !== 'all' && folderView !== added.folderId) setFolderView('all')
        }
        setProjectRevision(current => current + 1)
        projectNotice(message)
      }} />
  )
  const addToProjectButton = (
    <button className="button button-primary" type="button"
      disabled={working || creatingProject || !project || !projectItems || !editItems.length} onClick={() => addSelection(editItems)}>
      {working ? <LoaderCircle size={17} className="animate-spin" aria-hidden="true" />
        : <CopyPlus size={17} aria-hidden="true" />}
      {working ? 'Adding copies…' : editItems.length === 0 ? 'Add to project'
        : editItems.length === 1 ? 'Add copy to project' : `Add ${editItems.length} copies to project`}
    </button>
  )
  const archiveButton = editItems.length > 0 && (
    <button className="button button-secondary" type="button" disabled={archiving || loading || working || !!progress}
      title={showArchive ? 'Return to the active Library' : 'Hide from the Library and keep originals and project copies'}
      onClick={() => void archiveSelection()}>
      {showArchive ? <Restore size={16} aria-hidden="true" /> : <Archive size={16} aria-hidden="true" />}
      {showArchive ? 'Restore' : 'Archive'}{bulkMode ? ' ' + editItems.length : ''}
    </button>
  )
  const dropOverlay = dragging && !progress && (
    <div className="drop-overlay">
      <ArrowDownToLine size={29} aria-hidden="true" />
      <span>Release to import</span>
    </div>
  )
  const libraryPreview = (
    <>
      <div className="preview-head">
        <div className="preview-name">
          {preview?.kind === 'video' ? <Clapperboard size={17} aria-hidden="true" /> : <ImageIcon size={17} aria-hidden="true" />}
          <h2 id="library-preview-title" ref={libraryPreviewTitle} className="truncate" tabIndex={-1}
            title={preview?.name}>{preview?.name ?? 'Preview'}</h2>
        </div>
        {preview && pairedRaw && (
          <div className="version-switch" role="group" aria-label="Preview version">
            <button type="button" aria-pressed={preview.id !== pairedRaw.id}
              onClick={() => chooseVersion(pairedRaw.id, false)}>JPEG</button>
            <button type="button" aria-pressed={preview.id === pairedRaw.id}
              onClick={() => chooseVersion(pairedRaw.id, true)}>RAW</button>
          </div>
        )}
      </div>
      <div className="preview-stage">
        {preview ? !expanded && <MediaPreview key={preview.id} item={preview} /> : <p className="text-sm text-muted">Select a file to preview.</p>}
        {preview && <button className="icon-button preview-expand" aria-label="Expand preview" title="Expand preview"
          type="button" onClick={() => expandPreview(selected.id)}><Expand size={17} /></button>}
        {dropOverlay}
      </div>
      {expanded && preview && (
        <LibraryViewer file={preview} index={previewIndex} total={visibleItems.length}
          checked={checkedIds.has(selected.id)} onDismiss={dismissPreview}
          onStep={(step) => {
            const next = visibleItems[previewIndex + step]
            if (next) setSelectedId(next.id)
          }}
          onCheck={() => {
            setBulkMode(true)
            toggleChecked(selected.id, !checkedIds.has(selected.id))
          }}>
          <MediaPreview key={preview.id} item={preview} />
        </LibraryViewer>
      )}
      {(preview || bulkMode) && (
        <section className="inspector-section" aria-label="Library selection">
          <h2>{bulkMode ? 'Selection' : 'File details'}</h2>
          {bulkMode ? <p className="text-sm text-muted">{editItems.length} selected{hiddenCount > 0 && ` · ${hiddenCount} hidden`}</p> : preview && (
            <dl className="file-details">
              <div><dt>Format</dt><dd>{formatType(preview.extension)}</dd></div>
              <div><dt>Size</dt><dd>{formatSize(preview.size)}</dd></div>
            </dl>
          )}
          <PhotoLocation items={editItems} onSaved={(ids, location) => {
            setFiles(current => current.map(file => ids.has(file.id) ? { ...file, location } : file))
            toast.success(location ? 'Location saved.' : 'Location removed.')
          }} />
          {!bulkMode && preview && addToProjectButton}
          {!bulkMode && archiveButton}
          {!project && <p className="text-xs text-muted">Select or create a project first.</p>}
          {projectError && <p className="text-xs text-muted">Open Project to retry loading project media.</p>}
        </section>
      )}
      {(selected || bulkMode) && (
        <MediaOrganization key={bulkMode ? 'bulk' : selected?.id} items={editItems} labels={labels} bulk={bulkMode}
          disabled={loading || savingLabels} onChange={editLabels} />
      )}
    </>
  )

  return (
    <div
      className={view === 'library' ? 'workspace workspace--library'
        : photoEditorOpen ? 'workspace workspace--editing-photo' : 'workspace'}
      onDragEnter={dragEnter}
      onDragLeave={dragLeave}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes('Files')) return
        event.preventDefault()
        event.dataTransfer.dropEffect = importing.current ? 'none' : 'copy'
      }}
      onDrop={dropFiles}
    >
      <input hidden ref={fileInput} type="file" multiple accept={acceptedFiles}
        onChange={(event) => pickFiles(event.currentTarget)} />
      <input hidden ref={(element) => {
        folderInput.current = element
        element?.setAttribute('webkitdirectory', '')
      }} type="file" multiple onChange={(event) => pickFiles(event.currentTarget)} />

      <header className="topbar">
        <h1 className="brand">
          <span className="brand-mark"><Aperture size={19} strokeWidth={2.3} aria-hidden="true" /></span>
          Fotofix
        </h1>
        <div className="workspace-switcher">
          <nav className="workspace-nav" aria-label="Workspace">
            <button type="button" aria-current={view === 'library' ? 'page' : undefined}
              disabled={photoEditorOpen && working} onClick={openLibrary}>
              <Images size={16} aria-hidden="true" /> Library
            </button>
            <button type="button" aria-current={view === 'project' ? 'page' : undefined} onClick={() => setView('project')}>
              <PanelsTopLeft size={16} aria-hidden="true" /> Project
            </button>
          </nav>
          <ProjectPicker selected={project} disabled={working} saving={creatingProject} onSavingChange={setCreatingProject}
            onSelect={chooseProject} onCreated={handleProjectCreated} />
        </div>
        <div className="import-controls">
          <button type="button" className="button button-primary" disabled={Boolean(progress)}
            onClick={() => fileInput.current?.click()}>
            <Plus size={17} aria-hidden="true" />
            Import files
          </button>
          <details className="import-menu" ref={importMenu} onBlur={(event) => {
            if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
          }} onKeyDown={(event) => {
            if (event.key !== 'Escape') return
            event.currentTarget.open = false
            event.currentTarget.querySelector('summary')?.focus()
          }}>
            <summary className="button button-primary" aria-label="More import options">
              <ChevronDown size={16} aria-hidden="true" />
            </summary>
            <div className="import-menu-content">
              <button type="button" className="button button-secondary" disabled={Boolean(progress)} onClick={() => {
                if (importMenu.current) importMenu.current.open = false
                folderInput.current?.click()
              }}>
                <FolderOpen size={17} aria-hidden="true" /> Import folder
              </button>
              <SdCardSource busy={Boolean(progress)} onImport={(card) => {
                if (importMenu.current) importMenu.current.open = false
                openLibrary()
                importSdCard(card)
              }} />
            </div>
          </details>
        </div>
      </header>

      {view === 'library' && (
        <LibraryWorkspace preview={libraryPreview}>
          <main className="library-browser" aria-label="Media library" data-import-drag={dragging || undefined}
            data-compact={compact || undefined}>
            <LibraryExplorer folders={folders} folderId={folderId} fileCounts={folderFileCounts}
              onBrowse={setSelectedId}
              count={<span className="item-count" aria-label={`${visibleItems.length} of ${folderItems.length} files`}>
                {visibleItems.length === folderItems.length ? folderItems.length : `${visibleItems.length} / ${folderItems.length}`}
              </span>}
              actions={<>
                <ShootAlbum items={bulkMode ? checkedItems : visibleItems} selected={bulkMode} hidden={hiddenCount}
                  disabled={working || loading || !!progress || creatingProject} onOpen={openReviewedAlbum} />
                {(folderItems.length > 0 || bulkMode) && (
                  <button type="button" className="library-action select-mode" aria-pressed={bulkMode} onClick={() => {
                    setBulkMode(!bulkMode)
                    clearSelection()
                  }}>
                    <ListChecks size={16} aria-hidden="true" />{bulkMode ? 'Done' : 'Select'}
                  </button>
                )}
              </>}
              controls={<>
                {allItems.length > 0 && <LibraryFilterControls filters={filters} labels={labels} onChange={setFilters}
                  order={order} onOrder={setOrder} compact={compact} onCompact={setCompact} hasProject={Boolean(projectItems)} />}
                {(allItems.length > 0 || showArchive) && (
                  <div className="library-visibility">
                    <div role="group" aria-label="Library view">
                      <button type="button" className="library-action" aria-pressed={!showArchive}
                        onClick={() => { if (showArchive) switchArchive(false) }}>Active</button>
                      <button type="button" className="library-action" aria-pressed={showArchive}
                        onClick={() => { if (!showArchive) switchArchive(true) }}>
                        <Archive size={14} aria-hidden="true" /> Archived
                        <span title="Across all folders">{archivedItems.length}</span>
                      </button>
                    </div>
                    {projectItems && <label title={project?.name}>
                      <input type="checkbox" checked={filters.membership === 'out'}
                        onChange={event => setFilters({ ...filters, membership: event.target.checked ? 'out' : '' })} />
                      Hide already added
                    </label>}
                  </div>
                )}
                {bulkMode && (
                  <div className="library-bulk">
                    <span role="status">{checkedItems.length} selected{hiddenCount > 0 && ` · ${hiddenCount} hidden`}</span>
                    {visibleItems.length > 0 && (
                      <button type="button" className="library-action select-visible" onClick={() => {
                        anchor.current = null
                        setCheckedIds((current) => {
                          const next = new Set(current)
                          for (const { id } of visibleItems) {
                            if (allVisibleChecked) next.delete(id)
                            else next.add(id)
                          }
                          return next
                        })
                      }}>
                        {allVisibleChecked ? 'Clear visible selection' : 'Select all visible'}
                      </button>
                    )}
                    {checkedItems.length > 0 && <button type="button" className="library-action"
                      onClick={clearSelection}>Clear all</button>}
                  </div>
                )}
              </>}
              ready={!loading && !failedToLoad} importing={Boolean(progress)}
              onNavigate={navigateFolder} onMove={moveLibraryItem} onDropImport={importDroppedFiles}
              allowFolderDeletion={!showArchive} onDelete={deleteFromLibrary}
              onPreview={(id) => {
                setSelectedId(id)
                libraryPreviewTitle.current?.focus()
              }}
              onAdd={project && projectItems && !working && !creatingProject ? (id) => {
                const item = folderItems.find((item) => item.id === id)
                if (item) addSelection([item])
              } : undefined}
              onCreated={(folder) => {
                setFolders((current) => [...current, folder].sort((a, b) => a.name.localeCompare(b.name)))
              }}>
              {loading && folderItems.length === 0 && <p className="sidebar-message" role="status">Loading…</p>}
              {failedToLoad && (
                <div className="sidebar-message" role="alert">
                  <p>Couldn’t load the library.</p>
                  <button className="mt-2 text-accent hover:underline" type="button" disabled={savingLabels} onClick={() => {
                    setFailedToLoad(false)
                    setLoading(true)
                    setLoadAttempt((attempt) => attempt + 1)
                  }}>Try again</button>
                </div>
              )}
              {!loading && !failedToLoad && folderItems.length === 0 && !hasSubfolders && (showArchive || allItems.length > 0) && (
                <p className="sidebar-message">{showArchive ? 'No archived files in this folder.' : 'No active files in this folder.'}</p>
              )}
              {!loading && !failedToLoad && !showArchive && !allItems.length && !hasSubfolders && (
                <div className="library-empty">
                  <Images size={32} aria-hidden="true" />
                  <h2>{folderId ? 'This folder is empty' : 'Start your library'}</h2>
                  <p>Drop photos and videos here or choose files from your device.</p>
                  <button className="button button-secondary" type="button" disabled={Boolean(progress)}
                    onClick={() => fileInput.current?.click()}><Plus size={16} aria-hidden="true" /> Choose files</button>
                </div>
              )}
              {folderItems.length > 0 && visibleItems.length === 0 && (
                <div className="sidebar-message">
                  <p>No files match these filters.</p>
                  <button className="mt-2 text-accent hover:underline" type="button"
                    onClick={() => setFilters(initialFilters)}>Clear filters</button>
                </div>
              )}
              {visibleItems.map((item) => {
                const version = displayedVersion(item, rawPreferences)
                return (
                  <div key={item.id} className="library-card-wrap" data-library-item={item.id}
                    data-library-name={version.name} data-library-paired={item.versions.length > 1 || undefined}>
                    {bulkMode && (
                      <input className="library-checkbox" type="checkbox" checked={checkedIds.has(item.id)}
                        aria-label={`Select ${version.name}`} onChange={(event) => toggleChecked(item.id, event.currentTarget.checked,
                          event.nativeEvent instanceof MouseEvent && event.nativeEvent.shiftKey)} />
                    )}
                    <LibraryEntry item={item} version={version} selected={item.id === selected?.id}
                      inProject={item.versions.some((file) => projectSources?.has(file.id))}
                      onExpand={() => expandPreview(item.id)}
                      onSelect={(range) => {
                        setSelectedId(item.id)
                        if (bulkMode) toggleChecked(item.id, !checkedIds.has(item.id), range)
                      }} />
                    <button type="button" className="icon-button card-expand" aria-label={`Expand ${version.name}`}
                      title="Expand preview" onClick={() => expandPreview(item.id)}><Expand size={15} /></button>
                  </div>
                )
              })}
            </LibraryExplorer>
            {bulkMode && (editItems.length > 0 || (project && visibleItems.length > 0)) && (
              <div className="library-submit">{archiveButton}{project && addToProjectButton}</div>
            )}
            <ImportNotice progress={progress} result={result} onDismiss={() => setResult(null)} />
          </main>
        </LibraryWorkspace>
      )}

      <aside className="sidebar project-sidebar" aria-labelledby="project-media-title" hidden={view !== 'project'}>
        <div className="sidebar-head project-sidebar-head">
          <h2 id="project-media-title">Project media</h2>
          {projectItems && <span className="item-count" aria-label={`${projectItems.length} items`}>{projectItems.length}</span>}
          <button className="library-action" type="button" aria-label="Add media" title="Add media" onClick={chooseProjectMedia}>
            <Plus size={15} aria-hidden="true" /> <span className="project-add-label">Add</span>
          </button>
        </div>
        {(!!projectItems?.length || !!selectedEdit) && selectWithNavi}
        {projectItems && <ProjectFolders tree={tree} items={projectItems} view={folderView}
          disabled={working || creatingProject || Boolean(editorItem)} onOpen={openProjectFolder}
          onCreate={createDirectory} onDelete={deleteDirectory} onMove={fileItem} />}
        <div className="library-list">
          {projectError ? (
            <div className="sidebar-message" role="alert">
              <p>{projectError}</p>
              <button className="mt-2 text-accent hover:underline" type="button" onClick={() => {
                setProjectError('')
                setProjectAttempt((current) => current + 1)
              }}>Try again</button>
            </div>
          ) : project && !projectItems ? (
            <p className="sidebar-message" role="status">Loading project…</p>
          ) : visibleCopies?.length ? (
            <ProjectRows items={visibleCopies} selectedId={selectedEdit ? undefined : currentItem?.id}
              coverId={coverItemId} visible={view === 'project'} disabled={photoEditorOpen && working}
              canMove={!working && !creatingProject && !editorItem} onMove={moveItem}
              onSelect={(id) => {
                if (editorItem && editorItem.id !== id) setEditorItem(null)
                setSelectedProjectId(id)
                setSelectedEdit(null)
              }} />
          ) : <p className="sidebar-message">{folderView === 'all' ? 'Copies added to a project appear here.' : 'No media in this folder.'}</p>}
        </div>
      </aside>

      <main className="preview" hidden={view !== 'project' || photoEditorOpen}>
        <div className="preview-head">
          <div className="preview-name">
            <PanelsTopLeft size={17} aria-hidden="true" />
            <h2 className="truncate" title={projectPreviewName}>{projectPreviewName ?? 'Project workspace'}</h2>
          </div>
          {view === 'project' && project && !!projectItems?.length && (
            <div className="project-navi" key={project.id}>
              <Navi disabled={working || creatingProject || !!editorItem} target={{
                projectName: project.name, items: projectItems, coverItemId,
                onApplied: result => {
                  setProjectItems(result.items)
                  setCoverItemId(result.coverItemId)
                  setProjectRevision(current => current + 1)
                },
              }} />
              {projectItems.some(item => item.kind === 'image') && (
                <ShootAlbum key={project.id} project={project} items={projectItems} onOpen={openReviewedAlbum}
                  disabled={working || creatingProject || !!editorItem} />
              )}
            </div>
          )}
        </div>
        <div className="preview-stage">
          {view === 'project' && (selectedEdit ? <MediaPreview key={selectedEdit.id} item={{ ...selectedEdit, kind: 'image' }} />
            : currentItem ? <MediaPreview key={currentItem.previewUrl} item={currentItem} />
            : projectError ? <StudioEmpty title="Project media unavailable" />
            : project && !projectItems ? <p className="text-sm text-muted" role="status">Loading project…</p>
            : project ? <StudioEmpty title={folderView === 'all' ? 'Make this album yours' : 'No media in this folder'} description="Add photos or videos from the library to start editing." icon={PanelsTopLeft}>
              <div className="empty-selection">
                <button className="button button-primary" type="button" onClick={chooseProjectMedia}>
                  <Plus size={16} aria-hidden="true" /> Choose media
                </button>
                {!projectItems?.length && selectWithNavi}
              </div>
            </StudioEmpty> : <StudioEmpty title="Start a project" icon={PanelsTopLeft}
              description="Create or select a project to edit copies and build an album." />)}
          {view === 'project' && dropOverlay}
        </div>
      </main>

      <aside className="inspector" aria-label="Workspace controls" hidden={view !== 'project' || photoEditorOpen}>
        {project && view === 'project' && <ProjectEditPicker key={project.id} project={project} selected={selectedEdit}
          onSelect={setSelectedEdit} />}
        {view === 'project' && selectedEdit && (
          <section className="inspector-section">
            <h2>Saved edit</h2>
            {files.some(({ id }) => id === selectedEdit.sourceId) && (
              <button className="button button-secondary" type="button" onClick={() => viewOriginal(selectedEdit.sourceId)}>View original</button>
            )}
            <a className="button button-secondary" href={selectedEdit.previewUrl} download={selectedEdit.name}>
              <ArrowDownToLine size={16} aria-hidden="true" /> Download copy
            </a>
          </section>
        )}
        {view === 'project' && currentItem && !selectedEdit && (
          <section className="inspector-section" aria-label="Edit project media">
            <h2>{currentItem.kind === 'video' ? 'Video' : 'Photo'}</h2>
            <button className="button button-secondary" type="button" ref={editButton}
              disabled={working || creatingProject} onClick={() => setEditorItem(currentItem)}>
              <Pencil size={16} aria-hidden="true" /> {currentItem.kind === 'video' ? 'Edit video' : 'Edit photo'}
            </button>
            {currentItem.editedUrl && (
              <a className="button button-secondary" href={currentItem.editedUrl} download>
                <ArrowDownToLine size={16} aria-hidden="true" /> Download edited photo
              </a>
            )}
            {currentItem.kind === 'image' && (
              <button className="button button-secondary" type="button" disabled={working || creatingProject} onClick={toggleCover}>
                <ImageIcon size={16} aria-hidden="true" /> {coverItemId === currentItem.id ? 'Remove album cover' : 'Use as album cover'}
              </button>
            )}
            {(currentItem.title || currentItem.caption) && (
              <div className={`item-caption caption-${currentItem.style}`}>
                {currentItem.title && <h3>{currentItem.title}</h3>}
                {currentItem.caption && <p>{currentItem.caption}</p>}
              </div>
            )}
            {!!tree.length && <label className="grid gap-1 min-w-0 text-xs text-muted">Move to folder
              <select className="field w-full min-w-0" value={currentItem.folderId ?? ''} disabled={working || creatingProject}
                onChange={event => fileItem(currentItem.id, event.target.value || null)}>
                <option value="">Unfiled</option>
                {tree.map(folder => <option key={folder.id} value={folder.id}>{folder.path}</option>)}
              </select>
            </label>}
            <div className="album-order" aria-label="Album order">
              <AlbumPosition key={currentItem.id + ':' + currentIndex} position={currentIndex + 1}
                count={visibleCopies?.length ?? 0} disabled={working || creatingProject}
                onMove={(index) => moveItem(currentIndex, index)} />
              <button className="icon-button" type="button" title="Move earlier" aria-label="Move earlier"
                disabled={working || creatingProject || currentIndex === 0}
                onClick={() => moveItem(currentIndex, currentIndex - 1)}><ArrowUp size={16} /></button>
              <button className="icon-button" type="button" title="Move later" aria-label="Move later"
                disabled={working || creatingProject || currentIndex >= (visibleCopies?.length ?? 0) - 1}
                onClick={() => moveItem(currentIndex, currentIndex + 1)}><ArrowDown size={16} /></button>
            </div>
            <div className="project-item-links">
              <a href={currentItem.originalUrl} download>Download source copy</a>
              <button className="icon-button" title="Remove copy" aria-label="Remove copy"
                type="button" disabled={working || creatingProject} onClick={removeItem}><Trash size={16} aria-hidden="true" /></button>
            </div>
          </section>
        )}
        {project && <section className="inspector-section album-section" aria-label="Album" hidden={view !== 'project'}>
          <h2>Album</h2>
          {!!projectItems?.length && <AlbumUpdate key={project.id} project={project} items={projectItems}
            coverItemId={coverItemId} disabled={working || creatingProject || !!editorItem || !!progress}
            onApplied={(updated, added) => {
              setProjectItems(updated)
              if (added) {
                setProjectRevision(current => current + 1)
                setFolderView('all')
                setSelectedEdit(null)
                const previous = new Set(projectItems.map(item => item.id))
                const first = updated.find(item => !previous.has(item.id))
                if (first) setSelectedProjectId(first.id)
              }
              projectNotice(added ? `Added ${added} to the existing album.` : 'Imports marked as reviewed.')
            }} />}
          <AlbumControls key={project.id} project={project} hasItems={Boolean(projectItems?.length)} revision={projectRevision}
            onSaved={item => {
              if (item) setProjectItems(items => items?.map(entry => entry.id === item.id ? item : entry) ?? null)
              setProjectRevision(current => current + 1)
            }}
            disabled={working || !projectItems} />
        </section>}
      </aside>
      {project && editorItem && (
        <ProjectItemEditor project={project} item={editorItem} onClose={closeEditor} onSaved={showSavedItem}
          saveBlocked={photoEditorOpen && creatingProject} onSavingChange={photoEditorOpen ? setWorking : undefined}>
          {dropOverlay}
        </ProjectItemEditor>
      )}
    </div>
  )
}
