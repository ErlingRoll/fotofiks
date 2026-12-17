import { useLayoutEffect, useRef, useState, type DragEvent } from 'react'
import { LuClapperboard, LuGripVertical, LuImage } from 'react-icons/lu'
import { formatType } from './media'
import type { ProjectItem } from './projectMedia'
import './projectOrder.css'

function insertionPoint(event: DragEvent<HTMLButtonElement>, index: number) {
  const { top, height } = event.currentTarget.getBoundingClientRect()
  return event.clientY < top + height / 2 ? index : index + 1
}

export function ProjectRows({ items, selectedId, coverId, visible, disabled, canMove, onSelect, onMove }: {
  items: ProjectItem[]
  selectedId?: string
  coverId: string | null
  visible: boolean
  disabled: boolean
  canMove: boolean
  onSelect: (id: string) => void
  onMove: (from: number, to: number) => void
}) {
  const selected = useRef<HTMLButtonElement>(null)
  const [from, setFrom] = useState<number | null>(null)
  const [insert, setInsert] = useState<number | null>(null)
  const draggable = canMove && items.length > 1
  const selectedIndex = items.findIndex(({ id }) => id === selectedId)

  useLayoutEffect(() => {
    // Scroll only the list. On phones the preview and controls share the page.
    const row = selected.current
    const list = row?.parentElement
    if (!visible || !row || !list) return
    const bounds = list.getBoundingClientRect()
    const { top, bottom } = row.getBoundingClientRect()
    const viewportTop = Math.max(0, bounds.top)
    const viewportBottom = Math.min(window.innerHeight, bounds.bottom)
    const inView = viewportBottom - viewportTop >= row.offsetHeight + 10
    const start = inView ? viewportTop : bounds.top
    const end = inView ? viewportBottom : bounds.bottom
    if (top < start) list.scrollTop += top - start - 5
    else if (bottom > end) list.scrollTop += bottom - end + 5
  }, [selectedId, selectedIndex, visible])

  function endDrag() {
    setFrom(null)
    setInsert(null)
  }

  const showLine = from !== null && insert !== from && insert !== from + 1
  return items.map((item, index) => {
    const current = index === selectedIndex
    const cover = item.id === coverId
    const name = item.title || item.name
    return (
      <button key={item.id} type="button" title={name} ref={current ? selected : null}
        className={`library-entry project-entry ${current ? 'is-selected' : ''}`}
        aria-current={current || undefined} disabled={disabled} onClick={() => onSelect(item.id)}
        draggable={draggable} data-dragging={from === index || undefined}
        data-insert={showLine && insert === index ? 'before'
          : showLine && insert === items.length && index === items.length - 1 ? 'after' : undefined}
        onDragStart={(event) => {
          if (!draggable) return
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('application/x-fotofix-project-item', item.id)
          setFrom(index)
        }}
        onDragOver={(event) => {
          if (from === null || !draggable) return
          event.preventDefault()
          event.dataTransfer.dropEffect = 'move'
          setInsert(insertionPoint(event, index))
        }}
        onDragLeave={(event) => {
          if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setInsert(null)
        }}
        onDragEnd={endDrag}
        onDrop={(event) => {
          if (from === null || !draggable) return
          event.preventDefault()
          const slot = insertionPoint(event, index)
          endDrag()
          if (event.dataTransfer.getData('application/x-fotofix-project-item') !== items[from]?.id) return
          onMove(from, slot > from ? slot - 1 : slot)
        }}>
        <span className="project-rank" title={draggable ? 'Drag to reorder' : undefined}>
          <span aria-hidden="true">{index + 1}</span>
          {draggable && <LuGripVertical size={15} aria-hidden="true" />}
        </span>
        <span className="thumbnail">
          {item.thumbnailUrl ? <img src={item.thumbnailUrl} draggable={false} alt="" loading="lazy" decoding="async" />
            : item.kind === 'video' ? <LuClapperboard size={19} aria-hidden="true" /> : <LuImage size={19} aria-hidden="true" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-semibold">{name}</span>
          <span className="project-meta">
            <span>{item.kind === 'video' ? 'Video' : 'Photo'} · </span>{formatType(item.extension)}
            {cover && <strong>Cover</strong>}
          </span>
        </span>
        <span className="sr-only">Position {index + 1} of {items.length}</span>
      </button>
    )
  })
}

export function AlbumPosition({ position, count, disabled, onMove }: {
  position: number
  count: number
  disabled: boolean
  onMove: (index: number) => void
}) {
  const [value, setValue] = useState(String(position))
  return (
    <form className="project-position" onSubmit={(event) => {
      event.preventDefault()
      if (!disabled) onMove(Number(value) - 1)
      setValue(String(position))
    }} onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) setValue(String(position))
    }} onKeyDown={(event) => {
      if (event.key === 'Escape') setValue(String(position))
    }}>
      <input className="field" aria-label="Album position" title="Type a position and press Enter to move"
        type="number" inputMode="numeric" min={1} max={count} required value={value}
        disabled={disabled || count < 2} onFocus={(event) => event.currentTarget.select()}
        onChange={(event) => setValue(event.currentTarget.value)} />
      {value === String(position) ? <span>of {count}</span>
        : <button type="submit" className="library-action" disabled={disabled}
            onMouseDown={(event) => event.preventDefault()}>Move</button>}
    </form>
  )
}
