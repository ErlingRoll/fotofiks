import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { LuLoaderCircle, LuSparkles, LuX } from 'react-icons/lu'
import type { EditorDraft } from './editorHistory'
import { readResponse } from './media'
import type { ProjectItem } from './projectMedia'
import { emptyPhotoOverlay } from './PhotoOverlayControls'
import './navi.css'

type Edit = Partial<Pick<ProjectItem, 'title' | 'caption' | 'style' | 'overlay' | 'adjustments'>>
interface Plan {
  revision: string
  order: string[]
  coverItemId: string | null
  changes: Record<string, Edit>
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
  const controls = settings && (Object.keys(settings) as (keyof typeof settings)[])
    .filter(key => key !== 'preset' && settings[key] !== original.adjustments?.[key])
    .map(key => key + ' ' + (typeof settings[key] === 'boolean' ? (settings[key] ? 'on' : 'off') : settings[key]))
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

const projectIdeas = [
  ['Tell a story', 'Sequence these moments into a story, choose a cover and write short titles.'],
  ['Unify the look', 'Give the entire album a consistent, warm film look.'],
  ['Write captions', 'Write a brief, natural caption for each moment.'],
]
const itemIdeas = [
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
  const [includePreview, setIncludePreview] = useState(false)
  const [busy, setBusy] = useState<'asking' | 'saving' | null>(null)
  const [error, setError] = useState('')
  const [plan, setPlan] = useState<(Plan & { message: string }) | null>(null)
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

  async function ask() {
    if (busy || !prompt.trim()) return
    const controller = new AbortController()
    request.current = controller
    setBusy('asking')
    setError('')
    try {
      const scope = single ? { itemId: target.item.id, draft: editorDraft(target) }
        : { items, coverItemId: target.coverItemId }
      const result = await post<Plan & { message: string }>(url,
        { ...scope, prompt, includePreview }, controller.signal)
      setPlan(result)
      setIncludePreview(false)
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
        adjustments: adjustments ?? draft.adjustments, text: { ...draft.text, ...text },
        overlay: overlay === undefined ? draft.overlay : overlay ?? emptyPhotoOverlay,
      })
      close()
      return
    }
    setBusy('saving')
    setError('')
    try {
      const result = await post<AlbumResult>(url + '/apply', action)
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
          <h2 id={titleId}>{single ? 'Create with Navi' : 'Plan with Navi'}</h2>
          <p className="truncate">{single ? target.item.name : target.projectName + ' · ' + (items.length === 1 ? '1 item' : 'All ' + items.length + ' items')}</p>
        </div>
        <button type="button" className="icon-button" aria-label="Close Navi" onClick={close} disabled={busy === 'saving'}>
          <LuX size={20} aria-hidden="true" />
        </button>
      </header>
      <div className="navi-content">
        {undo ? <p role="status">Project saved. You can undo this plan until you close this window.</p> : plan ? (
          <>
            {plan.message && <p role="status" className="navi-message">{plan.message}</p>}
            {changed && (
              <>
                {!single && <h3>Proposed album order{!plan.coverItemId && ' · No cover'}</h3>}
                <ol>
                  {plan.order.map((id, i) => {
                    const item = byId.get(id)!
                    return <li key={id}>
                      {!single && <img src={item.thumbnailUrl ?? undefined} loading="lazy" alt="" />}
                      <div>
                        {!single && <h4>{i + 1}. {item.name} {id === plan.coverItemId && <span>Cover</span>}</h4>}
                        {plan.changes[id] && <Details edit={plan.changes[id]} original={single ? editorDraft(target) : item} />}
                      </div>
                    </li>
                  })}
                </ol>
                <p className="navi-hint">{single ? 'Try this in the editor. You can undo it before saving.'
                  : 'Applying saves the changes to project copies. Originals stay untouched.'}</p>
              </>
            )}
          </>
        ) : (
          <>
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
              <label className="navi-share">
                <input type="checkbox" checked={includePreview} disabled={!!busy || items.length > 100}
                  onChange={event => setIncludePreview(event.target.checked)} />
                {single ? video ? 'Include a video still' : 'Include a photo preview'
                  : items.length > 100 ? 'Preview sheets support up to 100 items' : 'Include a numbered sheet of previews'}
              </label>
              <p className="navi-hint">Navi’s saved chat receives your request, {single
                ? 'filename, draft text and settings' : 'project filenames, text, order, cover and settings'}.
                {busy ? ' Closing stops waiting. Navi may still reply.' : ' Previews are optional.'}</p>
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
    </dialog>
  )
}
