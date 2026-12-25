import { lazy, Suspense, useState } from 'react'
import { LuMapPin } from 'react-icons/lu'
import type { LibraryItem, PhotoPoint } from './media'

const LocationDialog = lazy(() => import('./LocationDialog'))

export default function PhotoLocation({ items, onSaved }: {
  items: LibraryItem[]
  onSaved: (ids: Set<string>, location: PhotoPoint | null) => void
}) {
  const [open, setOpen] = useState(false)
  const photos = items.filter(item => item.versions[0].kind === 'image')
  if (!photos.length) return null
  const files = photos.flatMap(item => item.versions)
  const first = files[0].location
  const mixed = files.some(({ location }) => location?.lat !== first?.lat || location?.lng !== first?.lng)
  const label = mixed ? 'Different locations' : first ? [first.lat, first.lng].map(n => n.toFixed(5)).join(', ') : 'Set location'
  return <>
    <button type="button" className="button button-secondary w-full" onClick={() => setOpen(true)}
      title="Set location on map">
      <LuMapPin size={16} /> {label}
    </button>
    {open && <Suspense fallback={<p className="text-sm">Opening map…</p>}>
      <LocationDialog initial={mixed ? null : first ?? null} mixed={mixed} count={photos.length}
        ids={files.map(file => file.id)} onClose={() => setOpen(false)} onSaved={onSaved} />
    </Suspense>}
  </>
}
