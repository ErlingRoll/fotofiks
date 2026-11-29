import {
  LuAperture as Aperture, LuArrowDownToLine as ArrowDownToLine,
  LuCircleAlert as CircleAlert, LuClapperboard as Clapperboard, LuFolderOpen as FolderOpen,
  LuImage as ImageIcon, LuImages as Images, LuListChecks as ListChecks, LuLoaderCircle as LoaderCircle,
  LuPencil as Pencil, LuPlus as Plus, LuTag as Tag, LuX as X,
} from 'react-icons/lu'
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react'
import { toast } from 'react-toastify'
import ImageEditor from './ImageEditor'
import {
  filterLibrary, initialFilters, libraryLabels, LibraryFilterControls, MediaOrganization, type LibraryFilters,
} from './MediaOrganization'
import { ProjectEditPicker, ProjectPicker } from './ProjectControls'
import SdCardSource from './SdCardSource'
import {
  acceptedFiles, changeMediaLabels, displayedVersion, formatSize, formatType, groupMedia,
  importMedia, isMediaFile, listMedia, mergeMedia,
  type ImportResponse, type LabelChange, type LibraryItem, type MediaItem,
} from './media'
import { saveActiveProject, type ImageEdit, type Project } from './projects'
import { importCardFile, listCardFiles, SdCardDisconnectedError, type SdCard } from './sdCards'
import { readRawPreferences, saveRawPreferences } from './settings'

type ImportProgress = { message: string } | {
  completed: number
  total: number
  filename: string
}

interface ImportSource {
  name: string
  copy: () => Promise<ImportResponse>
}

interface ImportResult {
  added: number
  duplicates: number
  skipped: number
  failures: string[]
  note?: string
}

