import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
  LuCheck as Check, LuChevronLeft as Previous, LuChevronRight as Next,
  LuX as Close, LuZoomIn as ZoomIn, LuZoomOut as ZoomOut,
} from 'react-icons/lu'
import type { MediaItem } from './media'

export default function LibraryViewer({ file, index, total, checked, onCheck, onStep, onDismiss, children }: {
  file: MediaItem
  index: number
  total: number
  checked: boolean
  onCheck: () => void
  onStep: (direction: -1 | 1) => void
  onDismiss: () => void
  children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const start = useRef<{ x: number; y: number } | null>(null)
  const [zoom, setZoom] = useState(false)

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  useLayoutEffect(() => {
    setZoom(false)
    start.current = null
  }, [file.id])

  useLayoutEffect(() => {
    const area = stage.current!
    area.scrollTo((area.scrollWidth - area.clientWidth) / 2, (area.scrollHeight - area.clientHeight) / 2)
  }, [zoom])

  return (
    <dialog className="library-viewer" ref={dialog} aria-label="Full screen preview"
      onCancel={onDismiss}
      onKeyDown={(event) => {
        if (event.target instanceof HTMLVideoElement || event.ctrlKey || event.metaKey || event.altKey) return
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          event.preventDefault()
          onStep(event.key === 'ArrowLeft' ? -1 : 1)
        }
      }}>
      <header>
        <strong className="truncate" title={file.name} aria-live="polite">{file.name}</strong>
        {file.kind === 'image' && (
          <button type="button" className="icon-button" aria-label={zoom ? 'Fit photo' : 'Zoom in'}
            title={zoom ? 'Fit photo' : 'Zoom in'} onClick={() => setZoom(!zoom)}>
            {zoom ? <ZoomOut size={19} /> : <ZoomIn size={19} />}
          </button>
        )}
        <button type="button" className="icon-button" aria-label="Close preview" title="Close (Esc)"
          autoFocus onClick={onDismiss}><Close size={21} /></button>
      </header>
      <div className="viewer-stage" ref={stage} data-zoom={zoom || undefined}
        onTouchStart={({ touches }) => {
          start.current = !zoom && touches.length === 1 && file.kind === 'image'
            ? { x: touches[0].clientX, y: touches[0].clientY } : null
        }}
        onTouchEnd={({ changedTouches }) => {
          if (!start.current) return
          const dx = changedTouches[0].clientX - start.current.x
          const dy = changedTouches[0].clientY - start.current.y
          if (Math.abs(dx) > Math.max(48, Math.abs(dy) * 1.5)) onStep(dx > 0 ? -1 : 1)
          start.current = null
        }}>
        {children}
      </div>
      <footer>
        <button className="icon-button" type="button" aria-label="Previous file" title="Previous (←)"
          disabled={index === 0} onClick={() => onStep(-1)}><Previous size={22} /></button>
        <span>{index + 1} / {total}</span>
        <button className="icon-button" type="button" aria-label="Next file" title="Next (→)"
          disabled={index === total - 1} onClick={() => onStep(1)}><Next size={22} /></button>
        <button className="button button-secondary" type="button" aria-pressed={checked} onClick={onCheck}>
          <Check size={16} aria-hidden="true" />{checked ? 'Selected' : 'Select'}
        </button>
      </footer>
    </dialog>
  )
}
