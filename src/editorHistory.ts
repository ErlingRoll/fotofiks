import type { PhotoOverlay, ProjectItem } from './projectMedia'
import type { ImageAdjustments } from './projects'

export type AlbumText = Pick<ProjectItem, 'title' | 'caption' | 'style'>
export interface EditorDraft {
  adjustments: ImageAdjustments
  text: AlbumText
  overlay: PhotoOverlay
  naviSuggestion?: ImageAdjustments
}

// Keep only settings in history. Rendered photos and video blobs can be large.
export function startHistory(draft: EditorDraft) {
  return { past: [] as EditorDraft[], draft, future: [] as EditorDraft[] }
}

type History = ReturnType<typeof startHistory>

function sameFields<T extends object>(a: T, b: T) {
  return a === b || (Object.keys({ ...a, ...b }) as (keyof T)[]).every((key) => a[key] === b[key])
}

function sameDraft(a: EditorDraft, b: EditorDraft) {
  // The optional point is the only nested value in the three edit panels.
  const { point: left, ...overlay } = a.overlay
  const { point: right, ...otherOverlay } = b.overlay
  return left?.x === right?.x && left?.y === right?.y && sameFields(overlay, otherOverlay)
    && sameFields(a.adjustments, b.adjustments) && sameFields(a.text, b.text)
}

export function recordEdit(history: History, next: EditorDraft, grouped: boolean): History {
  if (sameDraft(history.draft, next)) return history
  const previous = history.past.at(-1)
  // Typing then erasing the text, for example, should leave no extra undo step.
  if (grouped && previous && sameDraft(previous, next)) {
    return { past: history.past.slice(0, -1), draft: previous, future: [] }
  }
  const past = grouped ? history.past : [...history.past.slice(-99), history.draft]
  return { past, draft: next, future: [] }
}

export function stepHistory(history: History, direction: 'undo' | 'redo'): History {
  const { past, draft, future } = history
  if (direction === 'undo') {
    const previous = past.at(-1)
    return previous ? { past: past.slice(0, -1), draft: previous, future: [...future, draft] } : history
  }
  const next = future.at(-1)
  return next ? { past: [...past, draft], draft: next, future: future.slice(0, -1) } : history
}
