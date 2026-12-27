import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuSparkles, LuX } from 'react-icons/lu'
import { readResponse } from './media'
import type { ProjectItem } from './projectMedia'
import type { Project } from './projects'
import './navi.css'
import './albumUpdate.css'

interface Pick {
  id: string
  name: string
  offset: number
  section: string
  reason: string
  taken: string | null
  edit: { title: string; caption: string; chapter?: string }
}
interface Update {
  id: string
  state: 'running' | 'paused' | 'failed' | 'cancelled' | 'ready'
  stage: string
  completed: number
  total: number
  saved: number
  skipped: number
  error: string
  cancelled: boolean
  sequenceReviewed: boolean
  picks: Pick[]
  findings: string[]
  brief: string
}
interface Candidate { id: string; name: string; thumbnailUrl: string | null }
interface Status { job?: Update; groups?: Candidate[][] }
interface Props {
  project: Project
  items: ProjectItem[]
  coverItemId: string | null
  disabled: boolean
  onApplied: (items: ProjectItem[], count: number) => void
}

export default function AlbumUpdate({ project, items, coverItemId, disabled, onApplied }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [status, setStatus] = useState<Status>()
  const [brief, setBrief] = useState('Choose distinct new moments that belong in this album. Skip repeats and unrelated scenes.')
  const [excluded, setExcluded] = useState(new Set<string>())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const endpoint = '/api/projects/' + project.id + '/navi/update'
  const job = status?.job
  const running = job?.state === 'running'
  const ready = job?.state === 'ready'
  const needsReview = ready && !job.sequenceReviewed && job.picks.length > 0
  const groups = status?.groups ?? []
  const selected = groups.filter(group => !excluded.has(group[0].id))
  const kept = job?.picks.filter(pick => !excluded.has(pick.id)) ?? []
  const blocked = busy || disabled
  const chapterStarts = new Map<string, string>()
  let pending: Pick | undefined
  for (const pick of job?.picks ?? []) {
    if (pick.edit.chapter) pending = pick
    if (pending?.offset === pick.offset && pending.edit.chapter && !excluded.has(pick.id)) {
      chapterStarts.set(pick.id, pending.edit.chapter)
      pending = undefined
    }
  }

  useEffect(() => {
    if (!open || busy) return
    const controller = new AbortController()
    let timer: number
    async function poll() {
      try {
        const response = await fetch(endpoint, { cache: 'no-store', signal: controller.signal })
        const data = await readResponse<Status>(response, 'Could not load album updates.')
        if (controller.signal.aborted) return
        setStatus(data)
        if (data.job?.state === 'running') timer = window.setTimeout(poll, 1600)
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'Connection lost.')
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [endpoint, open, busy, attempt])

  async function send(method: string, body: object) {
    if (blocked) return
    setBusy(true)
    setError('')
    try {
      const response = await fetch(endpoint, {
        method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      })
      const data = await readResponse<Status & { items?: ProjectItem[]; added?: number }>(response, 'Could not update the album.')
      setExcluded(new Set())
      setStatus(data.job ? data : undefined)
      if (data.items) {
        dialog.current?.close()
        onApplied(data.items, data.added ?? 0)
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Connection lost. Check the album before retrying.')
    } finally { setBusy(false) }
  }

  function check(id: string, name: string) {
    return <input type="checkbox" aria-label={name} checked={!excluded.has(id)} disabled={blocked}
      onChange={e => {
        const next = new Set(excluded)
        if (e.target.checked) next.delete(id)
        else next.add(id)
        setExcluded(next)
      }} />
  }

  return <>
    <button type="button" className="button button-secondary album-update-button" disabled={disabled}
      aria-haspopup="dialog" onClick={() => {
        setStatus(undefined)
        setError('')
        setOpen(true)
        dialog.current?.showModal()
      }}><LuSparkles size={16} aria-hidden="true" /> Update album with Navi</button>
    {createPortal(<dialog ref={dialog} className="navi-dialog shoot-dialog album-update" aria-labelledby="update-title"
      onCancel={event => { if (busy) event.preventDefault() }} onClose={() => setOpen(false)}>
      <header>
        <span className="navi-icon"><LuSparkles size={20} /></span>
        <div className="min-w-0 flex-1">
          <h2 id="update-title">{ready ? 'Review additions' : 'Update album with Navi'}</h2>
          <p className="truncate">{project.name} · {items.length} existing items</p>
        </div>
        <button type="button" className="icon-button" aria-label="Close update" disabled={busy}
          onClick={() => dialog.current?.close()}><LuX size={18} /></button>
      </header>
      <div className="navi-content">
        {error && <div role="alert" className="navi-error">{error}
          <button className="button button-secondary" type="button" disabled={busy}
            onClick={() => { setError(''); setAttempt(a => a + 1) }}>Refresh</button></div>}
        {!status ? !error && <p role="status">Checking new imports…</p> : !job ? groups.length ? <>
          <div>
            <div className="flex flex-wrap items-center justify-between gap-1">
              <h3>{selected.length} of {groups.length} new captures selected</h3>
              <button type="button" className="text-accent text-sm" disabled={blocked}
                onClick={() => setExcluded(new Set(selected.length === groups.length ? groups.map(g => g[0].id) : []))}>
                {selected.length === groups.length ? 'Clear selection' : 'Select all'}
              </button>
            </div>
            <p className="navi-hint">Unreviewed imports since you created this album. RAW + JPEG pairs count once.</p>
          </div>
          <div className="update-grid">{groups.map(group => {
            const file = group[0]
            return <label key={file.id} title={file.name}>
              {file.thumbnailUrl && <img loading="lazy" alt="" src={file.thumbnailUrl} />}
              {check(file.id, file.name)}
              <span>{group.length === 2 ? 'RAW + JPEG' : file.name}</span>
            </label>
          })}</div>
          <label>What belongs in this album?
            <textarea className="field w-full" maxLength={400} rows={3} value={brief}
              onChange={e => setBrief(e.target.value)} disabled={blocked} />
          </label>
          <p>Navi keeps your photos in order and preserves edits, captions and cover. She places new photos between spreads by capture time, then reviews the result.</p>
          <p>Navi groups additions by day or place. She leaves captions blank unless she can identify a place.</p>
          <p className="navi-hint">This project’s Navi chat receives selected previews, detail crops, capture times, style, text, nearby album pages and edited previews of similar album photos to check for repeats. Unchecked imports stay available for later.</p>
        </> : <>
          <h3>No new photos to review</h3>
          <p>Import photos into the Library, then open this update again. Older photos are available through Select with Navi.</p>
        </> : running ? <div role="status">
          <h3>{job.cancelled ? 'Stopping…' : job.stage + ' · ' + job.completed + ' of ' + job.total}</h3>
          <progress max={job.total || 1} value={job.completed} />
          <p>{job.saved} replies saved. You can close this window and come back while Navi works.</p>
        </div> : needsReview ? <>
          <h3>Review {job.picks.length} saved additions together</h3>
          <p>Navi will check the sequence and chapter breaks using your saved edits. She’ll use confirmed place names and leave other captions blank.</p>
          <p className="navi-hint">This sends edited previews, nearby pages, capture times and project preferences to this project’s Navi chat. You’ll see the revised proposal before anything is added.</p>
        </> : ready ? <>
          <div>
            <h3>{job.picks.length ? kept.length + ' of ' + job.picks.length + ' additions selected' : 'No additions recommended'}</h3>
            <p className="navi-hint">Only checked photos will be added. Finishing marks this batch as reviewed, including skipped choices. Discard to keep it available.</p>
            {!!job.skipped && <p className="navi-error">{job.skipped} files could not be read and can be retried.</p>}
          </div>
          {job.findings.map((finding, i) => <p key={i} className="navi-message">{finding}</p>)}
          <ol>{job.picks.map(pick => <li key={pick.id}>
            <label>
              <span>{check(pick.id, pick.name)} {pick.name}</span>
              <img loading="lazy" alt={'Edited ' + pick.name} src={endpoint + '?id=' + job.id + '&photo=' + pick.id} />
              <strong>{chapterStarts.has(pick.id) ? 'New chapter · ' + chapterStarts.get(pick.id) : pick.section}</strong>
              <small>{pick.offset ? 'After original photo ' + pick.offset : 'At the beginning'} · {pick.taken?.slice(0, 16).replace('T', ' ') || 'No capture time'}</small>
              {pick.edit.title && <span>{pick.edit.title}</span>}
              {pick.edit.caption && <span>Place · {pick.edit.caption}</span>}
              <span className="navi-hint">Why Navi picked it · {pick.reason}</span>
            </label>
          </li>)}</ol>
        </> : <>
          <h3>Update paused</h3>
          {job.error && <p className="navi-error">{job.error}</p>}
          <p>{job.brief}</p>
          <p className="navi-hint">{job.saved} replies saved. Resume uses the same imports. Your album is unchanged.</p>
        </>}
      </div>
      <footer>
        {job && <button className="button button-secondary" type="button" disabled={blocked || (running && job.cancelled)}
          onClick={() => void send('DELETE', { id: job.id })}>{running ? 'Stop' : 'Discard'}</button>}
        {needsReview && <button type="button" className="button button-primary" disabled={blocked}
          onClick={() => void send('POST', { sequence: job.id })}>Review sequence</button>}
        {ready && !needsReview && <button type="button" className="button button-primary" disabled={blocked}
          onClick={() => void send('PATCH', { id: job.id, ids: kept.map(p => p.id) })}>
          {kept.length ? 'Add ' + kept.length + ' to album' : 'Mark reviewed'}
        </button>}
        {job && !running && !ready && <button type="button" className="button button-primary" disabled={blocked}
          onClick={() => void send('POST', { resume: job.id })}>Resume update</button>}
        {!job && !!groups.length && <button type="button" className="button button-primary" disabled={blocked || !selected.length}
          onClick={() => void send('POST', { items, coverItemId, brief, groups: selected.map(g => g.map(f => f.id)) })}>
          Review new photos
        </button>}
        {!job && !groups.length && <button className="button button-secondary" disabled={busy}
          onClick={() => dialog.current?.close()}>Close</button>}
      </footer>
    </dialog>, document.body)}
  </>
}
