import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import category, normalize
from uuid import uuid4

from PIL import Image, ImageCms, ImageEnhance, ImageOps
from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import develop, photo_overlay


CROP_RATIOS = {"original": None, "square": (1, 1), "landscape": (3, 2), "portrait": (4, 5)}
ROTATIONS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}
ADJUSTMENTS = {"brightness": ImageEnhance.Brightness, "contrast": ImageEnhance.Contrast,
               "saturation": ImageEnhance.Color}
PRESETS = frozenset(("original", "clean", "golden", "film", "noir", "vivid", "custom"))
DEFAULT_ADJUSTMENTS = {
    "brightness": 0, "contrast": 0, "saturation": 0, "warmth": 0,
    "rotation": 0, "flip": False, "crop": "original", "preset": "original",
}


async def read_payload(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Send project requests as JSON.")
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(400, "Invalid project request.") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Invalid project request.")
    return body


def read_record(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def list_records(root: Path, filename: str) -> list[dict]:
    return [read_record(path) for path in root.glob(f"*/{filename}")]


@contextmanager
def stage_record(projects: Path, destination: Path):
    staging = projects / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=staging) as temporary:
        staged = Path(temporary) / "record"
        staged.mkdir()
        yield staged
        staged.rename(destination)


def create_project(projects: Path, name: object) -> dict:
    if not isinstance(name, str):
        raise HTTPException(400, "Enter a project name.")
    name = normalize("NFC", " ".join(name.split()))
    if not 1 <= len(name) <= 64 or any(category(character) in ("Cc", "Cs") for character in name):
        raise HTTPException(400, "Enter a project name between 1 and 64 characters.")

    project_id = uuid4().hex
    project = {"id": project_id, "name": name}
    with stage_record(projects, projects / project_id) as staged:
        (staged / "project.json").write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
    return project


def project_directory(projects: Path, project_id: str) -> Path:
    directory = projects / project_id
    if not re.fullmatch(r"[0-9a-f]{32}", project_id) or not (directory / "project.json").is_file():
        raise HTTPException(404, "Project not found.")
    return directory


def edit_image(project: Path, edit_id: str) -> Path:
    path = project / "edits" / edit_id / "image.png"
    if not re.fullmatch(r"[0-9a-f]{32}", edit_id) or not path.is_file():
        raise HTTPException(404, "Image edit not found.")
    return path


def read_adjustments(body: dict) -> dict:
    settings = body.get("adjustments")
    if not isinstance(settings, dict):
        raise HTTPException(400, "Invalid image adjustments.")
    for key in (*ADJUSTMENTS, "warmth"):
        value = settings.get(key, 0 if key == "warmth" else None)
        if type(value) is not int or not -100 <= value <= 100:
            raise HTTPException(400, "Adjustments must be whole numbers between -100 and 100.")
    rotation = settings.get("rotation")
    crop = settings.get("crop")
    if (type(rotation) is not int or rotation not in (0, 90, 180, 270)
            or not isinstance(settings.get("flip"), bool) or not isinstance(crop, str) or crop not in CROP_RATIOS):
        raise HTTPException(400, "Invalid rotation, flip, or crop.")
    preset = settings.get("preset", "custom")
    if not isinstance(preset, str) or preset not in PRESETS:
        raise HTTPException(400, "Choose an available look.")
    return {key: settings.get(key, default) for key, default in DEFAULT_ADJUSTMENTS.items()} | {"preset": preset} | develop.validate(settings)


def to_rgb(image: Image.Image) -> Image.Image:
    has_alpha = image.has_transparency_data
    output_mode = "RGBA" if has_alpha else "RGB"
    profile = image.info.get("icc_profile")
    if profile:
        try:
            color = image
            if image.mode in ("P", "PA", "RGBA", "RGBa"):
                color = image.convert(output_mode).convert("RGB")
            elif image.mode in ("LA", "La"):
                color = image.convert("LA").getchannel("L")
            converted = ImageCms.profileToProfile(color, BytesIO(profile), ImageCms.createProfile("sRGB"),
                                                  outputMode="RGB")
            if has_alpha:
                converted.putalpha(image.convert("RGBA").getchannel("A"))
            return converted
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return image.convert(output_mode)


def load_image(source: Path, settings: dict | None = None, preview: bool = False) -> Image.Image:
    if source.suffix.lower() == ".arw":
        import rawpy

        try:
            with rawpy.imread(str(source)) as raw:
                if settings:
                    return develop.load_raw(raw, settings, preview)
                return Image.fromarray(raw.postprocess(use_camera_wb=True))
        except rawpy.LibRawError as error:
            raise ValueError("Could not decode this RAW image.") from error
    with Image.open(source) as image:
        converted = to_rgb(ImageOps.exif_transpose(image))
        if settings:
            import numpy as np
            if preview:
                converted.thumbnail((2400, 2400))
            return develop.process(np.asarray(converted), settings, linear=False)
        return converted


def warmth_offsets(warmth: int) -> tuple[int, int]:
    return round(warmth * 0.34), round(warmth * -0.44)


def apply_warmth(image: Image.Image, warmth: int) -> Image.Image:
    red, blue = warmth_offsets(warmth)
    offsets = (red, 0, blue, 0) if image.mode == "RGBA" else (red, 0, blue)
    return image.point([max(0, min(255, value + offset)) for offset in offsets for value in range(256)])


def render(source: Path, settings: dict, preview: bool = False, *, overlay: dict | None = None) -> Image.Image:
    if settings.keys() & develop.RANGES.keys():
        with develop.RENDER_SLOT:
            return _render(source, settings, preview, overlay, advanced=True)
    return _render(source, settings, preview, overlay)


def _render(source, settings, preview, overlay, advanced=False):
    try:
        image = load_image(source, settings if advanced else None, preview)
    except (ImportError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise HTTPException(422, "Could not open this image for editing.") from error

    if settings["rotation"]:
        image = image.transpose(ROTATIONS[settings["rotation"]])
    if settings["flip"]:
        image = ImageOps.mirror(image)
    ratio = CROP_RATIOS[settings["crop"]]
    if advanced:
        image = develop.geometry(image, settings, ratio)
        image = develop.finish(image, settings)
    elif ratio:
        width, height = image.size
        crop_width = max(1, min(width, round(height * ratio[0] / ratio[1])))
        crop_height = max(1, min(height, round(width * ratio[1] / ratio[0])))
        left, top = (width - crop_width) // 2, (height - crop_height) // 2
        image = image.crop((left, top, left + crop_width, top + crop_height))
    if preview:
        image.thumbnail((1200, 1200))

    for key, enhance in ADJUSTMENTS.items():
        if settings[key]:
            image = enhance(image).enhance(1 + settings[key] / 100)
    if warmth := settings.get("warmth", 0):
        image = apply_warmth(image, warmth)
    if overlay:
        photo_overlay.apply(image, overlay)
    image.info.clear()
    return image


def video_filter(settings: dict) -> str:
    filters = []
    orientation = {90: "transpose=clock", 180: "hflip,vflip", 270: "transpose=cclock"}
    if settings["rotation"]:
        filters.append(orientation[settings["rotation"]])
    if settings["flip"]:
        filters.append("hflip")
    if ratio := CROP_RATIOS[settings["crop"]]:
        width, height = ratio
        filters.append(f"crop=w='min(iw,ih*{width}/{height})':h='min(ih,iw*{height}/{width})'")

    if any(settings[key] for key in ADJUSTMENTS):
        brightness = settings["brightness"] * 0.0065
        contrast = 1 + settings["contrast"] / 100
        saturation = 1 + settings["saturation"] / 100
        filters.append(f"eq=brightness={brightness:.4f}:contrast={contrast:.2f}:saturation={saturation:.2f}")
        if settings["saturation"] == -100:
            filters.append("hue=s=0")
    if warmth := settings.get("warmth", 0):
        red, blue = warmth_offsets(warmth)
        filters.append(f"lutrgb=r='clipval{red:+d}':b='clipval{blue:+d}'")
    return ",".join(filters)


def write_photo(source: Path, target: Path, item: dict, *, preview: bool = False) -> Path:
    with render(source, item['adjustments'], preview=preview, overlay=item.get('overlay')) as image:
        if image.mode == 'RGBA':
            path = target.with_suffix('.png')
            image.save(path, 'PNG')
        else:
            path = target.with_suffix('.jpg')
            image.save(path, 'JPEG', quality=86 if preview else 94, optimize=True, subsampling=0)
    return path


def save_edit(project: Path, item: dict, source: Path, settings: dict) -> dict:
    image = render(source, settings)
    edit_id = uuid4().hex
    edits = project / "edits"
    edits.mkdir(exist_ok=True)
    edit = {
        "id": edit_id,
        "projectId": project.name,
        "sourceId": item["id"],
        "sourceName": item["name"],
        "name": f'{Path(item["name"]).stem}-edit-{edit_id[:8]}.png',
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "previewUrl": f"/api/projects/{project.name}/edits/{edit_id}/image",
    }
    with stage_record(project.parent, edits / edit_id) as staged:
        image.save(staged / "image.png", "PNG")
        (staged / "edit.json").write_text(json.dumps(edit, ensure_ascii=False), encoding="utf-8")
    return edit
