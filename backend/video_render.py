import logging
import subprocess
from pathlib import Path

import imageio_ffmpeg
from starlette.exceptions import HTTPException

from . import project_edits


LOG = logging.getLogger(__name__)
PREVIEW_SCALE = "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease"
POSTER_SCALE = "scale=w='min(720,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:out_range=full"
EVEN_DIMENSIONS = "pad=ceil(iw/2)*2:ceil(ih/2)*2"
DECODERS = "mov,matroska,webm"


def filters(settings: dict | None, *format_filters: str) -> str:
    look = project_edits.video_filter(settings) if settings is not None else ""
    return ",".join(part for part in (look, *format_filters) if part)


def run(source: Path, arguments: list[str], timeout: int, offset: int = 0) -> bytes:
    try:
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin",
            "-filter_threads", "1", "-threads", "2", "-protocol_whitelist", "file,pipe",
            "-format_whitelist", DECODERS,
        ]
        if offset:
            command += ["-ss", str(offset)]
        command += ["-i", str(source), *arguments]
        result = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise HTTPException(422, "This video took too long to process.") from error
    except (OSError, RuntimeError) as error:
        LOG.exception("Could not start the video encoder.")
        raise HTTPException(503, "The video encoder could not start.") from error
    if result.returncode:
        LOG.warning("Could not render video %s: %s", source.name, result.stderr[-2000:].decode(errors="replace"))
        raise HTTPException(422, "Could not process this video. Check that the original plays on this computer.")
    return result.stdout


def encode(
    source: Path, destination: Path, settings: dict | None = None, *, preview: bool = False,
) -> None:
    format_filters = (PREVIEW_SCALE, EVEN_DIMENSIONS) if preview else (EVEN_DIMENSIONS,)
    encode_args = [
        "-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
        "-vf", filters(settings, *format_filters),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23" if preview else "19",
        "-preset", "veryfast", "-threads", "4",
        "-c:a", "aac", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart",
        "-y", "-f", "mp4",
    ]
    run(source, [*encode_args, str(destination)], timeout=7200)
    if not destination.is_file() or not destination.stat().st_size:
        raise HTTPException(422, "No playable video was found in this file.")


def poster(source: Path, settings: dict | None = None) -> bytes:
    arguments = [
        "-map", "0:V:0", "-an", "-vf", filters(settings, POSTER_SCALE),
        "-frames:v", "1", "-threads", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "3",
        "-f", "image2pipe", "pipe:1",
    ]
    image = run(source, arguments, timeout=45, offset=1) or run(source, arguments, timeout=45)
    if not image:
        raise HTTPException(422, "No video frame could be displayed.")
    return image
