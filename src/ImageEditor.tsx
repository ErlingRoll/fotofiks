import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  LuFlipHorizontal2 as FlipHorizontal, LuRotateCcw as RotateLeft, LuRotateCw as RotateRight,
} from 'react-icons/lu'
import type { MediaItem } from './media'
import { previewImageEdit, saveImageEdit, type ImageAdjustments, type ImageEdit, type Project } from './projects'

const defaults: ImageAdjustments = {
  brightness: 0, contrast: 0, saturation: 0, rotation: 0, flip: false, crop: 'original',
}
const sliders = [
  ['brightness', 'Brightness'], ['contrast', 'Contrast'], ['saturation', 'Saturation'],
] as const

export default function ImageEditor({ project, source, onClose, onSaved }: {
  project: Project
  source: MediaItem
  onClose: () => void
  onSaved: (edit: ImageEdit) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [adjustments, setAdjustments] = useState(defaults)
  const [preview, setPreview] = useState<{ url: string; adjustments: ImageAdjustments } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [previewError, setPreviewError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [saving, setSaving] = useState(false)
  const previewReady = preview?.adjustments === adjustments && !previewError

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setPreviewError('')
    const timeout = window.setTimeout(async () => {
      try {
        const blob = await previewImageEdit(project.id, source.id, adjustments, controller.signal)
        if (controller.signal.aborted) return
        setPreview({ url: URL.createObjectURL(blob), adjustments })
      } catch (error) {
        if (!controller.signal.aborted) {
          setPreviewError(error instanceof Error ? error.message : 'Could not preview this edit.')
        }
      }
    }, 180)
    return () => {
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [adjustments, attempt, project.id, source.id])

  const previewUrl = preview?.url
  useEffect(() => {
    return () => { if (previewUrl) URL.revokeObjectURL(previewUrl) }
  }, [previewUrl])

  function adjust<K extends keyof ImageAdjustments>(key: K, value: ImageAdjustments[K]) {
    setAdjustments((current) => ({ ...current, [key]: value }))
    setSaveError('')
  }

  function rotate(degrees: number) {
    const change = adjustments.flip ? -degrees : degrees
    adjust('rotation', (adjustments.rotation + change + 360) % 360)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || !previewReady) return
    setSaving(true)
    setSaveError('')
    try {
      const edit = await saveImageEdit(project.id, source.id, adjustments)
      onSaved(edit)
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : 'Could not save this edit.')
      setSaving(false)
    }
  }

  return (
    <dialog className="image-editor" ref={dialog} aria-labelledby="editor-title" onCancel={(event) => {
      event.preventDefault()
      if (!saving) onClose()
    }}>
      <form className="editor-layout" onSubmit={save}>
        <header className="editor-heading">
          <h2 id="editor-title">Edit image</h2>
          <p><span title={source.name}>{source.name}</span> <span aria-hidden="true">·</span> <span title={project.name}>{project.name}</span></p>
        </header>
        <div className="editor-stage" aria-busy={!previewReady && !previewError}>
          {previewUrl && <img src={previewUrl} alt="Edit preview" />}
          {!previewReady && !previewError && <p className="editor-preview-status" role="status">Updating preview…</p>}
          {previewError && (
            <div className="editor-preview-status" role="alert">
              {previewError}{' '}
              <button className="text-accent hover:underline" type="button"
                onClick={() => setAttempt((current) => current + 1)}>Try again</button>
            </div>
          )}
        </div>
        <fieldset className="editor-tools" disabled={saving}>
          <div className="editor-transforms" role="group" aria-label="Orientation">
            <button type="button" className="button button-secondary" aria-label="Rotate left" title="Rotate left"
              onClick={() => rotate(-90)}><RotateLeft size={17} /></button>
            <button type="button" className="button button-secondary" aria-label="Rotate right" title="Rotate right"
              onClick={() => rotate(90)}><RotateRight size={17} /></button>
            <button type="button" className="button button-secondary" aria-pressed={adjustments.flip}
              onClick={() => adjust('flip', !adjustments.flip)}><FlipHorizontal size={17} /> Flip</button>
          </div>
          <label className="editor-crop">
            Crop
            <select className="field" value={adjustments.crop}
              onChange={(event) => adjust('crop', event.target.value as ImageAdjustments['crop'])}>
              <option value="original">Original framing</option>
              <option value="square">Square (1:1)</option>
              <option value="landscape">Landscape (3:2)</option>
              <option value="portrait">Portrait (4:5)</option>
            </select>
          </label>
          {sliders.map(([key, label]) => (
            <label className="editor-slider" key={key}>
              <span>{label}</span>
              <span className="text-muted tabular-nums" aria-hidden="true">{adjustments[key]}</span>
              <input type="range" min="-100" max="100" value={adjustments[key]} aria-label={label}
                onChange={(event) => adjust(key, event.currentTarget.valueAsNumber)} />
            </label>
          ))}
          <button type="button" className="library-action justify-self-start" onClick={() => {
            setAdjustments(defaults)
            setSaveError('')
          }}>Reset adjustments</button>
        </fieldset>
        <footer className="editor-footer">
          {saveError && <p className="editor-save-error" role="alert">{saveError}</p>}
          <button type="button" className="button button-secondary" disabled={saving} onClick={onClose}>Cancel</button>
          <button className="button button-primary" disabled={!previewReady || saving}>
            {saving ? 'Saving copy…' : 'Save copy'}
          </button>
        </footer>
      </form>
    </dialog>
  )
}
