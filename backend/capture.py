"""Identify matching JPEG and Sony RAW files in a library or a project."""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from struct import error as StructError

from PIL import ExifTags, Image


def capture_fields(exif: Image.Exif) -> tuple:
    tags = ExifTags.Base
    capture = exif.get_ifd(ExifTags.IFD.Exif)
    return (
        exif.get(tags.Make), exif.get(tags.Model), capture.get(tags.DateTimeOriginal),
        capture.get(tags.SubsecTimeOriginal), capture.get(tags.OffsetTimeOriginal),
        capture.get(tags.BodySerialNumber),
    )


@lru_cache(maxsize=8192)
def capture_key(original: Path, stem: str) -> str | None:
    try:
        if original.suffix == ".arw":
            # ARW stores EXIF in a TIFF directory even though Pillow cannot open its RAW pixels.
            exif = Image.Exif()
            with original.open("rb") as file:
                exif.load_from_fp(file)
                fields = capture_fields(exif)
        else:
            with Image.open(original) as image:
                fields = capture_fields(image.getexif())
    except (OSError, ValueError, SyntaxError, TypeError, StructError, Image.DecompressionBombError):
        return None

    make, model, taken_at, *details = (
        value.strip().casefold() if isinstance(value, str) else "" for value in fields
    )
    if not make or not model or not re.fullmatch(r"\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}", taken_at):
        return None
    identity = json.dumps([stem.casefold(), make, model, taken_at, *details])
    return hashlib.sha256(identity.encode()).hexdigest()
