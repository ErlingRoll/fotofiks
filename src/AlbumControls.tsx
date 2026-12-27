import BookLayout from './BookLayout'
import TurprepCaptions from './TurprepCaptions'
import TurprepExport from './TurprepExport'
import { useEffect, useRef, useState } from 'react'
import { LuArrowDownToLine, LuEye, LuLoaderCircle, LuPencil, LuUndo2, LuX } from 'react-icons/lu'
import { readResponse } from './media'
import type { ProjectItem } from './projectMedia'
import type { Project } from './projects'

type ExportQuality = 'full' | 'preview'

interface ExportJob {
  id: string
  state: 'queued' | 'running' | 'ready' | 'failed'
  completed: number
  total: number
  quality: ExportQuality
  error?: string
}

const clean = { dirty: false, error: '', undo: false, saved: false }

export default function AlbumControls({ project, hasItems, disabled, revision, onSaved }: {
  onSaved: (item: ProjectItem | null) => void
  project: Project
  hasItems: boolean
  disabled: boolean
  revision: number
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const previewFrame = useRef<HTMLIFrameElement>(null)
  const [open, setOpen] = useState(false)
  const [viewingPhoto, setViewingPhoto] = useState(false)
  const [editing, setEditing] = useState(false)
  const [editor, setEditor] = useState(clean)
  const [loaded, setLoaded] = useState(false)
  const canEdit = useRef(false)
  const [starting, setStarting] = useState(false)
  const [job, setJob] = useState<ExportJob | null>(null)
  const [quality, setQuality] = useState<ExportQuality>('full')
  const [jobRevision, setJobRevision] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [pollAttempt, setPollAttempt] = useState(0)
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const base = `/api/projects/${encodeURIComponent(project.id)}/album`
  const jobId = job?.id
  const processing = job?.state === 'queued' || job?.state === 'running'

  function command(type: string) {
    previewFrame.current?.contentWindow?.postMessage({ type }, '*')
  }

  function startEditing() {
    canEdit.current = true
    setEditing(true)
    command('edit')
  }

  function close() {
    if (canEdit.current && loaded) command('close')
    else dialog.current?.close()
  }

  useEffect(() => {
    if (!editor.dirty) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [editor.dirty])

  useEffect(() => {
    if (!open) return

    async function save(frame: Window, change: unknown) {
      try {
        const response = await fetch(`${base}/text`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(change), signal: AbortSignal.timeout(20000),
        })
        const result = await readResponse<{ value: string, item: ProjectItem | null }>(response, 'Could not save text.')
        onSaved(result.item)
        frame.postMessage({ type: 'result', value: result.value }, '*')
      } catch (error) {
        frame.postMessage({ type: 'result', error: error instanceof Error ? error.message : 'Could not save text.' }, '*')
      }
    }

    function onPreviewMessage(event: MessageEvent) {
      if (event.origin !== 'null' || event.source !== previewFrame.current?.contentWindow) return
      if (event.data === 'fotofix:album-photo-open') setViewingPhoto(true)
      if (event.data === 'fotofix:album-photo-close') setViewingPhoto(false)
      const message = event.data
      if (message?.type === 'album:ready') {
        setLoaded(true)
        if (canEdit.current) command('edit')
      }
      if (!canEdit.current) return
      if (message?.type === 'album:status') setEditor(message)
      if (message?.type === 'album:save' && event.source) void save(event.source as Window, message.change)
      if (message?.type === 'album:finished') {
        canEdit.current = false
        setEditing(false)
        if (message.action === 'close') dialog.current?.close()
      }
    }

    window.addEventListener('message', onPreviewMessage)
    return () => window.removeEventListener('message', onPreviewMessage)
  }, [open, base, onSaved])

  useEffect(() => {
    if (!jobId || !processing) return
    const controller = new AbortController()
    let timer = 0
    let failures = 0

    async function poll() {
      try {
        const response = await fetch(`${base}/export/${jobId}`, { signal: controller.signal, cache: 'no-store' })
        if (!controller.signal.aborted && response.status === 404) {
          setJob(null)
          setError('This export has expired. Prepare a new ZIP.')
          return
        }
        const status = await readResponse<ExportJob>(response, 'Could not get the export status.')
        if (controller.signal.aborted) return
        setError('')
        failures = 0
        setJob(status)
        if (status.state === 'queued' || status.state === 'running') timer = window.setTimeout(poll, 900)
      } catch (failure) {
        if (controller.signal.aborted) return
        failures += 1
        if (failures < 3) {
          timer = window.setTimeout(poll, 1200)
          return
        }
        setError(failure instanceof Error ? failure.message : 'Could not get the export status.')
      }
    }

    timer = window.setTimeout(poll, 500)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [base, jobId, pollAttempt, processing])

  useEffect(() => {
    if (!open || job?.state !== 'ready' || jobRevision !== revision) return
    const controller = new AbortController()
    const jobId = job.id
    fetch(`${base}/export/${jobId}`, { signal: controller.signal, cache: 'no-store' }).then((response) => {
      if (!controller.signal.aborted && response.status === 404) {
        setJob((current) => current?.id === jobId ? null : current)
      }
    }).catch(() => { /* The server will recheck the job when fetching the ZIP. */ })
    return () => controller.abort()
  }, [base, job, jobRevision, open, revision])

  function showPreview(edit = false) {
    setEditor(clean)
    setLoaded(false)
    canEdit.current = edit
    setEditing(edit)
    setOpen(true)
    setViewingPhoto(false)
    setPreviewAttempt((current) => current + 1)
    dialog.current?.showModal()
  }

  async function startExport(exportQuality: ExportQuality) {
    if (starting || processing || disabled || !hasItems) return
    setStarting(true)
    setError('')
    setJob(null)
    setJobRevision(revision)
    try {
      const response = await fetch(`${base}/export?quality=${exportQuality}`, { method: 'POST' })
      setJob(await readResponse<ExportJob>(response, 'Could not start the export.'))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not start the export.')
    } finally {
      setStarting(false)
    }
  }

  const busy = starting || processing
  const ready = job?.state === 'ready' && jobRevision === revision && job.quality === quality
  const feedback = error || (job?.state === 'failed' ? job.error ?? 'Could not export the album.' : '')

  return (
    <>
      <div className="album-actions">
        <button className="button button-secondary" type="button" onClick={() => showPreview()} disabled={disabled}>
          <LuEye size={17} aria-hidden="true" /> Preview album
        </button>
        <button className="button button-secondary" type="button" onClick={() => showPreview(true)} disabled={disabled}>
          <LuPencil size={17} aria-hidden="true" /> Edit album
        </button>
        <button className="button button-primary" type="button" disabled={disabled || !hasItems} onClick={() => {
          showPreview()
          if (!busy) {
            setQuality('full')
            void startExport('full')
          }
        }}>
          <LuArrowDownToLine size={17} aria-hidden="true" /> {busy ? 'Export progress' : 'Export album'}
        </button>
        <TurprepCaptions key={base} base={base} disabled={disabled || !hasItems}/>
        <TurprepExport key={base + revision} base={base} disabled={disabled || !hasItems || busy} revision={revision}/>
        <BookLayout key={base + '-book'} base={base} disabled={disabled || !hasItems}/>
      </div>
      <dialog className={`album-dialog${viewingPhoto ? ' album-dialog--photo' : ''}`} ref={dialog}
        aria-labelledby="album-dialog-title" onCancel={event => { event.preventDefault(); close() }} onClose={() => {
          canEdit.current = false
          setEditor(clean)
          setEditing(false)
          setOpen(false)
          setViewingPhoto(false)
        }}>
        <div className="album-dialog-layout">
          <header>
            <div className="min-w-0">
              <h2 id="album-dialog-title">{editing ? 'Edit album' : 'Album preview'}</h2>
              <p className="truncate" title={project.name}>{project.name}</p>
            </div>
            <div className="album-tools">
              {editing ? <>
                <button type="button" className="button button-secondary" disabled={!editor.undo} onClick={() => command('undo')}>
                  <LuUndo2 size={16} aria-hidden="true" /> Undo
                </button>
                <button type="button" className="button button-primary" disabled={!loaded} onClick={() => command('done')}>Done</button>
              </> : <button type="button" className="button button-secondary" disabled={!loaded} onClick={startEditing}>
                <LuPencil size={16} aria-hidden="true" /> Edit album
              </button>}
              <button className="icon-button" type="button" onClick={close} aria-label="Close album preview">
                <LuX size={20} aria-hidden="true" />
              </button>
            </div>
          </header>
          {open && <iframe key={previewAttempt} ref={previewFrame} title="Preview of the exported album" src={`${base}/preview?editor=1`}
            sandbox="allow-scripts" allowFullScreen onLoad={() => { setViewingPhoto(false); command('init') }} />}
          <footer>
            {editing ? <>
              <div className="album-export-status" role={editor.error ? 'alert' : 'status'}>
                {editor.error || (!loaded ? 'Loading text…' : editor.dirty ? 'Saving…' : editor.saved ? 'Saved' : 'Click any text to edit. Changes save automatically.')}
              </div>
              {editor.error && <div className="album-tools">
                <button type="button" className="button button-secondary" onClick={() => {
                  if (window.confirm('Close and discard unsaved text? Saved changes will remain.')) command('discard')
                }}>Discard unsaved</button>
                <button type="button" className="button button-primary" onClick={() => command('retry')}>Retry</button>
              </div>}
            </> : <>
              <div className="album-export-status" role={feedback ? 'alert' : 'status'}>
                {feedback || (busy
                  ? <><LuLoaderCircle size={17} className="animate-spin" aria-hidden="true" /> {job
                    ? `Preparing album · ${job.completed} of ${job.total} files` : 'Starting export…'}</>
                  : ready ? 'Album ZIP is ready. Extract it and open index.html.'
                    : job?.state === 'ready' && jobRevision !== revision ? 'The album changed. Prepare a new ZIP to include the latest edits.'
                      : project.review ? 'Both ZIPs include an offline gallery. Photo-only books also include a printable PDF.'
                        : 'Both ZIPs include an offline gallery, photos, and videos.')}
              </div>
              <div className="album-export-controls">
                <label className="album-quality">
                  <span>Export quality</span>
                  <select className="field" value={quality} disabled={busy || !hasItems}
                    onChange={(event) => setQuality(event.target.value as ExportQuality)}>
                    <option value="full">Full quality</option>
                    <option value="preview">Smaller preview</option>
                  </select>
                </label>
                {ready ? (
                  <div className="album-download-actions">
                    <button className="button button-secondary" type="button" onClick={() => void startExport(quality)} disabled={busy}>
                      Export again
                    </button>
                    <a className="button button-primary" href={`${base}/export/${job.id}/download`} download>
                      <LuArrowDownToLine size={17} aria-hidden="true" /> Download ZIP
                    </a>
                  </div>
                ) : processing && error ? (
                  <button className="button button-secondary" type="button" onClick={() => setPollAttempt((current) => current + 1)}>
                    Retry status
                  </button>
                ) : (
                  <button className="button button-primary" type="button" disabled={busy || !hasItems} onClick={() => void startExport(quality)}>
                    <LuArrowDownToLine size={17} aria-hidden="true" /> {feedback ? 'Retry export' : quality === 'preview' ? 'Prepare preview ZIP' : 'Prepare ZIP'}
                  </button>
                )}
              </div>
            </>}
          </footer>
        </div>
      </dialog>
    </>
  )
}
