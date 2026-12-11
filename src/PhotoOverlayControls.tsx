import { LuBan, LuFlower2, LuHeart, LuMountain, LuSparkles } from 'react-icons/lu'
import type { PhotoOverlay } from './projectMedia'

export const emptyPhotoOverlay: PhotoOverlay = {
  text: '', icon: 'none', position: 'bottom-left', size: 'medium', appearance: 'rose',
}

const icons = [
  ['none', 'None', LuBan], ['flower', 'Flower', LuFlower2], ['heart', 'Heart', LuHeart],
  ['sparkles', 'Sparkles', LuSparkles], ['mountain', 'Mountain', LuMountain],
  ['norway', 'Norway', null], ['denmark', 'Denmark', null], ['sweden', 'Sweden', null],
] as const

const positions = [
  ['top-left', 'Top left'], ['top-center', 'Top center'], ['top-right', 'Top right'],
  ['bottom-left', 'Bottom left'], ['bottom-center', 'Bottom center'], ['bottom-right', 'Bottom right'],
] as const

const appearances = [['rose', 'Rose'], ['paper', 'Paper'], ['dusk', 'Dusk']] as const

export default function PhotoOverlayControls({ overlay, onChange }: {
  overlay: PhotoOverlay
  onChange: (value: PhotoOverlay) => void
}) {
  return (
    <div className="ff-editor-options">
      <label className="ff-editor-field">
        On-photo caption
        <input className="field" value={overlay.text} maxLength={96} placeholder="A little postcard from here"
          onChange={(event) => onChange({ ...overlay, text: event.currentTarget.value })} />
      </label>
      <div className="ff-editor-adjustments">
        <p className="ff-editor-section-title">Icon</p>
        <div className="ff-editor-stickers" role="group" aria-label="Photo icon">
          {icons.map(([icon, label, Icon]) => (
            <button type="button" key={icon} aria-pressed={overlay.icon === icon} onClick={() => onChange({ ...overlay, icon })}>
              {Icon ? <Icon size={17} aria-hidden="true" /> : <span className={`ff-editor-flag ff-editor-flag--${icon}`} aria-hidden="true" />}
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="ff-editor-overlay-fields">
        <label className="ff-editor-field">
          Placement
          <select className="field" aria-label="Caption placement" value={overlay.point ? 'custom' : overlay.position}
            onChange={(event) => onChange({ ...overlay, position: event.currentTarget.value as PhotoOverlay['position'], point: undefined })}>
            {overlay.point && <option value="custom" disabled>Custom</option>}
            {positions.map(([position, label]) => <option key={position} value={position}>{label}</option>)}
          </select>
        </label>
        <label className="ff-editor-field">
          Size
          <select className="field" aria-label="Caption size" value={overlay.size}
            onChange={(event) => onChange({ ...overlay, size: event.currentTarget.value as PhotoOverlay['size'] })}>
            <option value="small">Small</option>
            <option value="medium">Medium</option>
            <option value="large">Large</option>
          </select>
        </label>
      </div>
      {(overlay.text.trim() || overlay.icon !== 'none') && (
        <p className="ff-editor-placement-hint">Drag the caption on the photo or focus it and use the arrow keys.</p>
      )}
      <div className="ff-editor-adjustments">
        <p className="ff-editor-section-title">Caption style</p>
        <div className="ff-editor-style-options" role="group" aria-label="Caption style">
          {appearances.map(([appearance, label]) => (
            <button type="button" key={appearance} aria-pressed={overlay.appearance === appearance}
              onClick={() => onChange({ ...overlay, appearance })}>
              <span className={`ff-editor-badge-swatch ff-editor-badge-swatch--${appearance}`} aria-hidden="true" />{label}
            </button>
          ))}
        </div>
      </div>
      {(overlay.text || overlay.icon !== 'none') && (
        <button type="button" className="ff-editor-link ff-editor-reset" onClick={() => onChange(emptyPhotoOverlay)}>
          Clear on-photo caption
        </button>
      )}
    </div>
  )
}
