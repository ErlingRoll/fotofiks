import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuBookOpen, LuCircleCheck, LuLoaderCircle, LuSparkles, LuX } from 'react-icons/lu'
import { readResponse, type LibraryItem } from './media'
import type { Project } from './projects'
import type { ProjectItem } from './projectMedia'
import './navi.css'

interface Status {
  id: string
  state: 'running' | 'failed' | 'ready' | 'cancelled'
  stage: string
  completed: number
  total: number
  skipped: number
  cancelled: boolean
  sourceProjectId: string | null
  project: Project | null
  error: string
}

const endpoint = '/api/navi/album'

type Source =
  | { project: Project; items: ProjectItem[] }
  | { project?: undefined; items: LibraryItem[]; selected: boolean; hidden: number }

export default function ShootAlbum(props: Source & {
  disabled: boolean
  onOpen: (project: Project) => void
}) {
  const { project, disabled, onOpen } = props
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [brief, setBrief] = useState('')
  const [maximum, setMaximum] = useState('40')
  const [status, setStatus] = useState<Status | null>(null)
  const [dismissed, setDismissed] = useState('')
  const [error, setError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [saving, setSaving] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const copies = props.project ? props.items.filter(item => item.kind === 'image') : []
  const photos = props.project ? [] : props.items.filter(item => item.versions[0].kind === 'image')
  const previews = project ? copies : photos.slice(0, 5).map(item => item.versions[0])
  const pairs = photos.filter(item => item.versions.length === 2).length
  const sameSource = status?.sourceProjectId === (project?.id ?? null)
  const running = status?.state === 'running'
  const result = sameSource && status?.id !== dismissed ? status?.project : null
  const title = running ? 'Album progress' : result ? 'Album ready' : 'Make album with Navi'

  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function poll() {
      try {
        const response = await fetch(endpoint, { signal: controller.signal, cache: 'no-store' })
        const job = await readResponse<Status | null>(response, 'Could not check album progress.')
        if (controller.signal.aborted) return
        setStatus(job)
        setError('')
        if (job?.state === 'running') timer = window.setTimeout(poll, 1100)
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Connection lost.')
      }
    }
    if (!saving) void poll()
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [refresh, saving])

  async function submit(cancel: boolean) {
    if (saving) return
    setSaving(true)
    setSubmitError('')
    try {
      const response = await fetch(endpoint, {
        method: cancel ? 'DELETE' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(cancel ? { id: status?.id } : {
          brief, maximum: Number(maximum),
          ...(project ? { projectId: project.id, items: copies }
            : { groups: photos.map(photo => photo.versions.map(file => file.id)) }),
        }),
      })
      setStatus(await readResponse<Status>(response, 'Could not update the album job.'))
    } catch (e) {
      setSubmitError(e instanceof Error ? e.message : 'Connection lost.')
    } finally {
      setSaving(false)
    }
  }

  const Icon = running ? LuLoaderCircle : result ? LuCircleCheck : project ? LuBookOpen : LuSparkles
  return <>
    <button type="button" className={project ? 'button button-primary' : 'library-action shoot-start'} aria-haspopup="dialog"
      aria-label={title} title={title} disabled={disabled && !running && !result}
      onClick={() => { setOpen(true); dialog.current?.showModal() }}>
      <Icon className={running ? 'animate-spin' : ''} size={16} aria-hidden="true" />
      <span>{title}</span>{!project && <b>{running ? 'Busy' : result ? 'Ready' : 'Album'}</b>}
    </button>
    {createPortal(<dialog className={'navi-dialog shoot-dialog' + (result ? ' shoot-ready' : '')}
      ref={dialog} onClose={() => {
        setOpen(false)
        if (status && !running && !result) setDismissed(status.id)
        setSubmitError('')
      }} aria-labelledby="shoot-heading" onKeyDown={e => e.stopPropagation()}>
      <header>
        <span className="navi-icon"><Icon size={20} /></span>
        <div className="min-w-0 flex-1">
          <h2 id="shoot-heading" className="truncate">{result?.name ?? title}</h2>
          <p>{result ? `Navi chose ${result.selected} of ${result.captures} photos` : running
            ? (sameSource ? 'Navi is making a new project' : 'Another album is in progress')
            : project ? 'A new album from this project' : 'From a shoot to a reviewed book'}</p>
        </div>
        <button className="icon-button" aria-label="Close album maker" type="button" onClick={() => dialog.current?.close()}><LuX size={20} /></button>
      </header>
      {result ? <>
        <div className="shoot-review">
          <strong>Navi’s final review</strong> {result.review}
          {!!result.skipped && <p>{result.skipped} files could not be read.</p>}
        </div>
        {open && <iframe title="Reviewed album" sandbox="allow-scripts" src={`/api/projects/${result.id}/album/preview`} />}
      </> : running ? (
        <div className="navi-content" role="status">
          <h3>{status.cancelled ? 'Stopping…' : status.stage}</h3>
          <progress value={status.completed} max={status.total} aria-label={status.stage} />
          <p className="navi-hint">{status.completed} of {status.total} in this step. You can close this window and keep working. Leave the Fotofiks server running.</p>
          {!!status.skipped && <p>{status.skipped} unreadable files skipped.</p>}
        </div>
      ) : (
        <div className="navi-content">
          <div className="shoot-scope">
            <div className="shoot-strip">{previews.slice(0, 5).map(({ id, thumbnailUrl }) =>
              thumbnailUrl && <img key={id} alt="" src={thumbnailUrl} />)}</div>
            {props.project ? <>
              <h3>{copies.length} {copies.length === 1 ? 'photo' : 'photos'} from “{props.project.name}”</h3>
              <p className="navi-hint">All project folders are included. Videos are skipped.</p>
            </> : <>
              <h3>{photos.length} {props.selected ? 'selected' : 'visible'} photos{pairs > 0 && ` · ${pairs} RAW + JPEG pairs`}</h3>
              <p className="navi-hint">{props.selected ? (props.hidden ? `Includes ${props.hidden} hidden selections. ` : '') :
                'Use Select to choose a smaller shoot. '}Videos are skipped.</p>
            </>}
          </div>
          <label>What story should the album tell?
            <textarea className="field w-full" maxLength={400} rows={3} value={brief}
              placeholder="Let Navi decide, or describe the moments and mood you want to keep."
              onChange={e => setBrief(e.target.value)} />
          </label>
          <label className="shoot-limit">Maximum photos
            <input className="field" type="number" min={1} max={60} required value={maximum} onChange={e => setMaximum(e.target.value)} />
          </label>
          <p>{project
            ? 'Navi starts with your saved edits, selects and develops photos, then reviews the album before saving it as a new project. This project stays unchanged.'
            : 'Navi will compare shots, develop the keepers, design the book and review it before saving a new project. Originals stay in your library.'}</p>
          <p className="navi-hint">This sends previews and detail crops, including faces, to Navi’s saved chat in several rounds. {project && 'Saved settings, titles, captions and project direction are included. '}She can use her memory and your style settings. Large shoots can take a while.</p>
          {sameSource && status?.state === 'failed' && status.id !== dismissed && <p className="navi-error" role="alert">{status.error}</p>}
          {sameSource && status?.state === 'cancelled' && status.id !== dismissed && <p role="status">Stopped. No project was added. Sent messages may remain in saved chat.</p>}
        </div>
      )}
      {submitError && <div className="navi-error px-5 pb-2" role="alert">{submitError}</div>}
      {error && <div role="alert" className="navi-error px-5 pb-2">{error} <button type="button" className="underline" onClick={() => setRefresh(refresh + 1)}>Reconnect</button></div>}
      <footer>
        {result ? <>
          <button type="button" className="button button-secondary" onClick={() => {
            setDismissed(result.id)
            setBrief('')
          }}>{project ? 'Make another album' : 'Another shoot'}</button>
          <button type="button" className="button button-primary" disabled={disabled} onClick={() => {
            dialog.current?.close()
            onOpen(result)
          }}><LuBookOpen size={16} /> Open project</button>
        </> : running ? <>
          {sameSource && <button type="button" className="button button-secondary" disabled={saving || status.cancelled}
            onClick={() => void submit(true)}>Cancel album</button>}
          <button type="button" className="button button-primary" onClick={() => dialog.current?.close()}>Run in background</button>
        </> : <button type="button" className="button button-primary" onClick={() => void submit(false)}
          disabled={!previews.length || disabled || saving || !Number.isInteger(+maximum) || +maximum < 1 || +maximum > 60}>
          <LuSparkles size={16} /> Create reviewed album
        </button>}
      </footer>
    </dialog>, document.body)}
  </>
}