function LibraryEntry({ item, version, selected, onSelect }: {
  item: LibraryItem
  version: MediaItem
  selected: boolean
  onSelect: () => void
}) {
  const Icon = version.kind === 'video' ? Clapperboard : ImageIcon
  const thumbnail = version.thumbnailUrl ?? item.versions[0].thumbnailUrl
  return (
    <button
      className={`library-entry ${selected ? 'is-selected' : ''}`}
      type="button"
      onClick={onSelect}
      aria-current={selected || undefined}
      title={version.name}
    >
      <span className="thumbnail">
        {thumbnail
          ? <img src={thumbnail} alt="" loading="lazy" decoding="async" />
          : <Icon size={19} aria-hidden="true" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-semibold">{version.name}</span>
        <span className="mt-1 block text-[11px] text-muted">
          {formatType(version.extension)} · {formatSize(version.size)}
        </span>
      </span>
      {item.tags.length > 0 && <Tag size={13} className="shrink-0 text-accent" aria-label="Tagged" />}
    </button>
  )
}

function MediaPreview({ item, saved = false }: {
  item: Pick<MediaItem, 'kind' | 'name' | 'previewUrl'>
  saved?: boolean
}) {
  const [failed, setFailed] = useState(false)
  if (failed || !item.previewUrl) {
    return (
      <div className="empty-copy">
        <CircleAlert size={30} className="mb-4 text-muted" aria-hidden="true" />
        <h2>Preview unavailable</h2>
        <p>{saved ? 'This saved edit couldn’t be displayed.' : item.kind === 'video'
          ? 'This browser couldn’t play this video format. The original is saved in your library.'
          : 'This image couldn’t be displayed. The original is saved in your library.'}</p>
      </div>
    )
  }

  return item.kind === 'video' ? (
    <video
      className="preview-media"
      src={item.previewUrl}
      aria-label={item.name}
      controls
      playsInline
      preload="metadata"
      onError={() => setFailed(true)}
    />
  ) : (
    <img
      className="preview-media"
      src={item.previewUrl}
      alt={item.name}
      onError={() => setFailed(true)}
    />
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
  const [rawPreferences, setRawPreferences] = useState(readRawPreferences)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [project, setProject] = useState<Project | null>(null)
  const [creatingProject, setCreatingProject] = useState(false)
  const [editorSource, setEditorSource] = useState<MediaItem | null>(null)
  const [selectedEdit, setSelectedEdit] = useState<ImageEdit | null>(null)
  const [recentEdit, setRecentEdit] = useState<ImageEdit | null>(null)
  const [filters, setFilters] = useState(initialFilters)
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
  const folderInput = useRef<HTMLInputElement>(null)
  const dragDepth = useRef(0)
  const importing = useRef(false)
  const updatingLabels = useRef(false)
  const items = useMemo(() => groupMedia(files), [files])
  const labels = useMemo(() => libraryLabels(items), [items])
  const visibleItems = useMemo(() => filterLibrary(items, filters), [items, filters])
  const selected = visibleItems.find((item) => item.versions.some((version) => version.id === selectedId))
    ?? visibleItems[0]
  const preview = selected && displayedVersion(selected, rawPreferences)
  const pairedRaw = selected?.versions[1]
  const editItems = bulkMode ? visibleItems.filter((item) => checkedIds.has(item.id)) : selected ? [selected] : []
  const allVisibleChecked = visibleItems.length > 0 && editItems.length === visibleItems.length
  const canEditImage = !bulkMode && !selectedEdit && preview?.kind === 'image'
  const previewName = selectedEdit?.name ?? preview?.name

  useEffect(() => {
    let active = true
    listMedia()
      .then((media) => {
        if (active) setFiles((current) => mergeMedia(current, media))
      })
      .catch(() => {
        if (active) setFailedToLoad(true)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [loadAttempt])

  const chooseProject = useCallback((next: Project | null) => {
    setProject(next)
    setSelectedEdit(null)
    saveActiveProject(next)
  }, [])

  function chooseEdit(edit: ImageEdit | null) {
    if (edit) {
      setBulkMode(false)
      setCheckedIds(new Set())
    }
    setSelectedEdit(edit)
  }

  function viewOriginal(edit: ImageEdit) {
    const item = items.find(({ versions }) => versions.some(({ id }) => id === edit.sourceId))
    if (item) {
      if (!visibleItems.includes(item)) updateFilters(initialFilters)
      setSelectedId(edit.sourceId)
      const raw = item.versions[1]
      if (raw) chooseVersion(raw.id, raw.id === edit.sourceId)
    }
    setSelectedEdit(null)
  }

  function showSavedEdit(edit: ImageEdit) {
    setEditorSource(null)
    setRecentEdit(edit)
    chooseEdit(edit)
    toast.success('Image copy saved to the project.')
  }

  function chooseVersion(rawId: string, showRaw: boolean) {
    const preferences = new Set(rawPreferences)
    if (showRaw) preferences.add(rawId)
    else preferences.delete(rawId)
    setRawPreferences(preferences)
    saveRawPreferences(preferences)
  }

  function updateFilters(next: LibraryFilters) {
    setFilters(next)
    setCheckedIds(new Set())
  }

  function toggleChecked(id: string, checked: boolean) {
    setCheckedIds((current) => {
      const next = new Set(current)
      if (checked) next.add(id)
      else next.delete(id)
      return next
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
    importing.current = true
    setResult(null)
    if (message) setProgress({ message })
    const summary: ImportResult = { added: 0, duplicates: 0, skipped, failures: [] }
    let previewedNewItem = false
    try {
      const sources = await load()
      if (!sources.length && message) summary.note = 'No supported photos or videos found on this card.'
      for (const [index, source] of sources.entries()) {
        setProgress({ completed: index, total: sources.length, filename: source.name })
        try {
          const { item, duplicate } = await source.copy()
          setFiles((current) => duplicate && current.some(({ id }) => id === item.id)
            ? current
            : mergeMedia(current, [item]))
          if (duplicate) {
            summary.duplicates += 1
          } else {
            summary.added += 1
            if (!previewedNewItem) {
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
      importing.current = false
      setProgress(null)
      setResult(summary)
    }
  }

  function importFiles(files: File[]) {
    if (!files.length) return
    const supported = files.filter(isMediaFile)
    void importSources(async () => supported.map((file) => ({
      name: file.name,
      copy: () => importMedia(file),
    })), files.length - supported.length)
  }

  function importSdCard(card: SdCard) {
    void importSources(async () => (await listCardFiles(card.id)).map((file) => ({
      name: file.name,
      copy: () => importCardFile(card.id, file),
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

  function dropFiles(event: DragEvent) {
    event.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    importFiles(Array.from(event.dataTransfer.files))
  }

  return (
    <div
      className="workspace"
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
        <div className="flex items-center gap-2">
          <button type="button" className="button button-secondary" disabled={Boolean(progress)}
            onClick={() => folderInput.current?.click()}>
            <FolderOpen size={17} aria-hidden="true" />
            Import folder
          </button>
          <button type="button" className="button button-primary" disabled={Boolean(progress)}
            onClick={() => fileInput.current?.click()}>
            <Plus size={17} aria-hidden="true" />
            Import files
          </button>
        </div>
      </header>

      <aside className="sidebar" aria-labelledby="library-title">
        <div className="sidebar-head">
          <Images size={17} className="text-muted" aria-hidden="true" />
          <h2 id="library-title">Library</h2>
          <span className="text-xs tabular-nums text-muted" aria-label={`${visibleItems.length} of ${items.length} items`}>
            {visibleItems.length === items.length ? items.length : `${visibleItems.length} / ${items.length}`}
          </span>
          {items.length > 0 && (
            <button type="button" className="library-action ml-auto" aria-pressed={bulkMode} onClick={() => {
              setBulkMode(!bulkMode)
              setCheckedIds(new Set())
              setSelectedEdit(null)
            }}>
              <ListChecks size={15} aria-hidden="true" />
              {bulkMode ? 'Done' : 'Select'}
            </button>
          )}
        </div>
        <SdCardSource busy={Boolean(progress)} onImport={importSdCard} />
        {items.length > 0 && <LibraryFilterControls filters={filters} labels={labels} onChange={updateFilters} />}
        {bulkMode && visibleItems.length > 0 && (
          <button type="button" className="library-action select-visible" onClick={() => {
            setCheckedIds(new Set(allVisibleChecked ? [] : visibleItems.map((item) => item.id)))
          }}>
            {allVisibleChecked ? 'Clear selection' : 'Select all visible'}
          </button>
        )}
        <div className="library-list">
          {loading && items.length === 0 && <p className="sidebar-message" role="status">Loading…</p>}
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
          {!loading && !failedToLoad && items.length === 0 && (
            <p className="sidebar-message">Imported files appear here.</p>
          )}
          {items.length > 0 && visibleItems.length === 0 && (
            <div className="sidebar-message">
              <p>No files match these filters.</p>
              <button className="mt-2 text-accent hover:underline" type="button"
                onClick={() => updateFilters(initialFilters)}>Clear filters</button>
            </div>
          )}
          {visibleItems.map((item) => {
            const version = displayedVersion(item, rawPreferences)
            return (
              <div key={item.id} className="library-row">
                {bulkMode && (
                  <input className="library-checkbox" type="checkbox" checked={checkedIds.has(item.id)}
                    aria-label={`Select ${version.name}`} onChange={(event) => toggleChecked(item.id, event.currentTarget.checked)} />
                )}
                <LibraryEntry item={item} version={version} selected={!selectedEdit && item.id === selected?.id}
                  onSelect={() => {
                    setSelectedId(item.id)
                    setSelectedEdit(null)
                  }} />
              </div>
            )
          })}
        </div>
        <ImportNotice progress={progress} result={result} onDismiss={() => setResult(null)} />
      </aside>

      <main className="preview">
        <section className="project-bar" aria-label="Projects">
          <ProjectPicker selected={project} saving={creatingProject} onSelect={chooseProject}
            onSavingChange={setCreatingProject} />
          {project && <ProjectEditPicker key={project.id} project={project} selected={selectedEdit}
            recent={recentEdit?.projectId === project.id ? recentEdit : null} onSelect={chooseEdit} />}
          {canEditImage && !project && <p id="project-edit-hint" className="project-feedback">Select a project to edit images.</p>}
        </section>
        <div className="preview-head">
          <h2 className="min-w-0 flex-1 truncate" title={previewName}>{previewName ?? 'Preview'}</h2>
          {selectedEdit ? (
            <>
              <button className="button button-secondary" type="button" onClick={() => viewOriginal(selectedEdit)}>View original</button>
              <a className="button button-primary" href={selectedEdit.previewUrl} download={selectedEdit.name}>
                <ArrowDownToLine size={15} aria-hidden="true" /> Download copy
              </a>
            </>
          ) : preview && (pairedRaw ? (
            <div className="version-switch" role="group" aria-label="Preview version">
              <button type="button" aria-pressed={preview.id !== pairedRaw.id}
                onClick={() => chooseVersion(pairedRaw.id, false)}>JPEG</button>
              <button type="button" aria-pressed={preview.id === pairedRaw.id}
                onClick={() => chooseVersion(pairedRaw.id, true)}>RAW</button>
            </div>
          ) : (
            <span className="preview-filetype shrink-0 text-xs text-muted">
              {formatType(preview.extension)} · {formatSize(preview.size)}
            </span>
          ))}
          {canEditImage && (
            <button type="button" className="button button-secondary" disabled={!project || creatingProject || !preview.previewUrl}
              aria-describedby={project ? undefined : 'project-edit-hint'} onClick={() => setEditorSource(preview)}>
              <Pencil size={15} aria-hidden="true" /> Edit image
            </button>
          )}
        </div>
        <div className="preview-stage">
          {selectedEdit ? (
            <MediaPreview key={selectedEdit.id} item={{ ...selectedEdit, kind: 'image' }} saved />
          ) : preview ? (
            <MediaPreview key={preview.id} item={preview} />
          ) : items.length > 0 ? (
            <div className="empty-copy"><h2>No matching files</h2></div>
          ) : (
            <div className="empty-copy">
              <div className="drop-mark" aria-hidden="true">
                <span className="drop-mark-back" />
                <span className="drop-mark-front"><ArrowDownToLine size={29} strokeWidth={1.6} /></span>
              </div>
              <h2>Drop photos and videos here</h2>
              <p>Choose files or a folder to add them to your library.</p>
              <span className="mt-5 text-xs text-muted">JPEG, Sony RAW, MP4 and more</span>
            </div>
          )}
          {dragging && !progress && (
            <div className="drop-overlay">
              <ArrowDownToLine size={29} aria-hidden="true" />
              <span>Release to import</span>
            </div>
          )}
        </div>
        {!selectedEdit && (selected || bulkMode) && (
          <MediaOrganization key={bulkMode ? 'bulk' : selected?.id}
            items={editItems} labels={labels} bulk={bulkMode}
            disabled={loading || savingLabels} onChange={editLabels} />
        )}
      </main>
      {project && editorSource && (
        <ImageEditor project={project} source={editorSource} onClose={() => setEditorSource(null)} onSaved={showSavedEdit} />
      )}
    </div>
  )
}
