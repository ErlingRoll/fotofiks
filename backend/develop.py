"""Photo-only development controls. Work on strips to bound memory for large sensors."""
from threading import Semaphore

import numpy as np
from PIL import Image
from starlette.exceptions import HTTPException

# Optional keys keep old project records and video filters unchanged.
RANGES = {
    "exposure": (-30, 30), "highlights": (-100, 100), "shadows": (-100, 100),
    "whites": (-100, 100), "blacks": (-100, 100), "temperature": (-100, 100),
    "tint": (-100, 100), "curveLow": (-100, 100), "curveMid": (-100, 100),
    "curveHigh": (-100, 100), "red": (-100, 100), "green": (-100, 100),
    "blue": (-100, 100), "denoise": (0, 100), "sharpen": (0, 100),
    "distortion": (-100, 100), "straighten": (-100, 100), "zoom": (0, 100),
    "focusX": (0, 100), "focusY": (0, 100), "maskX": (0, 100), "maskY": (0, 100),
    "maskRadius": (5, 100), "maskLight": (-100, 100),
}
DEFAULTS = {"focusX": 50, "focusY": 50, "maskX": 50, "maskY": 50, "maskRadius": 30}
GUIDE = (
    "Advanced photo adjustments are optional integers. exposure in tenths of an EV (-30..30), "
    "highlights/shadows/whites/blacks, temperature (+ warm), tint (+ magenta), curveLow/curveMid/curveHigh, "
    "red/green/blue channel gains, distortion (radial), straighten (tenths of a degree clockwise) "
    "each -100..100. denoise/sharpen 0..100. zoom 0..100 trims up to half the frame. "
    "focusX/focusY set crop subject in percent from left/top (default 50). "
    "Feathered elliptical mask on final composition: maskX/maskY 0..100, maskRadius 5..100 percent, "
    "maskLight -100..100. Use sparingly."
)
# Avoid concurrent full-sized RAW conversions when a gallery requests many thumbnails.
RENDER_SLOT = Semaphore(1)


def validate(settings: dict) -> dict:
    result = {}
    for key, (low, high) in RANGES.items():
        value = settings.get(key, DEFAULTS.get(key, 0))
        if type(value) is not int or not low <= value <= high:
            raise HTTPException(400, f"Choose {key} between {low} and {high}.")
        if value != DEFAULTS.get(key, 0):
            result[key] = value
    return result


def process(pixels: np.ndarray, settings: dict, *, linear: bool) -> Image.Image:
    """Apply white balance and exposure before rounding the RAW working data to 8-bit."""
    temperature = settings.get("temperature", 0) / 200
    tint = settings.get("tint", 0) / 200
    gains = np.exp2(np.array([temperature + tint / 2, -tint, -temperature + tint / 2], np.float32)
                    + [settings.get(c, 0) / 150 for c in ("red", "green", "blue")]
                    + settings.get("exposure", 0) / 10).astype(np.float32)
    high, low, white, black, *curve = [settings.get(k, 0) / 100 for k in (
        "highlights", "shadows", "whites", "blacks", "curveLow", "curveMid", "curveHigh")]
    # Piecewise linear basis functions at the quarter, middle and three-quarter tones.
    domain = np.linspace(0, 1, 4096, dtype=np.float32)
    correction = (low * .23 * np.exp(-((domain - .23) / .22) ** 2)
                  + high * .23 * np.exp(-((domain - .77) / .22) ** 2)
                  + white * .23 * domain ** 4 + black * .23 * (1 - domain) ** 4)
    for center, strength in zip((.25, .5, .75), curve):
        correction += strength * .18 * np.maximum(0, 1 - abs(domain - center) * 4)
    output = np.empty(pixels.shape, dtype=np.uint8)
    for start in range(0, len(pixels), 128):
        strip = pixels[start:start + 128]
        rgb = strip[:, :, :3].astype(np.float32) / (65535 if linear else 255)
        if not linear:
            rgb = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
        rgb *= gains
        if high < 0:
            # Roll off bright values before clipping.
            knee = .99 + high * .4
            excess = np.maximum(rgb - knee, 0)
            rgb -= excess ** 2 / (excess + 1 - knee)
        rgb = np.where(rgb <= .0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - .055)
        luma = np.clip(rgb @ np.array([.2126, .7152, .0722], np.float32), 0, 1)
        rgb += correction[(luma * 4095).astype(int)][:, :, None]
        output[start:start + 128, :, :3] = np.clip(rgb * 255 + .5, 0, 255)
        if strip.shape[2] == 4:
            output[start:start + 128, :, 3] = strip[:, :, 3]
    return Image.fromarray(output)


