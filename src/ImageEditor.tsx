import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import {
  LuFlipHorizontal2 as FlipHorizontal, LuRotateCcw as RotateLeft, LuRotateCw as RotateRight,
  LuPencil as Pencil, LuSlidersHorizontal as Sliders, LuSticker as Sticker, LuType as Type, LuX as Close,
  LuRedo2 as Redo, LuUndo2 as Undo,
} from 'react-icons/lu'
import { recordEdit, startHistory, stepHistory, type AlbumText, type EditorDraft } from './editorHistory'
import { previewPhotoLayers, previewProjectItem, updateProjectItem, type PhotoDraft, type PhotoOverlay, type ProjectItem } from './projectMedia'
import type { ImageAdjustments, Project } from './projects'
import DevelopControls from './DevelopControls'
import Navi from './Navi'
import PhotoDraftPreview from './PhotoDraftPreview'
import PhotoOverlayControls, { emptyPhotoOverlay } from './PhotoOverlayControls'
import './editor.css'

const defaults: ImageAdjustments = {
  brightness: 0, contrast: 0, saturation: 0, warmth: 0, rotation: 0, flip: false, crop: 'original', preset: 'original',
}

const sliders = [
  ['brightness', 'Brightness'], ['contrast', 'Contrast'], ['saturation', 'Saturation'], ['warmth', 'Warmth'],
] as const

type ColorAdjustments = Pick<ImageAdjustments, (typeof sliders)[number][0]>
const looks: ReadonlyArray<{
  preset: Exclude<ImageAdjustments['preset'], 'custom'>
  label: string
  values: ColorAdjustments
}> = [
  { preset: 'original', label: 'Original', values: { brightness: 0, contrast: 0, saturation: 0, warmth: 0 } },
  { preset: 'clean', label: 'Polish', values: { brightness: 8, contrast: 13, saturation: 7, warmth: 3 } },
  { preset: 'golden', label: 'Golden hour', values: { brightness: 5, contrast: 8, saturation: 12, warmth: 26 } },
  { preset: 'film', label: 'Soft film', values: { brightness: 10, contrast: -15, saturation: -18, warmth: -9 } },
  { preset: 'noir', label: 'Black & white', values: { brightness: 3, contrast: 23, saturation: -100, warmth: 0 } },
  { preset: 'vivid', label: 'Vivid', values: { brightness: 3, contrast: 17, saturation: 29, warmth: 4 } },
]

const styles = [['classic', 'Classic'], ['playful', 'Playful'], ['artsy', 'Artsy']] as const

