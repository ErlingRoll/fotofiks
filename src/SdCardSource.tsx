import { useEffect, useRef, useState } from 'react'
import { LuArrowDownToLine, LuCheck, LuHardDrive } from 'react-icons/lu'
import { toast, type Id } from 'react-toastify'
import { listSdCards, type ConnectedCards, type SdCard } from './sdCards'
import { readSettings, saveSettings } from './settings'

export default function SdCardSource({ busy, onImport }: {
  busy: boolean
  onImport: (card: SdCard) => void
}) {
  const [settings, setSettings] = useState(readSettings)
  const [snapshot, setSnapshot] = useState<ConnectedCards | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [storageError, setStorageError] = useState(false)
  const lastConnected = useRef<string | null>(null)
  const connectionToast = useRef<Id | null>(null)
  const selected = settings.sdCard
  const cards = snapshot?.cards ?? []
  const choices = snapshot?.mountChoices ?? []
  const sameId = cards.filter((card) => card.id === selected?.id)
  const connected = sameId.length === 1 ? sameId[0] : null

  useEffect(() => {
    const controller = new AbortController()
    let nextCheck: ReturnType<typeof setTimeout>

    async function detect() {
      try {
        const current = await listSdCards(controller.signal, selected?.id)
        if (!controller.signal.aborted) {
          setSnapshot(current)
          setUnavailable(false)
        }
      } catch {
        if (!controller.signal.aborted) setUnavailable(true)
      } finally {
        if (!controller.signal.aborted) nextCheck = setTimeout(detect, 2500)
      }
    }

    void detect()
    return () => {
      controller.abort()
      clearTimeout(nextCheck)
    }
  }, [selected?.id])

  function dismissConnection() {
    if (connectionToast.current === null) return
    toast.dismiss(connectionToast.current)
    connectionToast.current = null
  }

  useEffect(() => {
    if (!snapshot) return
    const previous = lastConnected.current
    if (unavailable || previous !== connected?.id) dismissConnection()
    if (unavailable) return
    lastConnected.current = connected?.id ?? null
    if (connected && previous !== connected.id) {
      connectionToast.current = toast.success(
        <div className="min-w-0">
          <div className="font-semibold">SD card connected</div>
          <div className="truncate text-xs text-muted">{connected.label} ({connected.drive})</div>
        </div>,
        {
          position: 'bottom-center',
          icon: <span className="sd-toast-icon"><LuCheck size={16} aria-hidden="true" /></span>,
        },
      )
    }
  }, [connected, snapshot, unavailable])

  function selectCard(id: string) {
    const card = [...cards, ...choices].find((candidate) => candidate.id === id)
    const next = { sdCard: card ? { id: card.id, label: card.label } : null }
    setSettings(next)
    try {
      saveSettings(next)
      setStorageError(false)
    } catch {
      setStorageError(true)
    }
  }

  const connectionLabel = unavailable ? 'Detection unavailable'
    : !snapshot ? 'Checking…'
    : !snapshot.supported ? 'Detection unavailable'
    : connected ? 'Connected'
    : sameId.length > 1 ? 'Multiple matching drives'
    : choices.some((card) => card.id === selected?.id) ? 'Mounting…'
    : selected ? 'Disconnected'
    : ''

  return (
    <section className="sd-source" aria-labelledby="sd-source-title">
      <div className="flex items-center gap-2">
        <LuHardDrive size={16} className="shrink-0 text-muted" aria-hidden="true" />
        <h3 id="sd-source-title" className="text-[13px] font-semibold">SD card</h3>
        <span className={`ml-auto text-[11px] ${connected && !unavailable ? 'text-emerald-300' : 'text-muted'}`}>
          {connectionLabel}
        </span>
      </div>
      <select className="sd-select" aria-label="SD card source" value={selected?.id ?? ''}
        disabled={busy || unavailable || !snapshot?.supported || (!cards.length && !choices.length && !selected)}
        onChange={(event) => selectCard(event.currentTarget.value)}>
        <option value="">{selected ? 'Forget this card' : cards.length || choices.length ? 'Choose a card'
          : unavailable || snapshot?.supported === false ? 'Use Import folder' : 'Insert an SD card'}</option>
        {selected && sameId.length === 0 && <option value={selected.id}>{selected.label}</option>}
        {cards.map((card) => (
          <option key={card.drive} value={card.id}>{card.label} ({card.drive})</option>
        ))}
        {choices.filter((card) => card.id !== selected?.id).map((card) => (
          <option key={card.drive} value={card.id}>Mount {card.label} ({card.drive})</option>
        ))}
      </select>
      {!connected && !unavailable && snapshot?.mountWarning && (
        <p className="text-xs text-muted" role="status">{snapshot.mountWarning}</p>
      )}
      {connected && !unavailable && (
        <button className="button button-secondary w-full" type="button" disabled={busy}
          onClick={() => {
            dismissConnection()
            onImport(connected)
          }}>
          <LuArrowDownToLine size={15} aria-hidden="true" />
          Import from SD card
        </button>
      )}
      {storageError && <p className="text-xs text-muted" role="alert">This browser couldn’t save your selection.</p>}
    </section>
  )
}
