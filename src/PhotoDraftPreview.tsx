import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'
import type { CaptionPoint, PhotoDraft } from './projectMedia'

const limit = (value: number) => Math.max(0, Math.min(1000, Math.round(value)))

export default function PhotoDraftPreview({ draft, point, onMove }: {
  draft: PhotoDraft
  point?: CaptionPoint
  onMove?: (point: CaptionPoint) => void
}) {
  const frame = useRef<HTMLDivElement>(null)
  const drag = useRef<{ pointerId: number; originX: number; originY: number; grabX: number; grabY: number } | null>(null)
  const [moving, setMoving] = useState<CaptionPoint | null>(null)
  const { caption, width, height } = draft
  const rangeX = caption ? width - caption.width - 2 * caption.margin : 0
  const rangeY = caption ? height - caption.height - 2 * caption.margin : 0
  const position = moving ?? point
  const x = position && caption ? caption.margin + Math.floor(rangeX * position.x / 1000) : caption?.x ?? 0
  const y = position && caption ? caption.margin + Math.floor(rangeY * position.y / 1000) : caption?.y ?? 0

  function start(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || drag.current) return
    const badge = event.currentTarget.getBoundingClientRect()
    drag.current = { pointerId: event.pointerId, originX: event.clientX, originY: event.clientY,
      grabX: event.clientX - badge.left, grabY: event.clientY - badge.top }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function translate(event: PointerEvent<HTMLButtonElement>) {
    const bounds = frame.current?.getBoundingClientRect()
    const gesture = drag.current
    if (!caption || !bounds?.width || !bounds.height || gesture?.pointerId !== event.pointerId) return null
    const offsetX = (event.clientX - bounds.left - gesture.grabX) * width / bounds.width - caption.margin
    const offsetY = (event.clientY - bounds.top - gesture.grabY) * height / bounds.height - caption.margin
    return { x: limit(rangeX > 0 ? offsetX * 1000 / rangeX : 0), y: limit(rangeY > 0 ? offsetY * 1000 / rangeY : 0) }
  }

  function stop(event: PointerEvent<HTMLButtonElement>, commit: boolean) {
    const gesture = drag.current
    if (gesture?.pointerId !== event.pointerId) return
    const changed = event.clientX !== gesture.originX || event.clientY !== gesture.originY
    const final = commit && changed ? translate(event) : null
    drag.current = null
    setMoving(null)
    if (final) onMove?.(final)
  }

  function moveWithKeys(event: KeyboardEvent<HTMLButtonElement>) {
    if (!caption || !onMove) return
    const step = event.shiftKey ? 100 : 20
    const dx = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0
    const dy = event.key === 'ArrowUp' ? -step : event.key === 'ArrowDown' ? step : 0
    if (!dx && !dy) return
    event.preventDefault()
    const previous = point ?? {
      x: rangeX > 0 ? (x - caption.margin) * 1000 / rangeX : 0,
      y: rangeY > 0 ? (y - caption.margin) * 1000 / rangeY : 0,
    }
    onMove({ x: limit(previous.x + dx), y: limit(previous.y + dy) })
  }

  const badgeStyle = caption ? {
    left: `${x * 100 / width}%`, top: `${y * 100 / height}%`,
    width: `${caption.width * 100 / width}%`, height: `${caption.height * 100 / height}%`,
  } : undefined

  return (
    <div className="ff-editor-photo-frame" ref={frame} style={{ '--ff-photo-ratio': width / height } as CSSProperties}>
      <img src={draft.url} alt="Edit preview" draggable={false} />
      {caption && (onMove ? (
        <button className="ff-editor-photo-badge" type="button" style={badgeStyle} aria-label="Move on-photo caption"
          title="Drag or use the arrow keys" onPointerDown={start}
          onPointerMove={(event) => { const target = translate(event); if (target) setMoving(target) }}
          onPointerUp={(event) => stop(event, true)} onPointerCancel={(event) => stop(event, false)}
          onLostPointerCapture={(event) => stop(event, false)} onKeyDown={moveWithKeys}>
          <img src={caption.url} alt="" draggable={false} />
        </button>
      ) : <span className="ff-editor-photo-badge" style={badgeStyle}><img src={caption.url} alt="" draggable={false} /></span>)}
    </div>
  )
}
