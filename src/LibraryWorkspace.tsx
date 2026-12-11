import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import './library.css'

const widthKey = 'fotofix.library-preview-width'
const minimum = 256

function readWidth() {
  try {
    return Number(localStorage.getItem(widthKey)) || null
  } catch {
    return null
  }
}

export default function LibraryWorkspace({ children, preview }: { children: ReactNode; preview: ReactNode }) {
  const workspace = useRef<HTMLDivElement>(null)
  const drag = useRef<{ startX: number; width: number } | null>(null)
  const [available, setAvailable] = useState(window.innerWidth)
  const [preferred, setPreferred] = useState(readWidth)
  const maximum = Math.max(minimum, available - 334)
  const clampWidth = (pixels: number) => Math.round(Math.max(minimum, Math.min(maximum, pixels)))
  const width = clampWidth(preferred ?? Math.max(320, Math.min(480, available * 0.3)))

  useLayoutEffect(() => {
    const element = workspace.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setAvailable(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  function saveWidth(pixels: number) {
    setPreferred(pixels)
    try {
      localStorage.setItem(widthKey, String(pixels))
    } catch {
      // The width still applies in the open workspace.
    }
  }

  return (
    <div className="library-workspace" ref={workspace} style={{ '--library-preview-width': `${width}px` } as CSSProperties}>
      {children}
      <div className="library-divider" role="separator" tabIndex={0} aria-label="Resize preview"
        aria-controls="library-preview" aria-orientation="vertical" aria-valuemin={minimum} aria-valuemax={maximum}
        aria-valuenow={width} aria-valuetext={`${width} pixels wide`}
        onPointerDown={(event) => {
          if (event.button !== 0 || !event.isPrimary) return
          drag.current = { startX: event.clientX, width }
          event.currentTarget.setPointerCapture(event.pointerId)
        }}
        onPointerMove={(event) => {
          if (drag.current && event.currentTarget.hasPointerCapture(event.pointerId)) {
            setPreferred(clampWidth(drag.current.width + drag.current.startX - event.clientX))
          }
        }}
        onLostPointerCapture={() => {
          if (!drag.current) return
          drag.current = null
          saveWidth(width)
        }}
        onKeyDown={(event) => {
          const destination = {
            ArrowLeft: width + 24, ArrowRight: width - 24, Home: minimum, End: maximum,
          }[event.key]
          if (destination === undefined) return
          event.preventDefault()
          saveWidth(clampWidth(destination))
        }} />
      <aside id="library-preview" className="library-preview" aria-label="Library preview">{preview}</aside>
    </div>
  )
}
