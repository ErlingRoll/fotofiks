import { useState } from 'react'
import { LuBookOpen } from 'react-icons/lu'

export default function BookLayout({ base, disabled }: { base: string, disabled: boolean }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  async function save() {
    setBusy(true)
    setMessage('')
    try {
      const response = await fetch(base + '/turprep/layout', { cache: 'no-store' })
      if (!response.ok) throw new Error('Preview unavailable')
      const data = await response.blob()
      const link = document.createElement('a')
      link.href = URL.createObjectURL(data)
      link.download = 'fotofiks-layout.json'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 30000)
      setMessage('Choose fotofiks-layout.json under Fotobok (Photo book) in Turprep trip settings. No photos are included.')
    } catch {
      setMessage('Could not save the layout. Check the album preview and try again.')
    } finally {
      setBusy(false)
    }
  }
  return <>
    <button className="button button-secondary" type="button" disabled={disabled || busy} onClick={save}>
      <LuBookOpen size={16} aria-hidden /> {busy ? 'Saving…' : 'Save Turprep layout'}
    </button>
    {message && <p role="status" className="text-xs text-muted">{message}</p>}
  </>
}
