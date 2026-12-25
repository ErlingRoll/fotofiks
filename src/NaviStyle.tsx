import { useState } from 'react'
import { readResponse } from './media'

export interface Style {
  notes: string
  direction: string
  learning: boolean
  lessons: string[]
  albumLook: string | null
}

export default function NaviStyle({ url, style, onBack, onSaved }: {
  url: string
  style: Style
  onBack: () => void
  onSaved: (style: Style) => void
}) {
  const [notes, setNotes] = useState(style.notes)
  const [direction, setDirection] = useState(style.direction)
  const [learning, setLearning] = useState(style.learning)
  const [forget, setForget] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save() {
    setBusy(true)
    try {
      const response = await fetch(url + '/style', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes, direction, learning, forget }),
      })
      onSaved(await readResponse<Style>(response, 'Could not save your style.'))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save your style.')
      setBusy(false)
    }
  }

  return (
    <>
      <div className="navi-content">
        <label>My style across projects
          <textarea className="field" rows={2} maxLength={400} value={notes} disabled={busy}
            placeholder="Natural skin tones, gentle contrast, short captions…"
            onChange={event => setNotes(event.target.value)} />
        </label>
        <label>Art direction for this project
          <textarea className="field" rows={2} maxLength={400} value={direction} disabled={busy}
            placeholder="Cool coastal blues, warm faces, a quiet ending…"
            onChange={event => setDirection(event.target.value)} />
        </label>
        {learning && style.albumLook && <p className="navi-hint">Project reference · {style.albumLook}</p>}
        <div>
          <label className="navi-share">
            <input type="checkbox" checked={learning} disabled={busy} onChange={event => setLearning(event.target.checked)} />
            Learn from my choices
          </label>
          <p className="navi-hint">Fotofiks keeps the last 12 choices in this library. Navi sees your notes and,
            when learning is on, recent saved edits, corrections and rejections. Pausing also stops recording.</p>
        </div>
        {!!style.lessons.length && <>
          <details className="navi-lessons">
            <summary>Recent choices ({style.lessons.length})</summary>
            {style.lessons.map((lesson, i) => <p key={i}>{lesson}</p>)}
          </details>
          <label className="navi-share">
            <input type="checkbox" checked={forget} disabled={busy} onChange={event => setForget(event.target.checked)} />
            Clear local choice history when I save
          </label>
        </>}
        {error && <p role="alert" className="navi-error">{error}</p>}
      </div>
      <footer>
        <button className="button button-secondary" type="button" disabled={busy} onClick={onBack}>Back</button>
        <button className="button button-primary" type="button" disabled={busy} onClick={save}>Save style</button>
      </footer>
    </>
  )
}
