import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuLoaderCircle, LuSlidersHorizontal, LuSparkles, LuX } from 'react-icons/lu'
import type { EditorDraft } from './editorHistory'
import { readResponse } from './media'
import type { ProjectItem } from './projectMedia'
import { emptyPhotoOverlay } from './PhotoOverlayControls'
import TripCaptions from './TripCaptions'
import NaviStyle, { type Style } from './NaviStyle'
import './navi.css'

type Edit = Partial<Pick<ProjectItem, 'title' | 'caption' | 'style' | 'overlay' | 'adjustments'>>
interface Plan {
  revision: string
  order: string[]
  coverItemId: string | null
  changes: Record<string, Edit>
}
interface Suggestion extends Plan {
  message: string
  review?: string
  reviewStatus?: 'refined' | 'confirmed' | 'unavailable'
  comparisons?: Record<string, [string, string]>
}
interface AlbumResult {
  items: ProjectItem[]
  coverItemId: string | null
  undo: Plan
}
type Target = {
  item: ProjectItem
  draft: EditorDraft
  onEdit: (draft: EditorDraft) => void
} | {
  items: ProjectItem[]
  projectName: string
  coverItemId: string | null
  onApplied: (result: AlbumResult) => void
}

async function post<T>(url: string, data: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data), signal,
  })
  return readResponse(response, 'Could not reach Fotofiks. Check the connection and try again.')
}

function editorDraft({ draft, item }: Extract<Target, { item: ProjectItem }>) {
  return {
    ...draft.text, adjustments: draft.adjustments,
    overlay: item.kind === 'image' ? draft.overlay : null,
  }
}

function Details({ edit, original }: { edit: Edit; original: Edit }) {
  const settings = edit.adjustments
  const controls = settings && (Object.keys({ ...original.adjustments, ...settings }) as (keyof typeof settings)[])
    .filter(key => key !== 'preset' && settings[key] !== original.adjustments?.[key])
    .map(key => key + ' ' + (typeof settings[key] === 'boolean' ? (settings[key] ? 'on' : 'off') : settings[key] ?? 'default'))
  const overlay = edit.overlay
  return (
    <>
      {edit.title !== undefined && <p><strong>Title</strong> {edit.title || 'Remove title'}</p>}
      {edit.caption !== undefined && <p><strong>Caption</strong> {edit.caption || 'Remove caption'}</p>}
      {edit.style && <p><strong>Text style</strong> {edit.style}</p>}
      {!!controls?.length && <p><strong>Look</strong> {controls.join(' · ')}</p>}
      {overlay !== undefined && <p><strong>On photo</strong> {overlay
        ? [overlay.text, overlay.icon !== 'none' && overlay.icon, overlay.appearance, overlay.size,
          overlay.point ? 'custom position' : overlay.position].filter(Boolean).join(' · ')
        : 'Remove overlay'}</p>}
    </>
  )
}

function Comparison({ images }: { images: [string, string] }) {
  return (
    <div className="navi-comparison">
      {images.map((image, index) => <figure key={index}>
        <img src={image} alt="" />
        <figcaption>{index ? 'Proposed' : 'Before'}</figcaption>
      </figure>)}
    </div>
  )
}

const projectIdeas = [
  ['Tell a story', 'Sequence these moments into a story, choose a cover and write short titles.'],
  ['Unify the look', 'Give the entire album a consistent, warm film look.'],
  ['Write captions', 'Write a brief, natural caption for each moment.'],
]
const itemIdeas = [
  ['Review my edit', 'Review this edit for exposure, color, sharpness and composition. Refine it only where helpful.'],
  ['Soft film', 'Give this a soft film look with gentle colors and lifted shadows.'],
  ['Write a caption', 'Write a short title and a personal caption in a playful style.'],
]

export default function Navi({ target, disabled }: { target: Target; disabled?: boolean }) {
  const [open, setOpen] = useState(false)
  const single = 'item' in target
  return (
    <>
      <button className={single ? 'navi-launch' : 'button button-secondary navi-launch'} disabled={disabled}
        type="button" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <LuSparkles size={16} aria-hidden="true" /> {single ? 'Navi' : 'Plan with Navi'}
      </button>
      {open && createPortal(<NaviDialog target={target} close={() => setOpen(false)} />, document.body)}
    </>
  )
}

