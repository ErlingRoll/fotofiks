import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { readResponse, type PhotoPoint } from './media'

let lastView: { center: L.LatLngExpression, zoom: number } = { center: [30, 0], zoom: 2 }

export default function LocationDialog({ initial, mixed, count, ids, onClose, onSaved }: {
  initial: PhotoPoint | null
  mixed: boolean
  count: number
  ids: string[]
  onClose: () => void
  onSaved: (ids: Set<string>, location: PhotoPoint | null) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const container = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const [lat, setLat] = useState(initial?.lat.toString() ?? '')
  const [lng, setLng] = useState(initial?.lng.toString() ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [offline, setOffline] = useState(false)
  const valid = lat !== '' && lng !== '' && Math.abs(Number(lat)) <= 90 && Math.abs(Number(lng)) <= 180

  useEffect(() => {
    const modal = dialog.current!
    modal.showModal()
    const element = container.current!
    const view = L.map(element, { minZoom: 1, maxZoom: 19, worldCopyJump: true })
    map.current = view
    view.setView(initial ?? lastView.center, initial ? 14 : lastView.zoom)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).on('tileerror', () => setOffline(true)).on('tileload', () => setOffline(false)).addTo(view)
    view.on('click', ({ latlng }) => {
      setLat(latlng.lat.toFixed(6))
      setLng(latlng.wrap().lng.toFixed(6))
    })
    const observer = new ResizeObserver(() => view.invalidateSize())
    observer.observe(element)
    return () => {
      lastView = { center: view.getCenter(), zoom: view.getZoom() }
      observer.disconnect()
      view.remove()
      map.current = null
      modal.close()
    }
  }, [initial])

  useEffect(() => {
    if (!valid) return
    const pin = L.circleMarker([Number(lat), Number(lng)], {
      radius: 9, color: 'white', weight: 3, fillColor: '#7032d2', fillOpacity: 1, interactive: false,
    }).addTo(map.current!)
    return () => { pin.remove() }
  }, [lat, lng, valid, initial])

  async function save(location: PhotoPoint | null) {
    setSaving(true)
    setError('')
    try {
      await readResponse(await fetch('/api/media/location', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ itemIds: ids, location }),
      }), 'Could not save the location.')
      onSaved(new Set(ids), location)
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save the location.')
      setSaving(false)
    }
  }

  return <dialog ref={dialog} aria-labelledby="location-title" onCancel={event => {
    event.preventDefault()
    if (!saving) onClose()
  }} className="m-auto w-[min(760px,94vw)] rounded-xl border border-[var(--edge)] bg-[var(--surface)] text-[var(--ink)] backdrop:bg-black/70">
    <div className="grid gap-3 p-4">
      <header>
        <h3 id="location-title" className="font-semibold">Set location for {count} {count === 1 ? 'photo' : 'photos'}</h3>
        <p className="text-sm text-muted">Click the map or enter coordinates. {mixed && 'This selection has different locations.'}</p>
      </header>
      <div ref={container} className="h-[min(48dvh,420px)] rounded-lg" aria-label="Location map" />
      {offline && <p role="status" className="text-sm">Map tiles unavailable. You can still enter coordinates.</p>}
      <div className="flex items-end gap-2">
        {(['Latitude', 'Longitude'] as const).map((label, index) =>
          <label key={label} className="grid min-w-0 flex-1 gap-1 text-xs text-muted">{label}
            <input type="number" step="any" min={index ? -180 : -90} max={index ? 180 : 90}
              className="min-w-0 rounded-md border border-[var(--edge)] bg-[var(--raised)] p-2 text-sm text-white"
              value={index ? lng : lat} onChange={event => (index ? setLng : setLat)(event.target.value)} />
          </label>)}
        <button className="button button-secondary" disabled={!valid}
          onClick={() => map.current?.setView([Number(lat), Number(lng)], 15)}>Zoom to pin</button>
      </div>
      <p className="text-xs text-muted">Saved in the library only. Original files stay unchanged.</p>
      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
      <footer className="flex flex-wrap justify-end gap-2">
        {(initial || mixed) && <button className="button button-secondary mr-auto" disabled={saving}
          onClick={() => save(null)}>Remove location</button>}
        <button className="button button-secondary" disabled={saving} onClick={onClose}>Cancel</button>
        <button className="button button-primary" disabled={!valid || saving}
          onClick={() => save({ lat: Number(lat), lng: Number(lng) })}>{saving ? 'Saving…' : 'Save location'}</button>
      </footer>
    </div>
  </dialog>
}
