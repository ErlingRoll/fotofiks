import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuLoaderCircle, LuRotateCcw, LuSparkles, LuX } from 'react-icons/lu'
import { readResponse, type LibraryItem } from './media'
import type { Project } from './projects'
import type { ProjectItem } from './projectMedia'
import './navi.css'

type Mode = 'add' | 'remove'
type Scope = 'all' | 'visible' | 'checked'
interface Job {
  id: string
  mode: Mode
  maximum: number | null
  saved: number
  state: 'paused' | 'running' | 'ready' | 'failed' | 'cancelled'
  brief: string
  stage: string
  completed: number
  total: number
  skipped: number
  cancelled: boolean
  error: string
  picks: { id: string; reason: string }[]
}
interface Status {
  job: Job | null
  restore: { batch: string; count: number } | null
}
interface Result {
  items: ProjectItem[]
  coverItemId: string | null
}

function count(n: number) {
  return n + (n === 1 ? ' photo' : ' photos')
}

export default function NaviSelection({ project, items, coverItemId, afterItemId, all, visible, checked, folder,
  disabled, loading, failed, onApplied }: Result & {
  project: Project
  afterItemId: string | null
  all: LibraryItem[]
  visible: LibraryItem[]
  checked: LibraryItem[]
  folder?: { id: string; path: string }
  disabled: boolean
  loading: boolean
  failed: boolean
  onApplied: (result: Result, message: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [requestedMode, setMode] = useState<Mode>('add')
  const [scope, setScope] = useState<Scope>(checked.length ? 'checked' : 'all')
  const [briefs, setBriefs] = useState({
    add: 'Choose the strongest, most varied moments for “' + project.name + '”. Skip unrelated photos and near duplicates.',
    remove: 'Find weaker repeats and clear technical misses. Protect unique moments.',
  })
  const [limit, setLimit] = useState('')
  const [status, setStatus] = useState<Status>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [offline, setOffline] = useState(false)
  const [retry, setRetry] = useState(0)
  const [excluded, setExcluded] = useState<string[]>([])
  const [expanded, setExpanded] = useState('')
  const endpoint = '/api/projects/' + project.id + '/navi/selection'
  const job = status?.job
  const running = job?.state === 'running'
  const ready = job?.state === 'ready'
  const paused = job && !running && !ready
  const title = paused ? 'Resume selection' : running ? 'Selecting photos' : ready ? 'Review selection' : 'Select with Navi'
  const copies = items.filter(item => item.kind === 'image')
  const canRemove = copies.some(item => item.id !== coverItemId)
  const mode = canRemove ? requestedMode : 'add'
  const removing = (ready || running ? job.mode : mode) === 'remove'
  const present = new Set(items.map(item => item.sourceId))
  const choices = { all, visible, checked }[scope].filter(item => item.versions[0].kind === 'image'
    && !item.versions.some(file => present.has(file.id)))
  const available = removing ? copies.length : choices.length
  const files = removing ? new Map(copies.map(item => [item.sourceId, item]))
    : new Map(all.flatMap(item => item.versions).map(file => [file.id, file]))
  const picks = job?.picks ?? []
  const selected = picks.filter(pick => !excluded.includes(pick.id))
  const unavailable = selected.some(pick => !files.has(pick.id))
  const addingTo = folder?.path ?? 'Unfiled'
  const busy = saving || disabled

  useEffect(() => {
    if (saving) return
    const controller = new AbortController()
    let timer: number
    async function poll() {
      try {
        const response = await fetch(endpoint, { signal: controller.signal, cache: 'no-store' })
        const data = await readResponse<Status>(response, 'Could not check the selection.')
        if (controller.signal.aborted) return
        setOffline(false)
        setStatus(data)
        if (data.job?.state === 'running') timer = window.setTimeout(poll, 1400)
      } catch {
        if (!controller.signal.aborted) {
          setOffline(true)
          timer = window.setTimeout(poll, 4000)
        }
      }
    }
    void poll()
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [endpoint, open, saving, retry])

  useEffect(() => {
    setExcluded([])
    setExpanded('')
  }, [job?.id])

  async function send(method: string, body: object, message?: string) {
    if (busy) return
    setSaving(true)
    setError('')
    try {
      const response = await fetch(endpoint, { method, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) })
      const data = await readResponse<Job | Result>(response, 'Could not update the selection.')
      if (message) {
        setStatus(undefined)
        dialog.current?.close()
        onApplied(data as Result, message)
      } else if (method === 'POST') setStatus({ job: data as Job, restore: null })
      else setStatus(undefined)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Connection lost.')
    } finally {
      setSaving(false)
    }
  }

  const Icon = running ? LuLoaderCircle : LuSparkles
  return <>
    <button type="button" className="button select-navi" disabled={disabled} aria-haspopup="dialog"
      onClick={() => { setOpen(true); dialog.current?.showModal() }}>
      <Icon size={16} aria-hidden="true" className={running ? 'animate-spin' : ''} /> {title}
    </button>
    {createPortal(<dialog className="navi-dialog shoot-dialog selection-dialog" ref={dialog}
      aria-labelledby="selection-heading" onClose={() => setOpen(false)} onCancel={e => { if (saving) e.preventDefault() }}>
      <header>
        <span className="navi-icon"><LuSparkles size={20} aria-hidden="true" /></span>
        <div className="min-w-0 flex-1">
          <h2 id="selection-heading">{title}</h2>
          <p className="truncate">{project.name}</p>
        </div>
        <button type="button" className="icon-button" disabled={saving} aria-label="Close selection"
          onClick={() => dialog.current?.close()}><LuX size={18} /></button>
      </header>
      {paused ? <div className="navi-content" role="status">
        <h3>{job.state === 'cancelled' ? 'Selection stopped' : 'Selection paused'}</h3>
        {job.error && <p className="navi-error">{job.error}</p>}
        <p>{job.brief}</p>
        <p><strong>{job.saved}</strong> saved {job.saved === 1 ? 'reply' : 'replies'} · {job.mode === 'remove'
          ? 'Review removals' : job.maximum ? 'Up to ' + count(job.maximum) : 'No photo limit'}</p>
        <p className="navi-hint">Resume uses the original photos and reuses matching replies. Nothing changes until you approve the selection.</p>
      </div> : running ? <div className="navi-content" role="status">
        <h3>{job.cancelled ? 'Stopping…' : job.stage + ' · ' + job.completed + ' of ' + job.total}</h3>
        <progress value={job.completed} max={job.total} />
        <p>{job.brief}</p>
        <p className="navi-hint">{job.saved} {job.saved === 1 ? 'reply' : 'replies'} saved. You can close this window while Navi works. Nothing changes until you review her picks.</p>
      </div> : ready ? <div className="navi-content">
        <div>
          <h3>{picks.length ? count(picks.length) + (removing ? ' to remove from this project' : ' to add to ' + addingTo)
            : 'No photos matched this request'}</h3>
          <p className="navi-hint">{job.brief}</p>
          {!!job.skipped && <p className="navi-error">{count(job.skipped)} could not be read.</p>}
        </div>
        {!!picks.length && <>
          <p>{removing ? 'Only checked copies will leave this project. You can restore them with their edits. Library originals stay untouched.'
            : 'Only checked photos will be copied into this project. Click a photo to inspect it.'}</p>
          <div className="flex justify-between">
            <strong>{selected.length} of {picks.length} selected</strong>
            <button type="button" className="navi-dislike" disabled={busy} onClick={() => setExcluded(selected.length ? picks.map(p => p.id) : [])}>
              {selected.length ? 'Clear selection' : 'Select all'}</button>
          </div>
          <ol>{picks.map(({ id, reason }) => {
            const file = files.get(id)
            const full = expanded === id
            const url = full ? file?.previewUrl : file?.thumbnailUrl || file?.previewUrl
            return <li key={id} className="selection-row">
              {url && <button type="button" aria-expanded={full} aria-label={'Inspect ' + file?.name}
                onClick={() => setExpanded(full ? '' : id)}><img loading="lazy" src={url} alt="" /></button>}
              <label>
                <input type="checkbox" disabled={busy} checked={!excluded.includes(id)} onChange={e =>
                  setExcluded(e.target.checked ? excluded.filter(other => other !== id) : [...excluded, id])} />
                <span>{file?.name ?? 'Photo unavailable'}<small>{reason}</small></span>
              </label>
            </li>
          })}</ol>
          {unavailable && <p role="alert" className="navi-error">A selected photo is unavailable. Reload or start over.</p>}
        </>}
      </div> : status ? <div className="navi-content">
        {status.restore && <button type="button" className="navi-profile" disabled={busy}
          onClick={() => void send('PUT', { batch: status.restore?.batch }, 'Removed photos restored with their edits.')}>
          <LuRotateCcw size={16} /> Restore last removal ({status.restore.count})
        </button>}
        <div className="selection-modes">
          <button type="button" disabled={busy} aria-pressed={!removing} onClick={() => setMode('add')}>Add photos</button>
          <button type="button" disabled={busy || !canRemove} aria-pressed={removing} onClick={() => setMode('remove')}>Remove photos</button>
        </div>
        {!removing && <label>Look in
          <select className="field w-full mt-2" disabled={busy} value={scope} onChange={e => setScope(e.target.value as Scope)}>
            <option value="all">Entire Library · all folders</option>
            <option value="visible">Current Library view · filtered</option>
            <option value="checked">Checked in Library · including hidden ({checked.length})</option>
          </select>
        </label>}
        <div className="shoot-scope">
          <div className="shoot-strip">{(removing ? copies : choices.map(c => c.versions[0])).slice(0, 5).map(file =>
            file.thumbnailUrl && <img key={file.id} alt="" src={file.thumbnailUrl} />)}</div>
          <h3>{!removing && failed ? 'Library unavailable' : !removing && loading ? 'Loading Library…'
            : count(available) + (removing ? ' across all project folders' : ' available to add')}</h3>
          <p className="navi-hint">{removing ? 'The cover and videos are protected. Removed copies stay on disk so you can restore them here.'
            : 'Skips videos and photos already in the project. RAW + JPEG pairs count once. Add copies to ' + addingTo + '.'}</p>
        </div>
        <label>What should Navi {removing ? 'remove' : 'select'}?
          <textarea className="field w-full" rows={3} maxLength={400} disabled={busy} value={briefs[mode]}
            onChange={e => setBriefs({ ...briefs, [mode]: e.target.value })} />
        </label>
        {!removing && <label className="shoot-limit">Maximum photos
          <input className="field" type="number" min={1} disabled={busy} value={limit} placeholder="Unlimited" onChange={e => setLimit(e.target.value)} />
        </label>}
        <p className="navi-hint">This project’s Navi chat receives your brief, style and numbered previews of {count(available)} in batches.{' '}
          {!removing && copies.length > 0 && 'For close matches, Navi also sees the edited project preview to check for repeats. '}
          You’ll review her picks before anything changes.</p>
      </div> : !error && <div role="status" className="navi-content">Checking selection…</div>}
      {offline && <p role="status" className="navi-hint px-4 pb-2">Reconnecting to Fotofiks…</p>}
      {error && <div role="alert" className="navi-error px-4 pb-3">{error} <button type="button" className="navi-dislike"
        onClick={() => { setError(''); setRetry(n => n + 1) }}>Refresh</button></div>}
      <footer>
        {paused ? <>
          <button type="button" className="button button-secondary" disabled={busy} onClick={() => {
            setMode(job.mode)
            setBriefs({ ...briefs, [job.mode]: job.brief })
            setLimit(job.maximum?.toString() ?? '')
            void send('DELETE', { id: job.id })
          }}>Start over</button>
          <button type="button" className="button button-primary" disabled={busy}
            onClick={() => void send('POST', { resume: job.id })}>Resume selection</button>
        </> : running || ready ? <>
          <button type="button" className="button button-secondary" disabled={busy || job.cancelled}
            onClick={() => void send('DELETE', { id: job.id })}>{running ? 'Cancel selection' : 'Start over'}</button>
          {running ? <button type="button" className="button button-primary" disabled={saving}
            onClick={() => dialog.current?.close()}>Run in background</button>
            : !!picks.length && <button type="button" disabled={!selected.length || busy || unavailable}
              className={'button ' + (removing ? 'selection-remove' : 'button-primary')}
              onClick={() => void send('PATCH', { id: job.id, mode: job.mode, ids: selected.map(p => p.id),
                folderId: folder?.id, afterItemId: removing ? undefined : afterItemId },
                removing ? 'Removed from project. Restore from Select with Navi.' : 'Selected photos added to project.')}>
              {saving ? 'Saving…' : (removing ? 'Remove ' : 'Add ') + count(selected.length)}
            </button>}
        </> : <button type="button" className="button button-primary" disabled={busy || !status || !briefs[mode].trim()
          || (removing ? !canRemove : loading || failed || !available || !!limit && (!Number.isSafeInteger(+limit) || +limit < 1))}
          onClick={() => void send('POST', { mode, items, coverItemId, brief: briefs[mode],
            ...(!removing && { maximum: limit ? Number(limit) : null, groups: choices.map(c => c.versions.map(v => v.id)) }) })}>
          <LuSparkles size={16} /> {saving ? 'Starting…' : 'Ask Navi to select'}
        </button>}
      </footer>
    </dialog>, document.body)}
  </>
}