export function ProjectItemEditor({ project, item, onClose, onSaved, saveBlocked, onSavingChange, children }: {
  project: Project
  item: ProjectItem
  onClose: () => void
  onSaved: (item: ProjectItem) => void
  saveBlocked: boolean
  onSavingChange?: (saving: boolean) => void
  children?: ReactNode
}) {
  const titleId = useId()
  const video = item.kind === 'video'
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const savingRef = useRef(false)
  const [history, setHistory] = useState(() => startHistory({
    adjustments: { ...defaults, ...item.adjustments },
    text: { title: item.title, caption: item.caption, style: item.style },
    overlay: item.overlay ?? emptyPhotoOverlay,
  }))
  const { adjustments, text, overlay } = history.draft
  const editGroup = useRef<string | undefined>(undefined)
  const [before, setBefore] = useState(false)
  const displayedText = before ? item : text
  const [panel, setPanel] = useState<'adjust' | 'text' | 'overlay'>('adjust')
  const [playingSaved, setPlayingSaved] = useState(video)
  const [playbackFailed, setPlaybackFailed] = useState(false)
  const [preview, setPreview] = useState<{
    url: string; photo?: PhotoDraft; adjustments: ImageAdjustments; overlay: PhotoOverlay | null
  } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [previewError, setPreviewError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [saving, setSaving] = useState(false)
  const looksChanged = sliders.some(([key]) => adjustments[key] !== (item.adjustments?.[key] ?? defaults[key]))
  const needsPreview = !video || !playingSaved || looksChanged
  const { text: onPhotoText, icon, size, position, appearance } = overlay
  // Free placement only moves the already-rendered caption layer, so it needs no new request.
  const draftOverlay = useMemo<PhotoOverlay | null>(() =>
    !video && (onPhotoText.trim() || icon !== 'none') ? { text: onPhotoText, icon, size, position, appearance } : null,
  [video, onPhotoText, icon, size, position, appearance])
  const previewMatchesDraft = preview?.adjustments === adjustments && preview.overlay === draftOverlay
  const waitingOnPreview = needsPreview && !previewMatchesDraft && !previewError
  const readyToSave = !saveBlocked && ((video && !looksChanged) || (previewMatchesDraft && !previewError))

  useEffect(() => {
    if (!video) {
      heading.current?.focus()
      return
    }
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [video])

  useEffect(() => {
    if (!needsPreview) return
    const controller = new AbortController()
    setPreviewError('')
    const timeout = window.setTimeout(async () => {
      try {
        if (video) {
          const blob = await previewProjectItem(project.id, item.id, adjustments, null, controller.signal)
          if (!controller.signal.aborted) setPreview({ url: URL.createObjectURL(blob), adjustments, overlay: null })
        } else {
          const photo = await previewPhotoLayers(project.id, item.id, adjustments, draftOverlay, controller.signal)
          if (!controller.signal.aborted) setPreview({ url: photo.url, photo, adjustments, overlay: draftOverlay })
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setPreviewError(error instanceof Error ? error.message : 'Could not update the preview.')
        }
      }
    }, video ? 320 : 180)
    return () => {
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [adjustments, attempt, item.id, needsPreview, project.id, video, draftOverlay])

  const previewUrl = preview?.url
  useEffect(() => {
    return () => { if (previewUrl?.startsWith('blob:')) URL.revokeObjectURL(previewUrl) }
  }, [previewUrl])

  function showDraft(next: typeof history) {
    setBefore(false)
    if (video && next.draft.adjustments !== adjustments) setPlayingSaved(false)
    setSaveError('')
    setHistory(next)
  }

  function edit(change: Partial<EditorDraft>, group?: string) {
    const grouped = group !== undefined && group === editGroup.current
    const next = recordEdit(history, { ...history.draft, ...change }, grouped)
    if (next !== history) editGroup.current = next.past.length < history.past.length ? undefined : group
    showDraft(next)
  }

  function step(direction: 'undo' | 'redo') {
    if (savingRef.current) return
    const next = stepHistory(history, direction)
    if (next === history) return
    editGroup.current = undefined
    showDraft(next)
  }

  function shortcut(event: KeyboardEvent<HTMLFormElement>) {
    if (event.key === 'Tab') endGroup()
    if (event.defaultPrevented || event.altKey || !(event.metaKey || event.ctrlKey)) return
    // Preserve native undo, redo and caret handling while entering captions.
    if (event.target instanceof HTMLTextAreaElement ||
        (event.target instanceof HTMLInputElement && event.target.type === 'text')) return
    const key = event.key.toLowerCase()
    if (key !== 'z' && key !== 'y') return
    event.preventDefault()
    step(key === 'y' || event.shiftKey ? 'redo' : 'undo')
  }

  function endGroup() {
    editGroup.current = undefined
  }

  function applyAdjustments(change: Partial<ImageAdjustments>, group?: string) {
    edit({ adjustments: { ...adjustments, ...change } }, group)
  }

  function rotate(degrees: number) {
    const change = adjustments.flip ? -degrees : degrees
    applyAdjustments({ rotation: (adjustments.rotation + change + 360) % 360 })
  }

  function updateText(change: Partial<AlbumText>) {
    const group = 'title' in change ? 'title' : 'caption' in change ? 'caption' : undefined
    edit({ text: { ...text, ...change } }, group)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (before || savingRef.current || !readyToSave) return
    savingRef.current = true
    setSaving(true)
    onSavingChange?.(true)
    setSaveError('')
    try {
      onSaved(await updateProjectItem(project.id, item.id, {
        ...text, adjustments, naviSuggestion: history.draft.naviSuggestion, ...(video ? {} : { overlay: draftOverlay ? overlay : null }),
      }))
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : 'Could not save this edit.')
    } finally {
      savingRef.current = false
      setSaving(false)
      onSavingChange?.(false)
    }
  }

  const closeButton = (
    <button className="icon-button" type="button" aria-label="Close editor" disabled={saving} onClick={onClose}>
      <Close size={20} aria-hidden="true" />
    </button>
  )
  const tools = (
    <div className="ff-editor-tools">
      <div className="ff-editor-history" role="group" aria-label="Edit history">
        <button type="button" className="icon-button" aria-label="Undo" title="Undo (Ctrl+Z)"
          aria-keyshortcuts="Control+z Meta+z" aria-disabled={!history.past.length || saving} onClick={() => step('undo')}>
          <Undo size={17} aria-hidden="true" />
        </button>
        <button type="button" className="icon-button" aria-label="Redo" title="Redo (Ctrl+Shift+Z or Ctrl+Y)"
          aria-keyshortcuts="Control+Shift+z Meta+Shift+z Control+y" aria-disabled={!history.future.length || saving} onClick={() => step('redo')}>
          <Redo size={17} aria-hidden="true" />
        </button>
      </div>
      {!video && (
        <div className="ff-editor-modes" role="group" aria-label="Compare photo">
          <button type="button" className="ff-editor-link" aria-pressed={before} title="Show last saved version"
            onClick={() => setBefore(true)}>Before</button>
          <button type="button" className="ff-editor-link" aria-pressed={!before} title="Show current edits"
            onClick={() => setBefore(false)}>After</button>
        </div>
      )}
      {closeButton}
    </div>
  )
  const stage = (
    <div className="ff-editor-stage">
      <figure className="ff-editor-figure">
        <div className="ff-editor-preview" aria-busy={waitingOnPreview && !playingSaved && !before}>
          {before ? (
            <img src={item.previewUrl} alt="Last saved version" />
          ) : playingSaved ? (
            !playbackFailed ? (
              <video src={item.previewUrl} poster={item.thumbnailUrl ?? undefined} controls playsInline preload="none" aria-label={item.name}
                onError={() => setPlaybackFailed(true)} />
            ) : <p role="alert">Video playback is unavailable.</p>
          ) : preview?.photo ? (
            <PhotoDraftPreview draft={preview.photo} point={overlay.point}
              onMove={panel === 'overlay' && previewMatchesDraft && !saving ? (point) => {
                edit({ overlay: { ...overlay, point } }, 'move')
              } : undefined} />
          ) : (previewUrl || !video) && (
            <img src={previewUrl ?? item.previewUrl} alt="Edit preview" />
          )}
          {!before && !playingSaved && waitingOnPreview && <p className="ff-editor-status" role="status">Updating preview…</p>}
          {!before && !playingSaved && previewError && (
            <div className="ff-editor-status" role="alert">
              {previewError}{' '}
              <button className="ff-editor-link" type="button"
                onClick={() => setAttempt((current) => current + 1)}>Try again</button>
            </div>
          )}
        </div>
        {(displayedText.title.trim() || displayedText.caption.trim()) && (
          <figcaption className={`ff-editor-caption ff-editor-caption--${displayedText.style}`}>
            {displayedText.title.trim() && <p className="ff-editor-caption-title">{displayedText.title.trim()}</p>}
            {displayedText.caption.trim() && <p>{displayedText.caption.trim()}</p>}
          </figcaption>
        )}
      </figure>
      {video && (
        <div className="ff-editor-modes" role="group" aria-label="Video preview">
          <button type="button" className="ff-editor-link" aria-pressed={playingSaved}
            onClick={() => setPlayingSaved(true)}>Play saved clip</button>
          <button type="button" className="ff-editor-link" aria-pressed={!playingSaved}
            onClick={() => setPlayingSaved(false)}>Look preview</button>
        </div>
      )}
    </div>
  )
  const controls = (
    <fieldset className="ff-editor-controls" disabled={saving}>
      <legend className="ff-editor-sr-only">Editing controls</legend>
      <div className="ff-editor-tabs" role="group" aria-label="Editor panel">
        <button type="button" aria-pressed={panel === 'adjust'} onClick={() => setPanel('adjust')}>
          <Sliders size={16} aria-hidden="true" /> Adjust
        </button>
        <button type="button" aria-pressed={panel === 'text'} onClick={() => setPanel('text')}>
          <Type size={16} aria-hidden="true" /> Text
        </button>
        {!video && (
          <button type="button" aria-pressed={panel === 'overlay'} onClick={() => setPanel('overlay')}>
            <Sticker size={16} aria-hidden="true" /> On photo
          </button>
        )}
        <Navi target={{ item, draft: history.draft, onEdit: edit }} />
      </div>
      {panel === 'adjust' ? (
        <div className="ff-editor-options">
          <section aria-label="Looks">
            <p className="ff-editor-section-title">Looks</p>
            <div className="ff-editor-looks">
              {looks.map(({ preset, label: lookLabel, values }) => (
                <button type="button" key={preset} aria-pressed={adjustments.preset === preset}
                  onClick={() => applyAdjustments({ ...values, preset })}>
                  <span className={`ff-editor-look ff-editor-look--${preset}`} aria-hidden="true" />
                  {lookLabel}
                </button>
              ))}
            </div>
          </section>
          <section className="ff-editor-adjustments" aria-label="Fine tune">
            <p className="ff-editor-section-title">Fine tune</p>
            {sliders.map(([key, sliderLabel]) => (
              <label className="ff-editor-slider" key={key}>
                <span>{sliderLabel}</span>
                <span className="ff-editor-value" aria-hidden="true">{adjustments[key]}</span>
                <input type="range" min="-100" max="100" value={adjustments[key]} aria-label={sliderLabel}
                  onKeyUp={endGroup} onPointerUp={endGroup} onPointerCancel={endGroup}
                  onChange={(event) => applyAdjustments({ [key]: event.currentTarget.valueAsNumber, preset: 'custom' }, key)} />
              </label>
            ))}
          </section>
          {!video && (
            <section className="ff-editor-adjustments" aria-label="Framing">
              <p className="ff-editor-section-title">Framing</p>
              <div className="ff-editor-transforms" role="group" aria-label="Orientation">
                <button type="button" className="button button-secondary" aria-label="Rotate left" title="Rotate left"
                  onClick={() => rotate(-90)}><RotateLeft size={16} aria-hidden="true" /></button>
                <button type="button" className="button button-secondary" aria-label="Rotate right" title="Rotate right"
                  onClick={() => rotate(90)}><RotateRight size={16} aria-hidden="true" /></button>
                <button type="button" className="button button-secondary" aria-pressed={adjustments.flip}
                  onClick={() => applyAdjustments({ flip: !adjustments.flip })}><FlipHorizontal size={16} aria-hidden="true" /> Flip</button>
              </div>
              <label className="ff-editor-field">
                Crop
                <select className="field" value={adjustments.crop}
                  onChange={(event) => applyAdjustments({ crop: event.target.value as ImageAdjustments['crop'] })}>
                  <option value="original">Original framing</option>
                  <option value="square">Square (1:1)</option>
                  <option value="landscape">Landscape (3:2)</option>
                  <option value="portrait">Portrait (4:5)</option>
                </select>
              </label>
            </section>
          )}
          {!video && <DevelopControls settings={adjustments} change={applyAdjustments} end={endGroup} />}
          <button type="button" className="ff-editor-link ff-editor-reset"
            onClick={() => edit({ adjustments: defaults })}>Reset adjustments</button>
        </div>
      ) : panel === 'overlay' ? (
        <PhotoOverlayControls overlay={overlay} onChange={(value) => {
          edit({ overlay: value }, value.text !== overlay.text && value !== emptyPhotoOverlay ? 'overlay-text' : undefined)
        }} />
      ) : (
        <div className="ff-editor-options">
          <label className="ff-editor-field">Title
            <input className="field" value={text.title} maxLength={120} placeholder="Give this moment a name"
              onChange={(event) => updateText({ title: event.currentTarget.value })} />
          </label>
          <label className="ff-editor-field">Caption
            <textarea className="field" rows={4} value={text.caption} maxLength={1000}
              onChange={(event) => updateText({ caption: event.currentTarget.value })} />
          </label>
          <div className="ff-editor-adjustments">
            <p className="ff-editor-section-title">Text style</p>
            <div className="ff-editor-style-options" role="group" aria-label="Text style">
              {styles.map(([style, styleLabel]) => (
                <button type="button" key={style} className={`ff-editor-style ff-editor-style--${style}`}
                  aria-pressed={text.style === style} onClick={() => updateText({ style })}>{styleLabel}</button>
              ))}
            </div>
          </div>
        </div>
      )}
    </fieldset>
  )
  const actions = (
    <footer className="ff-editor-footer">
      {saveError && <p className="ff-editor-save-error" role="alert">{saveError}</p>}
      <button type="button" className="button button-secondary" disabled={saving} onClick={onClose}>Cancel</button>
      {before ? (
        <button key="compare" type="button" className="button button-primary" onClick={() => setBefore(false)}>Show edits</button>
      ) : (
        <button type="submit" className="button button-primary" disabled={!readyToSave || saving}>
          {saving ? 'Saving…' : 'Save changes'}
        </button>
      )}
    </footer>
  )

  if (!video) {
    return (
      <form className="ff-editor-workbench" onSubmit={submit} onPointerDownCapture={endGroup} onKeyDown={(event) => {
        shortcut(event)
        if (event.key === 'Escape' && !event.defaultPrevented && !savingRef.current) {
          event.preventDefault()
          onClose()
        }
      }}>
        <main className="preview" aria-labelledby={titleId}>
          <header className="preview-head">
            <div className="preview-name">
              <Pencil size={17} aria-hidden="true" />
              <h2 id={titleId} ref={heading} tabIndex={-1}>Edit photo</h2>
              <span className="ff-editor-filename truncate" title={item.name}>{item.name}</span>
            </div>
            {tools}
          </header>
          <div className="preview-stage">
            {stage}
            {children}
          </div>
        </main>
        <aside className="inspector" aria-label="Photo editor controls">
          {controls}
          {actions}
        </aside>
      </form>
    )
  }

  return (
    <dialog className="ff-editor" ref={dialog} aria-labelledby={titleId} onCancel={(event) => {
      event.preventDefault()
      if (!savingRef.current) onClose()
    }}>
      <form className="ff-editor-layout" onSubmit={submit} onPointerDownCapture={endGroup} onKeyDown={shortcut}>
        <header className="ff-editor-head">
          <div>
            <h2 id={titleId}>Edit video</h2>
            <p title={`${item.name} · ${project.name}`}>{item.name} <span aria-hidden="true">·</span> {project.name}</p>
          </div>
          {tools}
        </header>
        {stage}
        {controls}
        {actions}
      </form>
    </dialog>
  )
}
