import { useEffect, useRef, useState } from 'react'
import { LuCalendarDays, LuX } from 'react-icons/lu'
import { readResponse } from './media'

type Photo = { id: string, title: string, name: string, chapter: string, captured: string, embedded: boolean, local: string, thumbnail: string }
type Review = { rows: Photo[], revision: string, zones: string[] }
type Plan = { first: string, last: string, camera: string, trip: string, overrides: Record<string, string> }
type Job = { id: string, state: string, completed: number, total: number, error?: string, days?: { date: string, count: number, size: number }[] }

const empty: Plan = { first: '', last: '', camera: '', trip: '', overrides: {} }

function previous(key: string): Plan {
  try { return JSON.parse(localStorage.getItem(key) || 'null') ?? empty } catch { return empty }
}

export default function TurprepExport({ base, disabled, revision }: { base: string, disabled: boolean, revision: number }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [review, setReview] = useState<Review>()
  const [plan, setPlan] = useState(() => previous(base))
  const [quality, setQuality] = useState('full')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [starting, setStarting] = useState(false)
  const [job, setJob] = useState<Job>()
  const [retry, setRetry] = useState(0)
  const [issuesOnly, setIssuesOnly] = useState(false)
  const { first, last, trip, camera, overrides } = plan
  const running = job?.state === 'queued' || job?.state === 'running'
  const busy = starting || running
  const readyId = job?.state === 'ready' ? job.id : undefined

  useEffect(() => {
    if (!open || !readyId) return
    const controller = new AbortController()
    fetch(base + '/export/' + readyId, { signal: controller.signal, cache: 'no-store' }).then(response => {
      if (!controller.signal.aborted && response.status === 404) {
        setJob(undefined)
        setError('This export expired. Prepare daily ZIPs again.')
      }
    }).catch(() => { /* The download endpoint checks the job again. */ })
    return () => controller.abort()
  }, [base, open, readyId])

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setLoading(true)
    setError('')
    fetch(base + '/turprep/review', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trip, camera }), signal: controller.signal,
    }).then(r => readResponse<Review>(r, 'Could not read capture dates.')).then(data => {
      if (!controller.signal.aborted) setReview(data)
    }).catch(e => {
      if (!controller.signal.aborted) { setReview(undefined); setError(e.message) }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [base, open, revision, trip, camera, retry])

  useEffect(() => {
    if (!running || !job) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(base + '/export/' + job.id, { signal: controller.signal })
        if (controller.signal.aborted) return
        if (response.status === 404) {
          setJob(undefined)
          setError('This export expired. Prepare daily ZIPs again.')
          return
        }
        const status = await readResponse<Job>(response, 'Could not check export.')
        if (!controller.signal.aborted) setJob(status)
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Could not check export.')
      }
    }, 1000)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [base, running, job, retry, open])

  function change(changes: Partial<Plan>) {
    setPlan({ ...plan, ...changes })
    setJob(undefined)
    if ('trip' in changes || 'camera' in changes) setLoading(true)
  }

  const dates: Record<string, string> = {}
  const counts = new Map<string, number>()
  const rows = (review?.rows ?? []).map((photo, i) => {
    const date = overrides[photo.id] ?? photo.local.slice(0, 10)
    const issue = !date || date < first || date > last
    if (!issue) counts.set(date, (counts.get(date) ?? 0) + 1)
    dates[photo.id] = date
    return { photo, date, issue, index: i + 1 }
  })
  const unresolved = rows.filter(row => row.issue).length

  async function prepare() {
    setError('')
    setStarting(true)
    setJob(undefined)
    try {
      const response = await fetch(base + '/turprep/export?quality=' + quality, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ first, last, dates, revision: review?.revision }),
      })
      setJob(await readResponse<Job>(response, 'Could not start export.'))
      try { localStorage.setItem(base, JSON.stringify(plan)) } catch { /* optional on this device */ }
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not export.') }
    finally { setStarting(false) }
  }

  return <>
    <button type="button" className="button button-secondary" disabled={disabled} onClick={() => {
      setOpen(true)
      setLoading(true)
      dialog.current?.showModal()
    }}><LuCalendarDays size={17}/> {busy ? 'Turprep progress' : 'Export for Turprep'}</button>
    <dialog className="album-dialog" ref={dialog} aria-label="Export for Turprep" onClose={() => setOpen(false)}>
      <div className="album-dialog-layout">
        <header><div><h2>Export for Turprep</h2><p>Review local dates before preparing a ZIP for each day.</p></div>
          <button className="icon-button" type="button" aria-label="Close date review" onClick={() => dialog.current?.close()}><LuX size={18}/></button>
        </header>
        <div className="min-h-0 overflow-auto px-4 text-sm">
          <fieldset disabled={busy} className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <label>First day<input type="date" className="field w-full" value={first} onChange={e => change({ first: e.target.value })}/></label>
            <label>Last day<input type="date" className="field w-full" min={first} value={last} onChange={e => change({ last: e.target.value })}/></label>
            {(['trip', 'camera'] as const).map(key => <label key={key}>{key === 'trip' ? 'Trip time zone' : 'Camera clock'}
              <select className="field w-full" value={plan[key]} onChange={e => change({ [key]: e.target.value })}>
                <option value="">{key === 'trip' ? 'Choose zone' : 'Unknown'}</option>
                {review?.zones.map(zone => <option key={zone}>{zone}</option>)}
              </select></label>)}
          </fieldset>
          <p className="my-3 text-xs text-muted">Camera clock applies only to photos without a recorded offset. Check flights and midnight crossings. Manual dates stay fixed when you change zones.</p>
          <div className="flex flex-wrap items-center gap-3">
            <strong>{loading ? 'Reading dates…' : `${counts.size} days · ${rows.length} photos`}</strong>
            <label><input type="checkbox" checked={issuesOnly} onChange={e => setIssuesOnly(e.target.checked)}/> Needs a date ({unresolved})</label>
            <button className="button button-secondary" type="button" disabled={busy || !Object.keys(overrides).length} onClick={() => change({overrides:{}})}>Reset manual dates</button>
          </div>
          <p className="my-2 text-xs text-accent">{[...counts].sort().map(([d, n]) => d + ' × ' + n).join('  ·  ')}</p>
          {job?.days && <div className="my-4 grid gap-2">
            <strong>Choose the dated ZIPs together in Turprep. Publishing is separate.</strong>
            {job.days.map(d => <a className="button button-primary" key={d.date} href={base + '/export/' + job.id + '/download?day=' + d.date} download>
              Download {d.date} ZIP · {d.count} · {(d.size / 1048576).toFixed(1)} MB</a>)}
          </div>}
          {open && rows.filter(row => !issuesOnly || row.issue).map(({photo:p, index, date, issue}) =>
            <div key={p.id} className="flex flex-wrap items-center gap-3 border-t border-white/10 py-3">
              <img className="h-16 w-20 rounded object-contain" src={p.thumbnail} loading="lazy" alt=""/>
              <div className="min-w-0 flex-[1_1_160px] break-words">
                <div>{index}. {p.name} {p.chapter} {p.title}</div>
                <div className="text-xs text-muted">{p.captured || 'Missing time'}{p.captured && !p.embedded && ' · no offset'}{p.local && ' → ' + p.local}</div>
              </div>
              <label className={issue ? 'text-amber-300' : 'text-muted'}>
                {issue ? 'Check date' : overrides[p.id] ? 'Manual' : p.embedded ? 'Recorded offset' : 'Camera clock'}
                <input type="date" className="field block" aria-label={'Day for ' + p.name} value={date} min={first} max={last} disabled={busy}
                  onChange={e => change({ overrides: { ...overrides, [p.id]: e.target.value } })}/>
              </label>
            </div>)}
        </div>
        <footer>
          <div className="album-export-status" role={error || job?.error ? 'alert' : 'status'}>
            {error || job?.error || (busy ? `Preparing · ${job?.completed ?? 0} of ${rows.length}` : job?.days ? 'Ready · Scroll to the top for downloads.' : 'Turprep uploads large days in parts. Up to 200 files per day, 50 MB each. No PDF.')}
          </div>
          {error && <button type="button" className="button button-secondary" onClick={() => setRetry(retry + 1)}>Refresh</button>}
          <select className="field" aria-label="Turprep quality" value={quality} disabled={busy} onChange={e => { setQuality(e.target.value); setJob(undefined) }}>
            <option value="full">Full quality</option><option value="preview">Smaller preview</option>
          </select>
          <button type="button" className="button button-primary" disabled={busy || loading || !rows.length || !!unresolved || !trip || !first || !last} onClick={prepare}>Prepare daily ZIPs</button>
        </footer>
      </div>
    </dialog>
  </>
}
