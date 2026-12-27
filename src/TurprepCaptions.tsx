import { useEffect, useRef, useState } from 'react'
import { LuRefreshCw } from 'react-icons/lu'
import { readResponse } from './media'

const origin = 'https://turprep.com'

export default function TurprepCaptions({ base, disabled }: { base: string, disabled: boolean }) {
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  function open() {
    pending.current?.abort()
    setNotice('')
    setError('')
    const tab = window.open(origin + '/fotofiks', '_blank')
    if (!tab) {
      setError('Allow a new tab for Turprep and try again.')
      return
    }
    const request = new AbortController()
    pending.current = request
    const { signal } = request
    setNotice('Sign in if needed, then review the changes in the Turprep tab.')
    const timer = window.setTimeout(() => {
      request.abort()
      setNotice('')
      setError('Turprep did not connect. Sign in and try again.')
    }, 180000)
    signal.addEventListener('abort', () => window.clearTimeout(timer))
    let sending = false
    window.addEventListener('message', async event => {
      if (event.source !== tab || event.origin !== origin || signal.aborted) return
      if (event.data === 'turprep:captions-received') {
        request.abort()
        setNotice('Review and save in Turprep. Run again after any further edits.')
        return
      }
      if (event.data !== 'turprep:request-captions' || sending) return
      sending = true
      try {
        const response = await fetch(base + '/turprep/captions', { signal, cache: 'no-store' })
        const items = await readResponse<unknown[]>(response, 'Could not read the saved captions.')
        if (!signal.aborted) tab.postMessage({ type: 'fotofiks:captions-v1', items }, origin)
      } catch {
        if (!signal.aborted) {
          setNotice('')
          setError('Could not read the saved captions. Try again.')
          tab.postMessage({ type: 'fotofiks:unavailable' }, origin)
          request.abort()
        }
      } finally {
        sending = false
      }
    }, { signal })
  }

  return <>
    <button type="button" className="button button-secondary" onClick={open} disabled={disabled}
      title="Review titles and captions in Turprep without uploading photos">
      <LuRefreshCw size={16} aria-hidden="true" /> Sync Turprep captions
    </button>
    {error ? <p role="alert" className="text-xs text-amber-300">{error}</p>
      : notice && <p role="status" className="text-xs text-muted">{notice}</p>}
  </>
}
