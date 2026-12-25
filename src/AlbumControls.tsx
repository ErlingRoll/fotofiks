import { useEffect, useRef, useState } from 'react'
import { LuArrowDownToLine, LuEye, LuLoaderCircle, LuX } from 'react-icons/lu'
import { readResponse } from './media'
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

export default function AlbumControls({ project, hasItems, disabled, revision }: {
  project: Project
  hasItems: boolean
  disabled: boolean
  revision: number
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const previewFrame = useRef<HTMLIFrameElement>(null)
  const [open, setOpen] = useState(false)
  const [viewingPhoto, setViewingPhoto] = useState(false)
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

  useEffect(() => {
    if (!open) return

    function onPreviewMessage(event: MessageEvent) {
      if (event.origin !== 'null' || event.source !== previewFrame.current?.contentWindow) return
      if (event.data === 'fotofix:album-photo-open') setViewingPhoto(true)
      if (event.data === 'fotofix:album-photo-close') setViewingPhoto(false)
    }

    window.addEventListener('message', onPreviewMessage)
    return () => window.removeEventListener('message', onPreviewMessage)
  }, [open])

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

  function showPreview() {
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
        <button className="button button-secondary" type="button" onClick={showPreview} disabled={disabled}>
          <LuEye size={17} aria-hidden="true" /> Preview album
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
      </div>
      <dialog className={`album-dialog${viewingPhoto ? ' album-dialog--photo' : ''}`} ref={dialog}
        aria-labelledby="album-dialog-title" onClose={() => {
          setOpen(false)
          setViewingPhoto(false)
        }}>
        <div className="album-dialog-layout">
          <header>
            <div className="min-w-0">
              <h2 id="album-dialog-title">Album preview</h2>
              <p className="truncate" title={project.name}>{project.name}</p>
            </div>
            <button className="icon-button" type="button" onClick={() => dialog.current?.close()} aria-label="Close album preview">
              <LuX size={20} aria-hidden="true" />
            </button>
          </header>
          {open && <iframe key={previewAttempt} ref={previewFrame} title="Preview of the exported album" src={`${base}/preview`}
            sandbox="allow-scripts" allowFullScreen onLoad={() => setViewingPhoto(false)} />}
          <footer>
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
          </footer>
        </div>
      </dialog>
    </>
  )
}
