import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { importMedia } from '../src/media.ts'

const file = new File(['sample'], 'Trip.jpg')
const digest = createHash('sha256').update('sample').digest('hex')

test('a confirmed duplicate sends only the content digest and destination', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, `/api/media/check?digest=${digest}&folderId=trip`)
    assert.equal(options.body, undefined)
    return Response.json({ duplicate: true, item: { id: digest } })
  })
  assert.equal((await importMedia(file, 'trip', true)).duplicate, true)
  assert.equal(fetch.mock.callCount(), 1)
})

test('same-size misses upload the original, with the chosen folder', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url.startsWith('/api/media/check?')) return Response.json(null)
    assert.equal(url, '/api/media?name=Trip.jpg&folderId=trip')
    assert.equal(options.body, file)
    return Response.json({ duplicate: false })
  })
  assert.equal((await importMedia(file, 'trip', true)).duplicate, false)
  assert.equal(fetch.mock.callCount(), 2)
})

test('ordinary and large files stream directly, even if the size of a large file matches', async (t) => {
  const large = { name: 'Video.mp4', size: 70 * 1024 ** 2, arrayBuffer: t.mock.fn() }
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ duplicate: false }))
  await importMedia(file, null, false)
  await importMedia(large, null, true)
  assert.equal(large.arrayBuffer.mock.callCount(), 0)
  assert.deepEqual(fetch.mock.calls.map(({ arguments: [, options] }) => options.body), [file, large])
})
