"""Numbered contact sheets, local technical checks and proofs for the album editor."""
from dataclasses import dataclass
from math import ceil, sqrt
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from starlette.exceptions import HTTPException

from . import navi_preview, project_edits, project_media


@dataclass
class Frame:
    number: int
    capture: int
    source: dict
    path: Path
    cache: Path
    metrics: dict | None = None
    fingerprint: int = 0
    draft: dict | None = None

    def picture(self, which: str) -> Path:
        return self.cache / f"{self.number}-{which}.jpg"


def subject(image: Image.Image) -> tuple[float, float, int]:
    import cv2
    gray = np.asarray(image.convert("L"))
    faces = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes = faces.detectMultiScale(gray, 1.15, 5, minSize=(28, 28))
    if not len(boxes):
        return .5, .5, 0
    x, y, w, h = max(boxes, key=lambda box: box[2])
    # Inspect the eye line. Never use the detection count as a rejection rule.
    return (x + w * .5) / image.width, (y + h * .4) / image.height, len(boxes)


def flatten(image: Image.Image) -> Image.Image:
    if "A" not in image.getbands():
        return image
    canvas = Image.new("RGB", image.size, navi_preview.BACKGROUND)
    canvas.paste(image, mask=image.getchannel("A"))
    return canvas


def crop(image, x, y):
    # Four-row sheets have 385 usable pixels per row. Never downsample native crops.
    size = 380
    x0 = max(0, min(image.width - size, round(image.width * x) - size // 2))
    y0 = max(0, min(image.height - size, round(image.height * y) - size // 2))
    return image.crop((x0, y0, min(x0 + size, image.width), min(y0 + size, image.height)))


def inspect(image: Image.Image, frame: Frame, label: str) -> dict:
    import cv2
    image = flatten(image)
    reduced = ImageOps.contain(image, (min(900, image.width), min(740, image.height))).convert("RGB")
    reduced.save(frame.picture(label), quality=93)
    x, y, count = subject(reduced)
    detail = crop(image, x, y).convert("RGB")
    detail.save(frame.picture(label + "-detail"), quality=95)
    gray = np.asarray(detail.convert("L"))
    edges = cv2.Laplacian(gray, cv2.CV_32F).var()
    horizontal, vertical = (cv2.Sobel(gray, cv2.CV_32F, dx, 1-dx).var() for dx in (0, 1))
    # Texture and directional subjects can mimic defocus or camera shake.
    flags = []
    corners = np.asarray(reduced.convert("L").resize((48, 48)))
    if sum(float(c.mean()) < 12 for c in (corners[:3, :3], corners[-3:, :3],
                                          corners[:3, -3:], corners[-3:, -3:])) >= 2:
        flags.append("black corners?")
    if count and gray.mean() < 78:
        flags.append("face in shadow?")
    if edges < 35:
        flags.append("soft?")
    if max(horizontal, vertical) > 6 * (1 + min(horizontal, vertical)):
        flags.append("motion?")
    readings = navi_preview.readings(reduced)
    if label == "after":
        hist = image.convert("L").histogram()
        readings[1:3] = [round(sum(bins) * 100 / (image.width * image.height), 2)
                         for bins in (hist[:5], hist[-5:])]
    return {"tone": readings[:3], "detail": round(float(edges)), "faces": count,
            "point": [round(x * 100), round(y * 100)], "flags": flags}


def starting_image(frame: Frame, *, detail: bool = False) -> Image.Image:
    if frame.draft:
        settings = frame.draft["adjustments"]
        if settings != project_edits.DEFAULT_ADJUSTMENTS or frame.draft.get("overlay"):
            try:
                return project_edits.render(frame.path, settings, overlay=frame.draft.get("overlay"))
            except HTTPException as error:
                raise ValueError("Could not render this project photo.") from error
    return project_edits.load_image(frame.path if detail else project_media.photo_preview_source(frame.path))


def fingerprint(image):
    small = np.asarray(image.convert("L").resize((9, 8)))
    return int.from_bytes(np.packbits(small[:, 1:] > small[:, :-1]).tobytes())


def analyze(frame: Frame, *, native=False):
    with starting_image(frame, detail=native) as image:
        frame.metrics = inspect(image, frame, "before")
        frame.fingerprint = fingerprint(image)
    return frame


def render_proof(frame: Frame, item: dict) -> dict:
    # Use the same full-resolution encoder as ZIP export, including JPEG quantization.
    target = project_edits.write_photo(frame.path, frame.cache / "proof", item)
    try:
        with Image.open(target) as image:
            image.load()
            return inspect(image, frame, "after")
    finally:
        target.unlink(missing_ok=True)


def zoom(frame: Frame, x: int, y: int):
    with starting_image(frame, detail=True) as image:
        flatten(crop(image, x / 100, y / 100)).save(frame.picture("zoom"), quality=96)


def paste(canvas, path, left, top, width, height):
    with Image.open(path) as image:
        image.thumbnail((width, height))
        canvas.paste(image, (left + (width - image.width) // 2, top + (height - image.height) // 2))


def sheet(frames: list[Frame], mode: str, *, references=None) -> dict:
    review = mode == "review"
    wide = mode in ("review", "develop", "zoom")
    cells = []
    for frame in frames:
        cells.append((frame, None))
        if references and frame.number in references:
            cells.append((frame, references[frame.number]))
    columns = 1 if wide else min(6, ceil(sqrt(len(cells))))
    width, height = (1540, 420) if wide else (min(560, 1980 // columns), 384 if len(cells) <= 16 else 220)
    rows = ceil(len(cells) / columns)
    if rows * height > 2060:
        height = 2060 // rows
    grid = Image.new("RGB", (width * columns, height * rows), navi_preview.BACKGROUND)
    draw = ImageDraw.Draw(grid)
    for index, (frame, existing) in enumerate(cells):
        x, y = index % columns * width, index // columns * height
        name = f'{frame.number}    {frame.source["extension"][1:].upper()}'
        if existing:
            draw.text((x + 8, y + 3), f"Existing for {frame.number}", fill="#ffc581", font_size=19)
            paste(grid, existing, x, y + 28, width - 6, height - 32)
            continue
        draw.text((x + 8, y + 3), name, fill="white", font_size=19)
        if wide:
            kinds = ["before", "after", "after-detail"] if review else [
                "before", "zoom" if mode == "zoom" else "before-detail"]
            for j, kind in enumerate(kinds):
                w = width // len(kinds)
                paste(grid, frame.picture(kind), x + w*j, y + 28, w - 8, height - 35)
        else:
            paste(grid, frame.picture("before"), x, y + 28, width - 6, height - 32)
    return {"name": "contact.jpg", "data": navi_preview.jpeg(grid)}
