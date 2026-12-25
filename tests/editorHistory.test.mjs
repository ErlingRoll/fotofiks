import assert from 'node:assert/strict'
import test from 'node:test'
import { recordEdit, startHistory, stepHistory } from '../src/editorHistory.ts'

const draft = {
  adjustments: { brightness: 0 },
  text: { title: '', caption: '' },
  overlay: { text: 'Hello' },
}

test('a drag undoes as one edit and redo restores only the final value', () => {
  let history = startHistory(draft)
  for (let brightness = 1; brightness <= 20; brightness++) {
    history = recordEdit(history, { ...draft, adjustments: { brightness } }, brightness > 1)
  }
  const undone = stepHistory(history, 'undo')
  assert.equal(undone.draft, draft)
  assert.equal(stepHistory(undone, 'undo'), undone)
  assert.equal(stepHistory(undone, 'redo').draft.adjustments.brightness, 20)
})

test('typing then clearing the field in the same gesture leaves no undo step', () => {
  const typed = recordEdit(startHistory(draft), { ...draft, text: { title: 'Hello', caption: '' } }, false)
  const erased = recordEdit(typed, structuredClone(draft), true)
  assert.equal(erased.past.length, 0)
  assert.equal(erased.draft, draft)
})

test('an unchanged overlay preserves redo, a new move clears it', () => {
  const moved = { ...draft, overlay: { ...draft.overlay, point: { x: 300, y: 50 } } }
  const history = recordEdit(startHistory(draft), moved, false)
  assert.equal(recordEdit(history, structuredClone(moved), false), history)
  const undone = stepHistory(history, 'undo')
  assert.equal(recordEdit(undone, structuredClone(draft), false), undone)
  const other = recordEdit(undone, { ...draft, overlay: { ...draft.overlay, point: { x: 400, y: 50 } } }, false)
  assert.equal(stepHistory(other, 'redo'), other)
})

test('at most 100 prior drafts are retained', () => {
  let history = startHistory(draft)
  for (let i = 1; i <= 120; i++) {
    history = recordEdit(history, { ...draft, text: { title: String(i), caption: '' } }, false)
  }
  assert.equal(history.past.length, 100)
  assert.equal(history.past[0].text.title, '20')
})

test('adding then clearing optional development controls is undoable', () => {
  const developed = { ...draft, adjustments: { brightness: 0, exposure: -4 } }
  const first = recordEdit(startHistory(draft), developed, false)
  assert.equal(first.draft, developed)
  const reset = recordEdit(first, draft, false)
  assert.equal(reset.draft, draft)
  assert.equal(stepHistory(reset, 'undo').draft, developed)
})
