import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  LuFlipHorizontal2 as FlipHorizontal, LuRotateCcw as RotateLeft, LuRotateCw as RotateRight,
  LuPencil as Pencil, LuSlidersHorizontal as Sliders, LuSticker as Sticker, LuType as Type, LuX as Close,
} from 'react-icons/lu'
import { previewPhotoLayers, previewProjectItem, updateProjectItem, type PhotoDraft, type PhotoOverlay, type ProjectItem } from './projectMedia'
import type { ImageAdjustments, Project } from './projects'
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
type AlbumText = Pick<ProjectItem, 'title' | 'caption' | 'style'>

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
  const [adjustments, setAdjustments] = useState(() => ({ ...defaults, ...item.adjustments }))
  const [text, setText] = useState<AlbumText>({ title: item.title, caption: item.caption, style: item.style })
  const [overlay, setOverlay] = useState(item.overlay ?? emptyPhotoOverlay)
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

  function applyAdjustments(change: Partial<ImageAdjustments>) {
    setAdjustments((current) => ({ ...current, ...change }))
    if (video) setPlayingSaved(false)
    setPreviewError('')
    setSaveError('')
  }

  function rotate(degrees: number) {
    const change = adjustments.flip ? -degrees : degrees
    applyAdjustments({ rotation: (adjustments.rotation + change + 360) % 360 })
  }

  function updateText(change: Partial<AlbumText>) {
    setText((current) => ({ ...current, ...change }))
    setSaveError('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingRef.current || !readyToSave) return
    savingRef.current = true
    setSaving(true)
    onSavingChange?.(true)
    setSaveError('')
    try {
      onSaved(await updateProjectItem(project.id, item.id, {
        ...text, adjustments, ...(video ? {} : { overlay: draftOverlay ? overlay : null }),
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
  const stage = (
    <div className="ff-editor-stage">
      <figure className="ff-editor-figure">
        <div className="ff-editor-preview" aria-busy={waitingOnPreview && !playingSaved}>
          {playingSaved ? (
            !playbackFailed ? (
              <video src={item.previewUrl} poster={item.thumbnailUrl ?? undefined} controls playsInline preload="none" aria-label={item.name}
                onError={() => setPlaybackFailed(true)} />
            ) : <p role="alert">Video playback is unavailable.</p>
          ) : preview?.photo ? (
            <PhotoDraftPreview draft={preview.photo} point={overlay.point}
              onMove={panel === 'overlay' && previewMatchesDraft && !saving ? (point) => {
                setOverlay((current) => ({ ...current, point }))
                setSaveError('')
              } : undefined} />
          ) : (previewUrl || !video) && (
            <img src={previewUrl ?? item.previewUrl} alt="Edit preview" />
          )}
          {!playingSaved && waitingOnPreview && <p className="ff-editor-status" role="status">Updating preview…</p>}
          {!playingSaved && previewError && (
            <div className="ff-editor-status" role="alert">
              {previewError}{' '}
              <button className="ff-editor-link" type="button"
                onClick={() => setAttempt((current) => current + 1)}>Try again</button>
            </div>
          )}
        </div>
        {(text.title.trim() || text.caption.trim()) && (
          <figcaption className={`ff-editor-caption ff-editor-caption--${text.style}`}>
            {text.title.trim() && <p className="ff-editor-caption-title">{text.title.trim()}</p>}
            {text.caption.trim() && <p>{text.caption.trim()}</p>}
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
                  onChange={(event) => applyAdjustments({ [key]: event.currentTarget.valueAsNumber, preset: 'custom' })} />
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
          <button type="button" className="ff-editor-link ff-editor-reset"
            onClick={() => applyAdjustments(defaults)}>Reset adjustments</button>
        </div>
      ) : panel === 'overlay' ? (
        <PhotoOverlayControls overlay={overlay} onChange={(value) => {
          setOverlay(value)
          setSaveError('')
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
      <button type="submit" className="button button-primary" disabled={!readyToSave || saving}>
        {saving ? 'Saving…' : 'Save changes'}
      </button>
    </footer>
  )

  if (!video) {
    return (
      <form className="ff-editor-workbench" onSubmit={submit} onKeyDown={(event) => {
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
            {closeButton}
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
      <form className="ff-editor-layout" onSubmit={submit}>
        <header className="ff-editor-head">
          <div>
            <h2 id={titleId}>Edit video</h2>
            <p title={`${item.name} · ${project.name}`}>{item.name} <span aria-hidden="true">·</span> {project.name}</p>
          </div>
          {closeButton}
        </header>
        {stage}
        {controls}
        {actions}
      </form>
    </dialog>
  )
}
