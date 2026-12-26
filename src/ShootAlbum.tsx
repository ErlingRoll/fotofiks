import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuBookOpen, LuCircleCheck, LuLoaderCircle, LuSparkles, LuX } from 'react-icons/lu'
import { readResponse, type LibraryItem } from './media'
import { listProjects, type Project } from './projects'
import type { ProjectItem } from './projectMedia'
import './navi.css'

const BRIEF_LIMIT = 400

interface Status {
  id: string
  brief: string
  maximum: number | null
  language?: string
  reference?: string
  refine?: boolean
  places?: boolean
  saved: number
  state: 'paused' | 'running' | 'failed' | 'ready' | 'cancelled'
  stage: string
  completed: number
  total: number
  skipped: number
  cancelled: boolean
  sourceProjectId: string | null
  project: Project | null
  error: string
}

type Source =
  | { project: Project; items: ProjectItem[] }
  | { project?: undefined; items: LibraryItem[]; selected: boolean; hidden: number }

export default function ShootAlbum(props: Source & {
  disabled: boolean
  onOpen: (project: Project) => void
}) {
  const { project, disabled, onOpen } = props
  const endpoint = '/api/navi/album' + (project ? '?projectId=' + project.id : '')
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [brief, setBrief] = useState('')
  const briefId = useId()
  // Count normalized Unicode characters like the server, without truncating pasted text.
  const cleanBrief = brief.trim().normalize('NFC')
  const length = Array.from(cleanBrief).length
  const excess = length - BRIEF_LIMIT
  const briefError = excess > 0 ? `Remove ${excess} character${excess === 1 ? '' : 's'}.`
    : /[\p{Cc}\p{Cs}]/u.test(cleanBrief.replaceAll('\n', '')) ? 'Remove tabs or other control characters.' : ''
  const [language, setLanguage] = useState('nb')
  const [places, setPlaces] = useState(false)
  const [refine, setRefine] = useState(!!project?.review)
  const [reference, setReference] = useState('')
  const [projects, setProjects] = useState<Project[]>([])
  useEffect(() => {
    if (!project || !open || !refine) return
    const controller = new AbortController()
    listProjects(controller.signal).then(all => {
      if (!controller.signal.aborted) setProjects(all.filter(entry => entry.id !== project.id))
    }).catch(() => {
      if (!controller.signal.aborted) setSubmitError('Could not load comparison projects.')
    })
    return () => controller.abort()
  }, [project, open, refine])
  const [maximum, setMaximum] = useState('')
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
  const paused = status && sameSource && !running && !status.project && status.id !== dismissed
  const title = paused ? 'Resume album' : running ? 'Album progress' : result ? 'Album ready' : 'Make album with Navi'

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
        if (!controller.signal.aborted) {
          setError(e instanceof Error ? e.message : 'Connection lost.')
          timer = window.setTimeout(poll, 4000)
        }
      }
    }
    if (!saving) void poll()
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [refresh, saving, endpoint, open])

  async function submit(cancel: boolean, resume = false) {
    if (saving || (!cancel && !resume && briefError)) return
    setSaving(true)
    setSubmitError('')
    try {
      const response = await fetch(endpoint, {
        method: cancel ? 'DELETE' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(cancel ? { id: status?.id } : resume ? { resume: status?.id, projectId: project?.id } : {
          language, places, refine: !!project && refine,
          reference: project && refine && reference ? reference : null,
          brief: cleanBrief, maximum: maximum ? Number(maximum) : null,
          ...(project ? { projectId: project.id, items: copies }
            : { groups: photos.map(photo => photo.versions.map(file => file.id)) }),
        }),
      })
      setDismissed('')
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
      aria-label={title} title={title} disabled={disabled && !running && !result && !paused}
      onClick={() => { setOpen(true); dialog.current?.showModal() }}>
      <Icon className={running ? 'animate-spin' : ''} size={16} aria-hidden="true" />
      <span>{title}</span>{!project && <b>{running ? 'Busy' : result ? 'Ready' : 'Album'}</b>}
    </button>
    {createPortal(<dialog className={'navi-dialog shoot-dialog' + (result ? ' shoot-ready' : '')}
      ref={dialog} onClose={() => {
        setOpen(false)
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
          {result.located !== undefined && <p>Location data available for {result.located} source photos.</p>}
          {!!result.skipped && <p>{result.skipped} files could not be read.</p>}
        </div>
        {open && <iframe title="Reviewed album" sandbox="allow-scripts" src={`/api/projects/${result.id}/album/preview`} />}
      </> : paused ? (
        <div className="navi-content" role="status">
          <h3>{status.state === 'cancelled' ? 'Album stopped' : 'Album paused'}</h3>
          {status.error && <p className="navi-error">{status.error}</p>}
          {status.brief && <p>{status.brief}</p>}
          <p><strong>{status.saved}</strong> saved {status.saved === 1 ? 'reply' : 'replies'} · {status.maximum ? `Up to ${status.maximum} photos` : 'No photo limit'}</p>
          <p className="navi-hint">Resume uses the original photos and reuses matching replies. Only a reviewed album is saved as a project.</p>
        </div>
      ) : running ? (
        <div className="navi-content" role="status">
          <h3>{status.cancelled ? 'Stopping…' : status.stage}</h3>
          <progress value={status.completed} max={status.total} aria-label={status.stage} />
          <p className="navi-hint">{status.completed} of {status.total} in this step. You can close this window and keep working. {status.saved} {status.saved === 1 ? 'reply' : 'replies'} saved.</p>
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
          <div>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <label htmlFor={briefId}>What story should the album tell?</label>
              <span id={briefId + '-count'} className={`text-sm tabular-nums ${briefError ? 'navi-error' : 'navi-hint'}`}>
                {length} / {BRIEF_LIMIT}
              </span>
            </div>
            <textarea id={briefId} className="field w-full" rows={3} value={brief} disabled={saving}
              aria-invalid={!!briefError} aria-describedby={briefId + '-count ' + briefId + '-error'}
              placeholder="Let Navi decide, or describe the moments and mood you want to keep."
              onChange={e => { setBrief(e.target.value); setSubmitError('') }} />
            <div id={briefId + '-error'} className="navi-error mt-2 text-sm empty:hidden" role="status">{briefError}</div>
          </div>
          <label className="shoot-limit">Album language
            <select className="field" disabled={saving} value={language} onChange={e => setLanguage(e.target.value)}>
              <option value="nb">Norsk bokmål</option>
              <option value="en">English</option>
            </select>
          </label>
          <label className="shoot-limit">Maximum photos
            <input className="field" type="number" min={1} placeholder="Unlimited" value={maximum} disabled={saving}
              onChange={e => { setMaximum(e.target.value); setSubmitError('') }} />
          </label>
          {project && <div>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={refine} disabled={saving} onChange={e => setRefine(e.target.checked)} />
              Refine the existing album
            </label>
            {refine && <label className="shoot-limit mt-2">Compare with
              <select className="field" value={reference} disabled={saving} onChange={e => setReference(e.target.value)}>
                <option value="">This project only</option>
                {projects.map(entry => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
              </select>
            </label>}
            {refine && reference && <p className="navi-hint mt-2">Photos from both projects can be sent to Navi and included in the new edition.</p>}
          </div>}
          <div>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={places} disabled={saving} onChange={e => setPlaces(e.target.checked)} />
              Use photo locations for captions
            </label>
            <p className="navi-hint mt-1">Share camera dates and approximate areas from map pins or GPS, rounded to 0.1°. Add trip notes in the story above.</p>
          </div>
          <p>Navi selects and edits photos, writes occasional captions and checks the finished book. She saves a new project and keeps the originals unchanged.</p>
          <p className="navi-hint">Previews and detail crops, including faces, go to a dedicated project chat. {project && 'Saved edits, text and project direction are included. '}Navi can use her memory and your style settings.</p>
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
        </> : paused ? <>
          <button type="button" className="button button-secondary" disabled={saving} onClick={() => {
            setDismissed(status.id)
            setBrief(status.brief)
            setLanguage(status.language || 'nb')
            setPlaces(!!status.places)
            setReference(status.reference || '')
            setRefine(!!status.refine)
            setMaximum(status.maximum?.toString() ?? '')
          }}>Start over</button>
          <button type="button" className="button button-primary" disabled={saving}
            onClick={() => void submit(false, true)}>Resume album</button>
        </> : running ? <>
          {sameSource && <button type="button" className="button button-secondary" disabled={saving || status.cancelled}
            onClick={() => void submit(true)}>Cancel album</button>}
          <button type="button" className="button button-primary" onClick={() => dialog.current?.close()}>Run in background</button>
        </> : <button type="button" className="button button-primary" onClick={() => void submit(false)}
          disabled={!previews.length || disabled || saving || !!briefError || (!!maximum && (!Number.isSafeInteger(+maximum) || +maximum < 1))}>
          <LuSparkles size={16} /> Create reviewed album
        </button>}
      </footer>
    </dialog>, document.body)}
  </>
}
