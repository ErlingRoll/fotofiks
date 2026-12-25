import type { ImageAdjustments } from './projects'

const groups = [
  ['Light & white balance', [
    ['exposure', 'Exposure', -30, 30, 0], ['highlights', 'Highlights'], ['shadows', 'Shadows'],
    ['whites', 'Whites'], ['blacks', 'Blacks'], ['temperature', 'Temperature'], ['tint', 'Tint'],
  ]],
  ['Tone curve & color', [
    ['curveLow', 'Quarter tones'], ['curveMid', 'Midtones'], ['curveHigh', 'Three-quarter tones'],
    ['red', 'Red'], ['green', 'Green'], ['blue', 'Blue'],
  ]],
  ['Detail & lens', [
    ['denoise', 'Noise reduction', 0, 100, 0], ['sharpen', 'Sharpening', 0, 100, 0],
    ['distortion', 'Lens distortion'], ['straighten', 'Straighten'], ['zoom', 'Zoom', 0, 100, 0],
    ['focusX', 'Crop center X', 0, 100, 50], ['focusY', 'Crop center Y', 0, 100, 50],
  ]],
  ['Radial mask', [
    ['maskLight', 'Local light'], ['maskX', 'Center X', 0, 100, 50], ['maskY', 'Center Y', 0, 100, 50],
    ['maskRadius', 'Radius', 5, 100, 30],
  ]],
] as const

export type Development = Partial<Record<(typeof groups)[number][1][number][0], number>>

export default function DevelopControls({ settings, change, end }: {
  settings: ImageAdjustments
  change: (values: Partial<ImageAdjustments>, key: string) => void
  end: () => void
}) {
  return groups.map(([name, sliders]) => (
    <details className="ff-develop" key={name}>
      <summary className="ff-editor-section-title">{name}
        {sliders.some(([key]) => settings[key] !== undefined) && <span> · Adjusted</span>}
      </summary>
      <div className="ff-editor-adjustments">
        {sliders.map(([key, label, min = -100, max = 100, initial = 0]) => {
          const value = settings[key] ?? initial
          return <label className="ff-editor-slider" key={key}>
            <span>{label}</span>
            <span className="ff-editor-value">{key === 'exposure' ? value / 10 + ' EV' : key === 'straighten' ? value / 10 + '°' : value}</span>
            <input type="range" aria-label={label} value={value} min={min} max={max}
              onKeyUp={end} onPointerUp={end} onPointerCancel={end} onChange={event => {
                const next = event.currentTarget.valueAsNumber
                change({ [key]: next === initial ? undefined : next, preset: 'custom' }, key)
              }} />
          </label>
        })}
      </div>
    </details>
  ))
}