function NaviDialog({ target, close }: { target: Target; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const request = useRef<AbortController | null>(null)
  const titleId = useId()
  const [prompt, setPrompt] = useState('')
  const [attachment, setAttachment] = useState<File>()
  const [includePreview, setIncludePreview] = useState(() => 'item' in target || target.items.length <= 100)
  const [style, setStyle] = useState<Style | null>(null)
  const [trip, setTrip] = useState<AbortController | null>(null)
  const [editingStyle, setEditingStyle] = useState(false)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<'asking' | 'saving' | null>(null)
  const [error, setError] = useState('')
  const [plan, setPlan] = useState<Suggestion | null>(null)
  const [undo, setUndo] = useState<Plan | null>(null)
  const single = 'item' in target
  const items = single ? [target.item] : target.items
  const url = '/api/projects/' + items[0].projectId + '/navi'
  const byId = new Map(items.map(item => [item.id, item]))
  const video = single && target.item.kind === 'video'
  const ideas = single ? video ? itemIdeas : [...itemIdeas,
    ['Make a postcard', 'Make a warm vintage postcard with a short greeting on the photo.']] : projectIdeas
  const changed = plan && (Object.keys(plan.changes).length > 0 || (!single &&
    (plan.coverItemId !== target.coverItemId || plan.order.some((id, i) => items[i].id !== id))))

  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    field.current?.focus()
    return () => {
      request.current?.abort()
      dialog.close()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetch(url + '/style', { signal: controller.signal })
      .then(response => readResponse<Style>(response, 'Could not load your style.'))
      .then(setStyle)
      .catch(() => { if (!controller.signal.aborted) setError('Could not load your style. Reopen Navi to retry.') })
    return () => controller.abort()
  }, [url])

  async function saveLabels(revision: string, labels: Record<string, string>) {
    if (single || busy) return
    setBusy('saving')
    try {
      const changes = Object.fromEntries(Object.entries(labels).map(([id, caption]) => [id, { caption }]))
      const result = await post<AlbumResult>(url + '/apply', {
        revision, changes, order: items.map(item => item.id), coverItemId: target.coverItemId,
      })
      target.onApplied(result)
      setTrip(null)
      setUndo(result.undo)
    } finally {
      setBusy(null)
    }
  }

  async function reject() {
    if (!plan || busy) return
    setBusy('saving')
    setError('')
    try {
      await post(url + '/reject', { changes: plan.changes })
      setPlan(null)
      setNotice('Navi will use this as an example of a look to avoid.')
      const response = await fetch(url + '/style')
      setStyle(await readResponse<Style>(response, 'Could not refresh your style.'))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save your feedback.')
    } finally {
      setBusy(null)
    }
  }

  async function ask() {
    if (busy || !prompt.trim()) return
    const controller = new AbortController()
    request.current = controller
    setBusy('asking')
    setNotice('')
    setError('')
    try {
      const scope = single ? { itemId: target.item.id, draft: editorDraft(target) }
        : { items, coverItemId: target.coverItemId }
      let file
      if (attachment) {
        if (attachment.size > 64000) throw new Error('Choose a shorter UTF-8 file.')
        try {
          const text = new TextDecoder('utf-8', { fatal: true }).decode(await attachment.arrayBuffer())
          file = { name: attachment.name, text }
        } catch {
          throw new Error('Choose a readable UTF-8 file.')
        }
      }
      const result = await post<Suggestion>(url,
        { ...scope, prompt, includePreview, file }, controller.signal)
      setPlan(result)
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Could not reach Navi.')
    } finally {
      setBusy(null)
    }
  }

  async function apply() {
    const action = undo ?? plan
    if (!action || busy) return
    if (single) {
      const { adjustments, overlay, ...text } = action.changes[target.item.id]
      const draft = target.draft
      target.onEdit({
        naviSuggestion: adjustments ?? draft.adjustments,
        adjustments: adjustments ?? draft.adjustments, text: { ...draft.text, ...text },
        overlay: overlay === undefined ? draft.overlay : overlay ?? emptyPhotoOverlay,
      })
      close()
      return
    }
    setBusy('saving')
    setError('')
    try {
      const result = await post<AlbumResult>(url + '/apply', undo ?? {
        revision: action.revision, order: action.order, coverItemId: action.coverItemId, changes: action.changes,
      })
      target.onApplied(result)
      if (undo) close()
      else setUndo(result.undo)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the album.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <dialog ref={ref} className="navi-dialog" aria-labelledby={titleId}
      onKeyDown={event => event.stopPropagation()}
      onCancel={event => {
        event.preventDefault()
        event.stopPropagation()
        if (busy !== 'saving') close()
      }}>
      <header>
        <span className="navi-icon"><LuSparkles size={20} aria-hidden="true" /></span>
        <div className="min-w-0 flex-1">
          <h2 id={titleId}>{trip ? 'Trip captions' : editingStyle ? 'Style & art direction' : single ? 'Create with Navi' : 'Plan with Navi'}</h2>
          <p className="truncate">{single ? target.item.name : target.projectName + ' · ' + (items.length === 1 ? '1 item' : 'All ' + items.length + ' items')}</p>
        </div>
        <button type="button" className="icon-button" aria-label="Close Navi" onClick={close} disabled={busy === 'saving'}>
          <LuX size={20} aria-hidden="true" />
        </button>
      </header>
      {trip && !single ? <TripCaptions url={url + '/trip'} items={items} cover={target.coverItemId} signal={trip.signal}
        saving={busy === 'saving'} onSave={saveLabels} onBack={() => { trip.abort(); setTrip(null) }} />
      : editingStyle && style ? (
        <NaviStyle url={url} style={style} onBack={() => setEditingStyle(false)} onSaved={updated => {
          setStyle(updated)
          setEditingStyle(false)
          setNotice('Style saved.')
        }} />
      ) : <>
      <div className="navi-content">
        {undo ? <p role="status">Project saved. You can undo this plan until you close this window.</p> : plan ? (
          <>
            {plan.message && <p role="status" className="navi-message">{plan.message}</p>}
            {plan.review && <section className="navi-review" aria-label="Navi’s self-review">
              <h3><LuSparkles size={15} aria-hidden="true" />
                {plan.reviewStatus === 'refined' ? 'Refined after review' : 'Reviewed by Navi'}</h3>
              <p>{plan.review}</p>
            </section>}
            {plan.reviewStatus === 'unavailable' && <p className="navi-error" role="alert">
              Visual review was unavailable. This is Navi’s first suggestion.
            </p>}
            {changed && (
              <>
                {!single && <h3>Proposed album order{!plan.coverItemId && ' · No cover'}</h3>}
                <ol>
                  {plan.order.map((id, i) => {
                    const item = byId.get(id)!
                    const comparison = plan.comparisons?.[id]
                    return <li key={id}>
                      {!single && !comparison && <img src={item.thumbnailUrl ?? undefined} loading="lazy" alt="" />}
                      <div className="min-w-0 flex-1">
                        {!single && <h4>{i + 1}. {item.name} {id === plan.coverItemId && <span>Cover</span>}</h4>}
                        {comparison && <Comparison images={comparison} />}
                        {plan.changes[id] && <Details edit={plan.changes[id]} original={single ? editorDraft(target) : item} />}
                      </div>
                    </li>
                  })}
                </ol>
                {style?.learning && !!Object.keys(plan.changes).length &&
                  <button type="button" className="navi-dislike" onClick={reject} disabled={!!busy}>
                    Not my style
                  </button>}
                <p className="navi-hint">{single ? 'Try this in the editor. You can undo it before saving.'
                  : 'Applying saves the changes to project copies. Originals stay untouched.'}</p>
              </>
            )}
          </>
        ) : (
          <>
            <button className="navi-profile" type="button" disabled={!!busy || !style} onClick={() => setEditingStyle(true)}>
              <LuSlidersHorizontal size={16} aria-hidden="true" />
              Style &amp; art direction
              <span>{style?.learning ? style.lessons.length ? style.lessons.length + ' learned' : 'Learning on'
                : style ? 'Paused' : 'Loading…'}</span>
            </button>
            {!single && items.some(item => item.kind === 'image') &&
              <button className="navi-profile" type="button" disabled={!!busy} onClick={() => {
                const control = new AbortController()
                request.current = control
                setTrip(control)
              }}>Trip captions <span>Match location history</span></button>}
            {notice && <p role="status" className="navi-hint">{notice}</p>}
            {!single && <p className="navi-hint">Plans keep all items. Use Select with Navi under Project media to add or remove photos.</p>}
            <label>What would you like to create?
              <textarea ref={field} className="field" rows={4} maxLength={2000} disabled={!!busy}
                value={prompt} onChange={event => setPrompt(event.target.value)}
                placeholder={single ? 'Try a cinematic look with a quiet caption…' : 'Turn our trip into a story, from first light to dusk…'} />
            </label>
            <div className="navi-ideas">
              {ideas.map(([label, idea]) => <button key={label} type="button" disabled={!!busy}
                onClick={() => { setPrompt(idea); field.current?.focus() }}>{label}</button>)}
            </div>
            <div>
              <label className="navi-brief">
                <input type="file" className="sr-only" disabled={!!busy} accept=".txt,.md,.csv,.tsv,.json,.jsonl,.yaml,.yml"
                  onChange={event => { setAttachment(event.target.files?.[0]); event.target.value = '' }} />
                {attachment ? 'Replace brief' : 'Attach a brief'}
              </label>
              {attachment && <button className="navi-dislike ml-2 max-w-full truncate" type="button" disabled={!!busy}
                onClick={() => setAttachment(undefined)}>Remove {attachment.name}</button>}
              <p className="navi-hint">Optional UTF-8 file · TXT, Markdown, CSV, TSV, JSON, JSONL or YAML</p>
            </div>
            <div>
              <label className="navi-share">
                <input type="checkbox" checked={includePreview} disabled={!!busy || items.length > 100}
                  onChange={event => setIncludePreview(event.target.checked)} />
                {single ? video ? 'Include a video still' : 'Include a photo preview'
                  : items.length > 100 ? 'Preview sheets support up to 100 items' : 'Include a numbered sheet of previews'}
              </label>
              <p className="navi-hint">This project’s Navi chat receives your request, style, filenames, text, settings and any attached brief.
                {includePreview ? ' With previews, Navi can compare her edits in a second message.'
                  : ' No images or visual review.'}
                {busy && ' Closing stops waiting. Navi may still reply.'}</p>
            </div>
          </>
        )}
        {error && <p className="navi-error" role="alert">{error}</p>}
      </div>
      <footer>
        {undo ? <>
          <button type="button" className="button button-secondary" disabled={!!busy} onClick={apply}>Undo plan</button>
          <button type="button" className="button button-primary" disabled={!!busy} onClick={close}>Done</button>
        </> : plan ? <>
          <button type="button" className="button button-secondary" disabled={!!busy} onClick={() => {
            setPlan(null)
            setError('')
          }}>Revise request</button>
          {changed && <button type="button" className="button button-primary" disabled={!!busy} onClick={apply}>
            {busy ? 'Saving…' : single ? 'Apply to draft' : 'Apply to project'}
          </button>}
        </> : <>
          <button type="button" className="button button-secondary" onClick={close}>{busy ? 'Stop waiting' : 'Cancel'}</button>
          <button type="button" className="button button-primary" disabled={!!busy || !prompt.trim()} onClick={ask}>
            {busy && <LuLoaderCircle aria-hidden="true" className="animate-spin" />}
            {busy ? 'Asking Navi…' : 'Ask Navi'}
          </button>
        </>}
      </footer>
      </>}
    </dialog>
  )
}
