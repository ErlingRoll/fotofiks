import { useEffect, useState } from 'react'
import { LuLoaderCircle, LuMapPin, LuSparkles } from 'react-icons/lu'
import { readResponse } from './media'
import type { ProjectItem } from './projectMedia'
import './trip.css'

interface Photo {
  id: string
  clock: string | null
  hasZone: boolean
  match: null | { conflict: true } | { area: number[]; seconds: number | null; source: number }
}
interface Report {
  revision: string
  photos: Photo[]
  counts: Record<string, number>
}
type Labels = Record<string, string>
const zones = [['Asia/Tokyo', 'Japan'], ['Europe/Oslo', 'Norway'], ['UTC', 'UTC']]

async function post<T>(url: string, body: object, signal: AbortSignal) {
  const response = await fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
  })
  return readResponse<T>(response, 'Could not check these photos.')
}

function evidence(p: Photo) {
  if (!p.clock) return 'Missing capture time'
  if (!p.match) return 'No match'
  if ('conflict' in p.match) return 'Conflicting locations'
  return 'File ' + p.match.source + ' · ' + (p.match.seconds === null ? 'Visit' : p.match.seconds + 's apart')
    + ' · ' + p.match.area.join(', ')
}

export default function TripCaptions({ items, cover, url, signal, onBack, onSave, saving }: {
  items: ProjectItem[]
  cover: string | null
  url: string
  signal: AbortSignal
  onBack: () => void
  onSave: (revision: string, changes: Labels) => Promise<void>
  saving: boolean
}) {
  const [report, setReport] = useState<Report>()
  const [files, setFiles] = useState<File[]>([])
  const [zone, setZone] = useState('')
  const [delta, setDelta] = useState('0')
  const [visual, setVisual] = useState(false)
  const [existing, setExisting] = useState(items.some(item => item.kind === 'image' && !!item.caption))
  const [excluded, setExcluded] = useState<string[]>([])
  const [proposed, setProposed] = useState<Labels>()
  const [chosen, setChosen] = useState<Labels>({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'matching' | 'asking' | null>('matching')
  const blocked = !!busy || saving
  const byId = new Map(items.map(item => [item.id, item]))
  const photos = report?.photos ?? []
  const eligible = photos.filter(p => (!existing || byId.get(p.id)?.caption) && (visual || (p.match && 'area' in p.match)))
  const selected = eligible.filter(p => !excluded.includes(p.id))
  const timed = photos.filter(p => p.clock)
  const missingZone = timed.filter(p => !p.hasZone).length
  const matches = photos.filter(p => p.match && 'area' in p.match).length
  const clocks = timed.map(p => p.clock!).sort()
  const correction = Number(delta)
  const valid = !!delta.trim() && Number.isInteger(correction) && Math.abs(correction) <= 86400
  const [dirty, setDirty] = useState(false)

  async function inspect(input: File[], camera: string, seconds: number, abort: AbortSignal) {
    setError('')
    setBusy('matching')
    try {
      const files = await Promise.all(input.map(f => f.text()))
      const checked = await post<Report>(url, { action: 'match', items, coverItemId: cover, zone: camera, correction: seconds, files }, abort)
      if (abort.aborted) return
      if (checked.photos.some(p => !byId.has(p.id))) throw new Error('Reload the project to see the latest photos.')
      setReport(checked)
      setExcluded([])
      setDirty(false)
    } catch (err) {
      if (!abort.aborted) setError(err instanceof Error ? err.message : 'Could not read the trip.')
    } finally {
      if (!abort.aborted) setBusy(null)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    void inspect([], '', 0, controller.signal)
    return () => controller.abort()
  }, [url])

  async function suggest() {
    if (!report || blocked || !selected.length || (!visual && dirty)) return
    setError('')
    setBusy('asking')
    try {
      const photos = Object.fromEntries(selected.map(p => [p.id, !visual && p.match && 'area' in p.match ? p.match.area : null]))
      const labels = await post<Labels>(url, { action: 'suggest', revision: report.revision, visualOnly: visual, photos }, signal)
      if (signal.aborted) return
      setProposed(labels)
      setChosen(labels)
    } catch (err) {
      if (!signal.aborted) setError(err instanceof Error ? err.message : 'Could not get captions.')
    } finally {
      if (!signal.aborted) setBusy(null)
    }
  }

  function toggle(id: string, checked: boolean) {
    if (!proposed) {
      setExcluded(old => checked ? old.filter(key => key !== id) : [...old, id])
      return
    }
    const next = { ...chosen }
    if (checked) next[id] = proposed[id]
    else delete next[id]
    setChosen(next)
  }

  const count = proposed ? Object.keys(chosen).length : selected.length
  return <>
    <div className="navi-content trip">
      {proposed ? <>
        <h3>{Object.keys(proposed).length ? 'Review Norwegian labels' : 'Navi kept the current captions'}</h3>
        <p className="navi-hint">Only checked captions will change. Your photos, cover, layouts and order stay the same.</p>
      </> : <>
        <div className="trip-summary">
          <LuMapPin size={18} />
          <div><strong>{report ? timed.length + ' of ' + photos.length + ' photos have capture times' : 'Reading camera times…'}</strong>
            {!!timed.length && <p className="navi-hint">{clocks[0].slice(0, 10)} – {clocks.at(-1)!.slice(0, 10)} · {missingZone} without a time zone</p>}
          </div>
        </div>
        <label className="trip-check"><input type="checkbox" checked={visual} disabled={blocked}
          onChange={e => { setVisual(e.target.checked); setExcluded([]); setError('') }} /> Use photos without location history</label>
        {!visual && <>
          <div>
            <label>Trip exports
              <input className="field" type="file" multiple accept=".json,.jsonl,.rec,.gpx,.csv" disabled={blocked}
                onChange={e => { setFiles(Array.from(e.target.files ?? [])); setDirty(true); setError('') }} />
            </label>
            <p className="navi-hint">Choose Timeline JSON, OwnTracks JSON or REC, GPX or CSV together. Fotofiks reads the trip locally without saving the files.</p>
            {files.map((file, i) => <p key={i} className="navi-hint">{i + 1}. {file.name}</p>)}
          </div>
          <div>
            <div className="trip-clock">
              <label>Camera zone
                <select className="field" value={zone} disabled={blocked} onChange={e => { setZone(e.target.value); setDirty(true) }}>
                  <option value="">Compare zones</option>
                  {zones.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
                </select>
              </label>
              <label>Correction (s)
                <input type="number" className="field" min={-86400} max={86400} step={1} value={delta} disabled={blocked}
                  onChange={e => { setDelta(e.target.value); setDirty(true) }} />
              </label>
            </div>
            <p className="navi-hint">Camera zone fills missing offsets only. Add 60 seconds if the camera ran a minute slow.</p>
            {!valid && <p className="navi-error">Use whole seconds within one day.</p>}
          </div>
          <button type="button" className="button button-secondary" disabled={!files.length || !valid || blocked}
            onClick={() => void inspect(files, zone, correction, signal)}>Match timestamps</button>
          {report && !dirty && !!files.length && <div role="status" className="trip-result">
            <strong>{matches} of {photos.length} matched</strong>
            <p>Visit or GPS fix within 2 minutes. Conflicts and fixes over 150 m uncertainty are skipped.</p>
            {!!missingZone && <p>For photos without an offset, potential matches by zone are {zones.map(([key, name]) =>
              name + ' ' + report.counts[key]).join(' · ')}. {!zone && 'Choose a zone and match again to include these photos.'}</p>}
          </div>}
        </>}
        <label className="trip-check"><input type="checkbox" checked={existing} disabled={blocked}
          onChange={e => setExisting(e.target.checked)} /> Only refine existing captions</label>
        <p className="navi-hint">Navi suggests short Bokmål labels for places, objects or events. This project’s chat receives checked previews, captions, chapters and camera times{visual ? ' without location data' : ' with matched areas rounded to 0.01°'}. The full route stays local.</p>
      </>}
      {report && (proposed || visual || (!dirty && !!files.length)) && <>
        <div className="trip-actions">
          <strong>{count} selected</strong>
          <button className="navi-dislike" type="button" disabled={blocked} onClick={() => {
            if (proposed) setChosen(count ? {} : proposed)
            else setExcluded(count ? eligible.map(p => p.id) : [])
          }}>{count ? 'Clear selection' : 'Select all'}</button>
        </div>
        <ol>{photos.map((p, i) => {
          const item = byId.get(p.id)!
          if (proposed ? !proposed[p.id] : existing && !item.caption) return null
          return <li key={p.id}>
            <input type="checkbox" aria-label={'Include ' + item.name} disabled={blocked || (!proposed && !eligible.includes(p))}
              checked={proposed ? !!chosen[p.id] : selected.includes(p)} onChange={e => toggle(p.id, e.target.checked)} />
            <img alt="" loading="lazy" src={item.thumbnailUrl ?? undefined} />
            <div className="min-w-0">
              <h4>{i + 1}. {item.name}</h4>
              <p>{item.caption || 'No caption'}</p>
              {proposed && <p><strong>{proposed[p.id]}</strong></p>}
              <p className="navi-hint">{p.clock ?? 'No camera time'}{!visual && p.clock && ' · ' + evidence(p)}</p>
            </div>
          </li>
        })}</ol>
      </>}
      {error && <p role="alert" className="navi-error">{error}</p>}
    </div>
    <footer>
      <button className="button button-secondary" type="button" disabled={saving}
        onClick={() => proposed ? setProposed(undefined) : onBack()}>{busy ? 'Stop waiting' : 'Back'}</button>
      <button className="button button-primary" type="button" disabled={!count || blocked || (!visual && dirty)}
        onClick={() => proposed && report ? onSave(report.revision, chosen).catch(err => setError(err.message)) : void suggest()}>
        {blocked ? <LuLoaderCircle className="animate-spin" size={16} /> : <LuSparkles size={16} />}
        {saving ? 'Saving…' : busy === 'asking' ? 'Asking Navi…' : proposed ? 'Save captions' : 'Suggest labels'}
      </button>
    </footer>
  </>
}
