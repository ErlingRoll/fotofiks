"""Render the same settings as the editor, keeping the images in memory only for this request."""
import math
from base64 import b64encode
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageStat
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import project_media


BACKGROUND = "#181720"


def readings(image: Image.Image) -> list:
    # These describe the preview. Edge response varies with subject texture and image scale.
    gray = image.convert("L")
    histogram = gray.histogram()
    percent = 100 / (gray.width * gray.height)
    edge = gray.filter(ImageFilter.FIND_EDGES)
    if min(gray.size) > 2:
        edge = edge.crop((1, 1, gray.width - 1, gray.height - 1))
    return [round(ImageStat.Stat(gray).mean[0]), round(sum(histogram[:5]) * percent, 1),
            round(sum(histogram[-5:]) * percent, 1), *map(round, ImageStat.Stat(image).mean),
            round(ImageStat.Stat(edge).mean[0], 1)]


def render(project: Path, item: dict, single: bool) -> Image.Image:
    data, _ = project_media.render_draft(project, item, item["adjustments"], item.get("overlay"))
    with Image.open(BytesIO(data)) as image:
        image.thumbnail((960, 960) if single else (192, 156))
        flattened = Image.new("RGB", image.size, BACKGROUND)
        flattened.paste(image, mask=image.getchannel("A") if "A" in image.getbands() else None)
        return flattened


async def frames(project: Path, items: list[dict], single: bool, request: Request,
                 cached: dict | None = None) -> dict:
    if len(items) > 100:
        raise HTTPException(400, "Preview sheets hold up to 100 items. Ask again without previews.")
    result = {}
    for item in items:
        if await request.is_disconnected():
            raise HTTPException(499, "Cancelled before sending.")
        key, revision = item["id"], project_media.item_revision(item)
        if cached and cached[key][0] == revision:
            result[key] = cached[key]
        else:
            result[key] = (revision, await run_in_threadpool(render, project, item, single))
    return result


def measurements(images: dict, before: dict | None) -> dict:
    result = {}
    for key, (_, frame) in images.items():
        value = readings(frame)
        result[key] = [readings(before[key][1]), value] if before else value
    return result


def jpeg(image: Image.Image) -> str:
    output = BytesIO()
    image.save(output, "JPEG", quality=85)
    return b64encode(output.getvalue()).decode("ascii")


def sheet(images: dict, single: bool, before: dict | None = None) -> dict:
    current = [entry[1] for entry in images.values()]
    if single and before is None:
        return {"name": "preview.jpg", "data": jpeg(current[0])}
    width, height = 200, 160
    columns = math.ceil(math.sqrt(len(current) / (2 if before else 1)))
    if single:
        pair = current + [next(iter(before.values()))[1]]
        width = max(image.width for image in pair) + 8
        height = max(image.height for image in pair) + 4
    cell = width * (2 if before else 1)
    with Image.new("RGB", (columns * cell, math.ceil(len(current) / columns) * (height + 28)), BACKGROUND) as grid:
        draw = ImageDraw.Draw(grid)
        for i, key in enumerate(images):
            x, y = (i % columns) * cell, (i // columns) * (height + 28)
            frames = [before[key][1], current[i]] if before else [current[i]]
            for j, frame in enumerate(frames):
                left = x + j * width
                grid.paste(frame, (left + (width - frame.width) // 2, y + (height - frame.height) // 2))
                label = str(i + 1)
                if before:
                    label += " Before" if j == 0 else " Proposed"
                draw.text((left + width // 2, y + height + 12), label, fill="white", anchor="mm", font_size=16)
        return {"name": "preview.jpg", "data": jpeg(grid)}


def comparison(before: dict, final: dict) -> dict:
    return {key: ["data:image/jpeg;base64," + jpeg(image) for image in (before[key][1], after)]
            for key, (revision, after) in final.items() if before[key][0] != revision}