def load_raw(raw, settings: dict, preview: bool) -> Image.Image:
    import rawpy
    pixels = raw.postprocess(use_camera_wb=True, output_bps=16, gamma=(1, 1), half_size=preview,
                             highlight_mode=rawpy.HighlightMode.Blend if settings.get("highlights", 0) < 0
                             else rawpy.HighlightMode.Clip)
    return process(pixels, settings, linear=True)


def geometry(image: Image.Image, settings: dict, ratio: tuple | None) -> Image.Image:
    import cv2
    w, h = image.size
    angle = np.deg2rad(settings.get("straighten", 0) / 10)
    strength = settings.get("distortion", 0) / 600
    if angle or strength:
        # Inscribe the rotated frame to avoid black wedges. Normalize positive radial
        # displacement by the outermost corner so barrel correction also stays in bounds.
        co, si = np.cos(angle), np.sin(angle)
        scale = (co + max(w/h, h/w) * abs(si)) * (1 + max(0, strength))
        source = np.asarray(image)
        target = np.empty_like(source)
        x = np.arange(w, dtype=np.float32) - (w - 1) / 2
        for top in range(0, h, 128):
            y = np.arange(top, min(top + 128, h), dtype=np.float32)[:, None] - (h - 1) / 2
            radial = (1 + strength * (x*x + y*y) * 4 / (w*w + h*h)) / scale
            sx = (co*x + si*y) * radial + (w - 1) / 2
            sy = (co*y - si*x) * radial + (h - 1) / 2
            target[top:top + 128] = cv2.remap(source, sx.astype('f'), sy.astype('f'), cv2.INTER_CUBIC,
                                              borderMode=cv2.BORDER_REPLICATE)
        image = Image.fromarray(target)
    fraction = 1 - settings.get("zoom", 0) / 200
    if ratio or fraction < 1:
        aspect = ratio[0] / ratio[1] if ratio else w/h
        cw = max(1, round(min(w, h * aspect) * fraction))
        ch = max(1, round(min(h, w / aspect) * fraction))
        left = min(w - cw, max(0, round(w * settings.get("focusX", 50) / 100 - cw/2)))
        top = min(h - ch, max(0, round(h * settings.get("focusY", 50) / 100 - ch/2)))
        image = image.crop((left, top, left + cw, top + ch))
    return image


def finish(image: Image.Image, settings: dict) -> Image.Image:
    import cv2
    noise, sharp, light = [settings.get(k, 0) / 100 for k in ("denoise", "sharpen", "maskLight")]
    if not (noise or sharp or light):
        return image
    data = np.array(image)
    rgb = np.ascontiguousarray(data[:, :, :3])
    if noise:
        rgb = cv2.bilateralFilter(rgb, 7, noise * 65, 4)
    if sharp:
        rgb = cv2.addWeighted(rgb, 1 + sharp * 2, cv2.GaussianBlur(rgb, (0, 0), 1.4), -sharp * 2, 0)
    if light:
        radius = settings.get("maskRadius", 30)
        x = (np.arange(image.width) * 100 / image.width - settings.get("maskX", 50)) / radius
        for top in range(0, image.height, 128):
            band = rgb[top:top + 128]
            y = (np.arange(top, top + len(band)) * 100 / image.height - settings.get("maskY", 50)) / radius
            mask = np.exp(-2 * (x*x + y[:, None]**2))
            band[:] = np.clip(band * np.exp2(light * mask[:, :, None]) + .5, 0, 255)
    data[:, :, :3] = rgb
    return Image.fromarray(data)
