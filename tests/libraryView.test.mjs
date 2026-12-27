import assert from 'node:assert/strict'
import test from 'node:test'
import { checkRange, filterLibrary, initialFilters, isArchived, orderLibrary } from '../src/libraryView.ts'

const items = [
  { id: 'a', tags: [], albums: ['Trip'], versions: [
    { id: 'a', name: 'Bay 10.jpg', kind: 'image', extension: '.jpg', size: 2 },
    { id: 'b', name: 'Bay 10.arw', kind: 'image', extension: '.arw', size: 5 },
  ] },
  { id: 'c', tags: ['Sky'], albums: [], versions: [{ id: 'c', name: 'Bay 2.mp4', kind: 'video', size: 6 }] },
  { id: 'd', tags: ['Sky'], albums: ['Trip'], versions: [{ id: 'd', name: 'Ice.jpg', kind: 'image', size: 1 }] },
]
const ids = (items) => items.map((item) => item.id)
const matches = (filters) => ids(filterLibrary(items, { ...initialFilters, ...filters }, new Set(['b'])))

test('search covers labels and either source while filters intersect', () => {
  assert.deepEqual(matches({ query: ' sKY ', album: 'Trip' }), ['d'])
  assert.deepEqual(matches({ query: 'trip', tag: 'untagged' }), ['a'])
  assert.deepEqual(matches({ query: '.arw', kind: 'image' }), ['a'])
  assert.deepEqual(matches({ kind: 'video', tag: ':Sky' }), ['c'])
})

test('the RAW companion counts toward project status and total file size', () => {
  assert.deepEqual(matches({ kind: 'raw', membership: 'in' }), ['a'])
  assert.deepEqual(matches({ membership: 'out' }), ['c', 'd'])
  assert.deepEqual(ids(orderLibrary(items, 'size')), ['a', 'c', 'd'])
})

test('archive applies to both versions even if the companion arrives later', () => {
  assert.equal(isArchived(items[0]), false)
  for (const archived of ['a', 'b']) {
    const pair = { ...items[0], versions: items[0].versions.map(file => ({ ...file, archived: file.id === archived })) }
    assert.equal(isArchived(pair), true)
  }
})

test('sorting respects numeric filenames without changing import order', () => {
  assert.deepEqual(ids(orderLibrary(items, 'name')), ['c', 'a', 'd'])
  assert.deepEqual(ids(orderLibrary(items, 'reverse')), ['d', 'a', 'c'])
  assert.deepEqual(ids(orderLibrary(items, 'oldest')), ['d', 'c', 'a'])
  assert.deepEqual(ids(orderLibrary(items, 'newest')), ['a', 'c', 'd'])
})

test('ranges follow visible order, preserve hidden picks and ignore missing anchors', () => {
  const selected = new Set(['hidden'])
  const all = checkRange(selected, items, 'd', 'a', true)
  assert.deepEqual([...all], ['hidden', 'a', 'c', 'd'])
  assert.deepEqual([...checkRange(all, items, 'a', 'c', false)], ['hidden', 'd'])
  assert.deepEqual([...checkRange(selected, items, 'hidden', 'd', true)], ['hidden', 'd'])
  assert.deepEqual([...selected], ['hidden'])
})
