import hashlib
import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unicodedata import category, normalize
from uuid import uuid4

import anyio
from PIL import Image, ImageOps
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .capture import capture_key
from . import navi, navi_plan, navi_selection, navi_style, shoot_jobs, trip_captions
from . import turprep, album_update, album_export, library_folders, organization, photo_overlay, project_edits, project_media, sd_cards


ROOT = Path(__file__).resolve().parents[1]
LIBRARY = Path(os.environ.get("FOTOFIX_MEDIA_DIR") or "~/.local/share/fotofiks/media").expanduser().resolve()
DIST = ROOT / "dist"
LOG = logging.getLogger(__name__)
RAW_PREVIEW = "raw-preview.jpg"
RAW_PREVIEW_LOCK = Lock()
PREVIEW_ERRORS = (ImportError, OSError, ValueError, Image.DecompressionBombError)

IMAGES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
    ".arw": "image/jpeg",
}
VIDEOS = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}


def jpeg_preview(image: Image.Image, path: Path, size: int) -> None:
    # Let Pillow downsample JPEGs during decoding before any operation loads all pixels.
    image.thumbnail((size, size))
    ImageOps.exif_transpose(image, in_place=True)
    image.convert("RGB").save(path, "JPEG", quality=88)


def build_raw_preview(original: Path, preview: Path) -> None:
    import rawpy

    try:
        with rawpy.imread(str(original)) as raw:
            image = Image.fromarray(raw.postprocess(half_size=True, use_camera_wb=True))
            jpeg_preview(image, preview, 2400)
    except rawpy.LibRawError as error:
        raise ValueError("Could not decode this RAW image.") from error


def raw_preview(directory: Path) -> Path:
    preview = directory / RAW_PREVIEW
    if preview.is_file():
        return preview
    with RAW_PREVIEW_LOCK:
        if not preview.is_file():
            try:
                with TemporaryDirectory(dir=directory) as temporary:
                    staged = Path(temporary) / RAW_PREVIEW
                    build_raw_preview(directory / "original.arw", staged)
                    staged.replace(preview)
            except PREVIEW_ERRORS as error:
                LOG.warning("Could not generate a RAW preview for %s", directory.name, exc_info=True)
                raise HTTPException(422, "Could not generate a RAW preview.") from error
    return preview


def read_item(directory: Path) -> dict:
    return json.loads((directory / "item.json").read_text(encoding="utf-8"))


def library_item(item: dict, labels: dict, placements: dict, archived: set[str]) -> dict:
    item_id = item["id"]
    extension = item["extension"]
    return {
        **item,
        "archived": item_id in archived,
        **labels.get(item_id, {"albums": [], "tags": []}),
        "folderId": placements.get(item_id, item.get("folderId")),
        "captureKey": capture_key(LIBRARY / item_id / f"original{extension}", Path(item["name"]).stem)
        if extension in (".arw", ".jpg", ".jpeg") else None,
        "previewUrl": f"/api/media/{item_id}/preview" if extension == ".arw" else item["previewUrl"],
        **({"fallbackUrl": f"/api/media/{item_id}/browser-preview"} if extension in VIDEOS else {}),
    }


def save_import(staged: Path, item_id: str, name: str, extension: str, size: int, folder_id: str | None) -> dict:
    destination = LIBRARY / item_id
    with library_folders.write_transaction(LIBRARY) as database:
        library_folders.require_folder(LIBRARY, folder_id, database=database)
        if destination.exists():
            return {"item": read_item(destination), "duplicate": True}

    kind = "image" if extension in IMAGES else "video"
    original = staged / f"original{extension}"
    preview = original
    if extension == ".arw":
        preview = staged / RAW_PREVIEW
        try:
            build_raw_preview(original, preview)
        except PREVIEW_ERRORS:
            preview.unlink(missing_ok=True)
            LOG.warning("Could not generate a RAW preview for %s", item_id, exc_info=True)

    thumbnail = staged / "thumbnail.jpg"
    if kind == "image" and preview.is_file():
        try:
            with Image.open(preview) as image:
                jpeg_preview(image, thumbnail, 240)
        except (OSError, ValueError, Image.DecompressionBombError):
            thumbnail.unlink(missing_ok=True)

    item = {
        "id": item_id,
        "name": name,
        "extension": extension,
        "kind": kind,
        "size": size,
        "importedAt": datetime.now(timezone.utc).isoformat(),
        "folderId": folder_id,
        "previewUrl": f"/api/media/{item_id}/preview" if preview.is_file() else None,
        "thumbnailUrl": f"/api/media/{item_id}/thumbnail" if thumbnail.is_file() else None,
    }
    (staged / "item.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    with library_folders.write_transaction(LIBRARY) as database:
        library_folders.require_folder(LIBRARY, folder_id, database=database)
        if destination.exists():
            return {"item": read_item(destination), "duplicate": True}
        staged.rename(destination)
    return {"item": item, "duplicate": False}


def media_records():
    for path in LIBRARY.glob("*/item.json"):
        if re.fullmatch(r"[0-9a-f]{64}", path.parent.name):
            try:
                yield read_item(path.parent)
            except FileNotFoundError:
                # A concurrent delete may have moved this record to trash.
                continue


def list_media(_request: Request) -> JSONResponse:
    labels = organization.media_metadata(LIBRARY)
    placements = library_folders.placements(LIBRARY)
    archived = library_folders.archived_ids(LIBRARY)
    items = [library_item(item, labels, placements, archived) for item in media_records()]
    items.sort(key=lambda item: item["importedAt"], reverse=True)
    return JSONResponse(items)


def list_library_folders(_request: Request) -> JSONResponse:
    return JSONResponse(library_folders.list_folders(LIBRARY))


def create_folder(body: dict) -> dict:
    return library_folders.create_folder(LIBRARY, body.get("parentId"), body.get("name"))


async def create_library_folder(request: Request) -> JSONResponse:
    folder = await run_in_threadpool(create_folder, await library_folders.read_payload(request))
    return JSONResponse(folder, status_code=201)


def move_to_folder(body: dict) -> None:
    item_ids = requested_media_ids(body)
    if "folderId" not in body:
        raise HTTPException(400, "Choose a library folder.")
    with library_folders.write_transaction(LIBRARY) as database:
        folder_id = library_folders.require_folder(LIBRARY, body["folderId"], database=database)
        for item_id in item_ids:
            media_directory(item_id)
        library_folders.move_media(database, item_ids, folder_id)


async def move_library_media(request: Request) -> Response:
    await run_in_threadpool(move_to_folder, await library_folders.read_payload(request))
    return Response(status_code=204)


def requested_media_ids(body: dict) -> list[str]:
    item_ids = body.get("itemIds")
    if not isinstance(item_ids, list) or not item_ids or not all(isinstance(item_id, str) for item_id in item_ids):
        raise HTTPException(400, "Select at least one file.")
    return list(dict.fromkeys(item_ids))


def apply_archive(body: dict) -> None:
    item_ids = requested_media_ids(body)
    if type(body.get("archived")) is not bool:
        raise HTTPException(400, "Choose Archive or Restore.")
    with library_folders.write_transaction(LIBRARY) as database:
        for key in item_ids:
            media_directory(key)
        library_folders.set_archived(database, item_ids, body["archived"])


async def archive_library_media(request: Request) -> Response:
    await run_in_threadpool(apply_archive, await library_folders.read_payload(request))
    return Response(status_code=204)


def trash_library_entries(database: sqlite3.Connection, folders: list[dict], files: dict) -> None:
    directories = [media_directory(item_id) for item_id in files]
    trash = LIBRARY / ".trash" / uuid4().hex
    manifest = trash / "deleted.json"
    moved = []
    created = False
    try:
        trash.mkdir(parents=True)
        created = True
        manifest.write_text(json.dumps({"folders": folders, "media": files}, ensure_ascii=False), encoding="utf-8")
        for directory in directories:
            directory.rename(trash / directory.name)
            moved.append(directory)
        if library_folders.has_table(database, "media_placements"):
            database.executemany("DELETE FROM media_placements WHERE item_id = ?", ((item_id,) for item_id in files))
        labels_path = LIBRARY / "organization.sqlite3"
        if files and labels_path.is_file():
            database.execute("ATTACH DATABASE ? AS organization", (str(labels_path),))
            if database.execute("SELECT 1 FROM organization.sqlite_master WHERE name = 'photo_locations' AND type = 'table'").fetchone():
                database.executemany("DELETE FROM organization.photo_locations WHERE item_id = ?", ((item_id,) for item_id in files))
            if database.execute("SELECT 1 FROM organization.sqlite_master WHERE name = 'media_labels' AND type = 'table'").fetchone():
                database.executemany("DELETE FROM organization.media_labels WHERE item_id = ?", ((item_id,) for item_id in files))
        if folders:
            database.executemany("DELETE FROM folders WHERE id = ?", ((folder["id"],) for folder in folders))
        database.commit()
    except (OSError, sqlite3.Error) as error:
        # The write transaction still excludes imports, moves, and other deletes during rollback.
        LOG.warning("Could not move library entries to trash.", exc_info=True)
        restore_failed = False
        for directory in reversed(moved):
            try:
                (trash / directory.name).rename(directory)
            except OSError:
                restore_failed = True
                LOG.warning("Could not restore %s from library trash.", directory.name, exc_info=True)
        if restore_failed:
            raise HTTPException(409, "Could not complete the deletion. Some files could only be kept in Fotofix’s trash.") from error
        if created:
            try:
                manifest.unlink(missing_ok=True)
                trash.rmdir()
            except OSError:
                LOG.warning("Could not clean up the unused library trash entry.", exc_info=True)
        raise HTTPException(409, "Could not delete these entries. Close any files that are in use and try again.") from error


def delete_library_entries(body: dict, target_folder_id: str | None = None) -> dict:
    if "folderId" not in body:
        raise HTTPException(400, "Choose the open library folder.")
    with library_folders.write_transaction(LIBRARY) as database:
        current = library_folders.require_folder(LIBRARY, body["folderId"], database=database)
        placements = library_folders.read_placements(database)
        folders = []
        if target_folder_id is not None:
            folders = library_folders.subtree(LIBRARY, database, target_folder_id, current)
            folder_ids = {folder["id"] for folder in folders}
            items = [item for item in media_records()
                     if placements.get(item["id"], item.get("folderId")) in folder_ids]
        else:
            items = [read_item(media_directory(item_id)) for item_id in requested_media_ids(body)]
        files = {item["id"]: placements.get(item["id"], item.get("folderId")) for item in items}
        if target_folder_id is None and any(folder_id != current for folder_id in files.values()):
            raise HTTPException(409, "Only files in the open folder can be deleted.")
        if library_folders.has_table(database, "archived_media"):
            if folders and any(key in files for key, in database.execute("SELECT item_id FROM archived_media")):
                raise HTTPException(409, "This folder contains archived files. Move or restore them before deleting the folder.")
            library_folders.set_archived(database, list(files), False)
        trash_library_entries(database, folders, files)
        return {"folderIds": [folder["id"] for folder in folders], "itemIds": list(files)}


async def delete_library_media(request: Request) -> JSONResponse:
    return JSONResponse(await run_in_threadpool(delete_library_entries, await library_folders.read_payload(request)))


async def delete_library_folder(request: Request) -> JSONResponse:
    body = await library_folders.read_payload(request)
    return JSONResponse(await run_in_threadpool(delete_library_entries, body, request.path_params["folder_id"]))


@contextmanager
def import_staging():
    staging_root = LIBRARY / ".staging"
    staging_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=staging_root) as temporary:
        staged = Path(temporary) / "media"
        staged.mkdir()
        yield staged


def import_result(staged: Path, digest: str, name: str, extension: str, size: int, folder_id: str | None) -> JSONResponse:
    if size == 0:
        raise HTTPException(400, "This file is empty.")
    return import_response(save_import(staged, digest, name, extension, size, folder_id))


def import_response(item: dict) -> JSONResponse:
    digest = item["item"]["id"]
    labels = organization.media_metadata(LIBRARY, digest) if item["duplicate"] else {}
    placements = library_folders.placements(LIBRARY, item_id=digest) if item["duplicate"] else {}
    archived = library_folders.archived_ids(LIBRARY, item_id=digest) if item["duplicate"] else set()
    item["item"] = library_item(item["item"], labels, placements, archived)
    return JSONResponse(item, status_code=200 if item["duplicate"] else 201)


def existing_import(digest: str, folder_id: str | None) -> JSONResponse | None:
    # Confirm against the current library, even if a browser tab still has a deleted item.
    with library_folders.write_transaction(LIBRARY) as database:
        library_folders.require_folder(LIBRARY, folder_id, database=database)
        try:
            item = read_item(LIBRARY / digest)
        except FileNotFoundError:
            return None
    return import_response({"item": item, "duplicate": True})


def check_import(request: Request) -> JSONResponse:
    digest = request.query_params.get("digest", "")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise HTTPException(400, "Invalid file digest.")
    return existing_import(digest, request.query_params.get("folderId")) or JSONResponse(None)


async def import_media(request: Request) -> JSONResponse:
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send the original file as application/octet-stream.")

    name = request.query_params.get("name", "").replace("\\", "/").rsplit("/", 1)[-1]
    extension = Path(name).suffix.lower()
    if extension not in IMAGES and extension not in VIDEOS:
        raise HTTPException(415, "This file format is not supported.")

    folder_id = await run_in_threadpool(library_folders.require_folder, LIBRARY, request.query_params.get("folderId"))
    with import_staging() as staged:
        total = 0
        digest = hashlib.sha256()
        async with await anyio.open_file(staged / f"original{extension}", "wb") as output:
            async for chunk in request.stream():
                await output.write(chunk)
                digest.update(chunk)
                total += len(chunk)

        return await run_in_threadpool(import_result, staged, digest.hexdigest(), name, extension, total, folder_id)


def detected_cards() -> list[sd_cards.SdCard]:
    try:
        return sd_cards.connected_cards()
    except sd_cards.DetectionError as error:
        raise HTTPException(503, str(error)) from error


def list_sd_cards(request: Request) -> JSONResponse:
    selected = None
    if request is not None and request.method == "POST":
        # Browsers cannot send this custom header across origins without a preflight.
        selected = request.headers.get("x-fotofix-card", "")
        if not re.fullmatch(r"auto|linux-[0-9a-f]{64}", selected):
            raise HTTPException(400, "Invalid card selection.")
    try:
        extra = sd_cards.prepare_cards(selected) if selected else {}
    except sd_cards.DetectionError as error:
        raise HTTPException(503, str(error)) from error
    cards = detected_cards()
    return JSONResponse(
        {"supported": sd_cards.SUPPORTED, "cards": [card.display() for card in cards], **extra},
        headers={"Cache-Control": "no-store"},
    )


def selected_card(request: Request) -> sd_cards.SdCard:
    card_id = request.path_params["card_id"]
    matches = [card for card in detected_cards() if card.id == card_id]
    if not matches:
        raise HTTPException(410, "The selected SD card is disconnected.")
    if len(matches) > 1:
        raise HTTPException(409, "Multiple drives have this card's volume ID. Disconnect the other drive and retry.")
    return matches[0]


def list_sd_media(request: Request) -> JSONResponse:
    card = selected_card(request)
    return JSONResponse(sd_cards.card_media(card, IMAGES.keys() | VIDEOS.keys()))


def import_sd_media(request: Request) -> JSONResponse:
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Invalid SD card import request.")

    card = selected_card(request)
    try:
        source = sd_cards.media_file(card, request.query_params.get("path", ""))
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(404, "This file is unavailable on the SD card.") from error
    extension = source.suffix.lower()
    if extension not in IMAGES and extension not in VIDEOS:
        raise HTTPException(415, "This file format is not supported.")

    folder_id = library_folders.require_folder(LIBRARY, request.query_params.get("folderId"))
    try:
        with source.open("rb") as input_file:
            if request.query_params.get("checkFirst") == "1":
                # A matching size is only a hint. Verify every byte before skipping
                # a copy, then hash the actual staged bytes as usual on a miss.
                candidate = hashlib.file_digest(input_file, "sha256").hexdigest()
                existing = existing_import(candidate, folder_id)
                if existing is not None:
                    return existing
                input_file.seek(0)

            with import_staging() as staged:
                digest = hashlib.sha256()
                total = 0
                with (staged / f"original{extension}").open("wb") as output:
                    while chunk := input_file.read(1024 * 1024):
                        digest.update(chunk)
                        output.write(chunk)
                        total += len(chunk)
                return import_result(staged, digest.hexdigest(), source.name, extension, total, folder_id)
    except OSError as error:
        LOG.warning("Could not copy an SD card file.", exc_info=True)
        raise HTTPException(409, "Could not copy this file. Check the card connection and available disk space.") from error


def media_directory(item_id: str) -> Path:
    directory = LIBRARY / item_id
    if not re.fullmatch(r"[0-9a-f]{64}", item_id) or not (directory / "item.json").is_file():
        raise HTTPException(404, "Media item not found.")
    return directory


def apply_location(body: dict) -> None:
    if not isinstance(body, dict) or "location" not in body:
        raise HTTPException(400, "Provide a location or null to remove it.")
    ids = body.get("itemIds")
    if not isinstance(ids, list) or not ids or not all(isinstance(key, str) for key in ids):
        raise HTTPException(400, "Select at least one photo.")
    location = body["location"]
    if location is not None:
        for field, limit in (("lat", 90), ("lng", 180)):
            value = location.get(field) if isinstance(location, dict) else None
            if type(value) not in (int, float) or not -limit <= value <= limit:
                raise HTTPException(400, "Invalid latitude or longitude.")

    with library_folders.write_transaction(LIBRARY):
        for key in ids:
            if read_item(media_directory(key))["kind"] != "image":
                raise HTTPException(400, "Only photos can be geotagged.")
        organization.update_locations(LIBRARY, ids, location)


async def change_location(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(400, "Invalid location request.") from error
    await run_in_threadpool(apply_location, body)
    return JSONResponse({"ok": True})


async def change_media_labels(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(400, "Invalid organization request.") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Invalid organization request.")

    item_ids = body.get("itemIds")
    kind = body.get("kind")
    action = body.get("action")
    name = body.get("name")
    if not isinstance(item_ids, list) or not item_ids or not all(isinstance(item_id, str) for item_id in item_ids):
        raise HTTPException(400, "Select at least one file.")
    if kind not in ("album", "tag") or action not in ("add", "remove") or not isinstance(name, str):
        raise HTTPException(400, "Choose an album or tag to add or remove.")
    name = normalize("NFC", " ".join(name.split()))
    if not 1 <= len(name) <= 64 or any(category(character) in ("Cc", "Cs") for character in name):
        raise HTTPException(400, "Enter a name between 1 and 64 characters.")

    labels = await run_in_threadpool(apply_media_labels, list(dict.fromkeys(item_ids)), kind, action, name)
    return JSONResponse(labels)


def apply_media_labels(item_ids: list[str], kind: str, action: str, name: str) -> dict:
    with library_folders.write_transaction(LIBRARY):
        for item_id in item_ids:
            media_directory(item_id)
        return organization.update_labels(LIBRARY, item_ids, kind, action, name)


def get_media(request: Request) -> FileResponse:
    directory = media_directory(request.path_params["item_id"])
    variant = request.path_params["variant"]

    extension = read_item(directory)["extension"]
    if variant == "thumbnail":
        path, media_type = directory / "thumbnail.jpg", "image/jpeg"
    elif variant == "preview" and extension == ".arw":
        path, media_type = raw_preview(directory), "image/jpeg"
    elif variant == "preview":
        path = directory / f"original{extension}"
        media_type = (IMAGES if extension in IMAGES else VIDEOS)[extension]
    elif variant == "browser-preview" and extension in VIDEOS:
        path = project_media.library_video_preview(directory, directory / f"original{extension}")
        media_type = "video/mp4"
    else:
        raise HTTPException(404, "Preview not found.")

    if not path.is_file():
        raise HTTPException(404, "Preview not found.")
    return FileResponse(path, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})


def list_projects(_request: Request) -> JSONResponse:
    projects = project_edits.list_records(LIBRARY / ".projects", "project.json")
    projects.sort(key=lambda project: (project["name"].casefold(), project["id"]))
    return JSONResponse(projects)


async def create_project(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    project = await run_in_threadpool(project_edits.create_project, LIBRARY / ".projects", body.get("name"))
    return JSONResponse(project, status_code=201)


def requested_project(request: Request) -> Path:
    return project_edits.project_directory(LIBRARY / ".projects", request.path_params["project_id"])


def list_project_edits(request: Request) -> JSONResponse:
    edits = project_edits.list_records(requested_project(request) / "edits", "edit.json")
    edits.sort(key=lambda edit: edit["createdAt"], reverse=True)
    return JSONResponse(edits)


def edit_source(body: dict) -> tuple[Path, dict, dict]:
    source_id = body.get("sourceId")
    if not isinstance(source_id, str):
        raise HTTPException(400, "Select an image to edit.")
    directory = media_directory(source_id)
    item = read_item(directory)
    if item["extension"] not in IMAGES:
        raise HTTPException(415, "Select an image to edit.")
    source = directory / f'original{item["extension"]}'
    return source, item, project_edits.read_adjustments(body)


def render_edit_preview(request: Request, body: dict) -> Response:
    requested_project(request)
    source, _, settings = edit_source(body)
    if source.suffix == ".arw":
        source = raw_preview(source.parent)
    output = BytesIO()
    project_edits.render(source, settings, preview=True).save(output, "PNG", compress_level=1)
    return Response(output.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


async def preview_project_edit(request: Request) -> Response:
    body = await project_edits.read_payload(request)
    return await run_in_threadpool(render_edit_preview, request, body)


def save_project_edit(request: Request, body: dict) -> dict:
    project = requested_project(request)
    source, item, settings = edit_source(body)
    return project_edits.save_edit(project, item, source, settings)


async def create_project_edit(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    edit = await run_in_threadpool(save_project_edit, request, body)
    return JSONResponse(edit, status_code=201)


def get_project_edit(request: Request) -> FileResponse:
    path = project_edits.edit_image(requested_project(request), request.path_params["edit_id"])
    return FileResponse(path, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


def list_project_folders(request: Request) -> JSONResponse:
    return JSONResponse(project_media.list_folders(requested_project(request)))


async def create_project_folder(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    folder = await run_in_threadpool(project_media.create_folder, requested_project(request), body)
    return JSONResponse(folder, status_code=201)


def delete_project_folder(request: Request) -> JSONResponse:
    project_media.delete_folder(requested_project(request), request.path_params["folder_id"])
    return JSONResponse({})


def list_project_items(request: Request) -> JSONResponse:
    return JSONResponse(project_media.list_items(requested_project(request)))


def add_project_items(project: Path, source_ids: list[str], folder_id: object = None,
                      after_item_id: object = None) -> dict:
    sources = []
    for source_id in dict.fromkeys(source_ids):
        directory = media_directory(source_id)
        item = read_item(directory)
        sources.append((item, directory / f'original{item["extension"]}'))
    return project_media.add_items(project, sources, folder_id, after_item_id=after_item_id)


async def create_project_items(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    source_ids = body.get("sourceIds")
    if not isinstance(source_ids, list) or not source_ids or not all(isinstance(item_id, str) for item_id in source_ids):
        raise HTTPException(400, "Choose at least one photo or video to add.")
    result = await run_in_threadpool(add_project_items, requested_project(request), source_ids,
                                     body.get("folderId"), body.get("afterItemId"))
    return JSONResponse(result, status_code=201 if result["added"] else 200)


async def reorder_project_items(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    items = await run_in_threadpool(project_media.reorder_items, requested_project(request), body.get("itemIds"))
    return JSONResponse(items)


async def update_project_item(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    item = await run_in_threadpool(project_media.update_item, requested_project(request), request.path_params["item_id"], body)
    return JSONResponse(item)


def delete_project_item(request: Request) -> JSONResponse:
    return JSONResponse(project_media.remove_item(requested_project(request), request.path_params["item_id"]))


def render_item_draft(project: Path, item_id: str, body: dict, layers: bool) -> Response:
    item = project_media.get_item(project, item_id)
    settings = project_edits.read_adjustments(body)
    overlay = photo_overlay.read_overlay(body.get("overlay", item["overlay"]), item["kind"])
    if layers:
        return JSONResponse(project_media.render_photo_layers(project, item, settings, overlay),
                            headers={"Cache-Control": "no-store"})
    data, media_type = project_media.render_draft(project, item, settings, overlay)
    return Response(data, media_type=media_type, headers={"Cache-Control": "no-store"})


async def preview_project_item_draft(request: Request) -> Response:
    body = await project_edits.read_payload(request)
    layers = request.query_params.get('layers') == '1'
    return await run_in_threadpool(render_item_draft, requested_project(request), request.path_params["item_id"], body, layers)


async def navi_preferences(request: Request) -> JSONResponse:
    update = await project_edits.read_payload(request) if request.method == "PUT" else None
    style = await run_in_threadpool(navi_style.preferences, requested_project(request), update)
    return JSONResponse(style, headers={"Cache-Control": "no-store"})


async def reject_navi_edit(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    await run_in_threadpool(navi_plan.reject, requested_project(request), body)
    return JSONResponse({})


async def shoot_album(request: Request) -> JSONResponse:
    return await shoot_jobs.endpoint(request, LIBRARY)


async def update_album(request: Request) -> Response:
    return await album_update.endpoint(request, requested_project(request), LIBRARY, media_records)


async def select_photos(request: Request) -> JSONResponse:
    return await navi_selection.endpoint(request, requested_project(request), LIBRARY)


async def caption_trip(request: Request) -> JSONResponse:
    return await trip_captions.endpoint(requested_project(request), request)


async def ask_navi(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    plan = await navi.suggest(requested_project(request), body, request)
    return JSONResponse(plan, headers={"Cache-Control": "no-store"})


async def apply_navi_plan(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    result = await run_in_threadpool(navi_plan.apply_plan, requested_project(request), body)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def get_project_item_file(request: Request) -> FileResponse:
    project = requested_project(request)
    item = project_media.get_item(project, request.path_params["item_id"])
    variant = request.path_params["variant"]
    headers = {"X-Content-Type-Options": "nosniff"}
    if variant == 'edited':
        return project_media.download_edited_photo(project, item)
    if variant == "original":
        path = project_media.original_path(project, item)
        return project_media.MediaFileResponse(path, media_type="application/octet-stream", filename=item["name"], headers=headers)
    if variant not in ("preview", "thumbnail"):
        raise HTTPException(404, "Preview not found.")
    headers["Cache-Control"] = "no-cache"
    return project_media.preview_response(
        project, item, thumbnail=variant == "thumbnail", headers=headers,
        requested_revision=request.query_params.get("v"),
    )


def view_album(request: Request) -> Response:
    return album_export.album_preview(requested_project(request), editor=request.query_params.get("editor") == "1")


async def update_album_text(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    result = await run_in_threadpool(project_media.save_album_text, requested_project(request), body)
    return JSONResponse(result)


def get_album_cover(request: Request) -> JSONResponse:
    return JSONResponse({'coverItemId': project_media.get_cover(requested_project(request))})


async def update_album_cover(request: Request) -> JSONResponse:
    body = await project_edits.read_payload(request)
    if 'coverItemId' not in body:
        raise HTTPException(400, 'Choose an album cover or clear it.')
    cover = await run_in_threadpool(project_media.set_cover, requested_project(request), body['coverItemId'])
    return JSONResponse({'coverItemId': cover})


def get_album_asset(request: Request) -> Response:
    return album_export.album_asset(requested_project(request), request.path_params["asset_id"])


def turprep_layout(request: Request) -> JSONResponse:
    return JSONResponse(album_export.book_layout(requested_project(request)), headers=album_export.NO_CACHE)


def turprep_captions(request: Request) -> JSONResponse:
    rows = turprep.caption_rows(requested_project(request))
    return JSONResponse(rows, headers=album_export.NO_CACHE)


async def review_trip_dates(request: Request) -> JSONResponse:
    options = await project_edits.read_payload(request)
    data = await run_in_threadpool(turprep.review, requested_project(request), options)
    return JSONResponse(data, headers=album_export.NO_CACHE)


async def export_trip_days(request: Request) -> JSONResponse:
    plan = await project_edits.read_payload(request)
    return await run_in_threadpool(album_export.start_export, requested_project(request),
                                   quality=request.query_params.get("quality", "full"), trip_plan=plan)


def start_album_export(request: Request) -> Response:
    return album_export.start_export(requested_project(request), quality=request.query_params.get("quality", "full"))


def album_export_status(request: Request) -> Response:
    return album_export.export_status(requested_project(request), request.path_params["export_id"])


def download_album_export(request: Request) -> Response:
    return album_export.download_export(requested_project(request), request.path_params["export_id"], request.query_params.get("day"))


def home(_request: Request) -> FileResponse:
    index = DIST / "index.html"
    if not index.is_file():
        raise HTTPException(404, "Build the frontend with npm run build or use npm run dev.")
    return FileResponse(index, media_type="text/html")


async def http_error(_request: Request, error: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)


routes = [
    Route("/api/media", list_media),
    Route("/api/media", import_media, methods=["POST"]),
    Route("/api/media/check", check_import, methods=["POST"]),
    Route("/api/media", delete_library_media, methods=["DELETE"]),
    Route("/api/media/folders", list_library_folders),
    Route("/api/media/folders", create_library_folder, methods=["POST"]),
    Route("/api/media/folders/{folder_id}", delete_library_folder, methods=["DELETE"]),
    Route("/api/media/archive", archive_library_media, methods=["PATCH"]),
    Route("/api/media/folder", move_library_media, methods=["PATCH"]),
    Route("/api/media/location", change_location, methods=["PATCH"]),
    Route("/api/media/labels", change_media_labels, methods=["PATCH"]),
    Route("/api/media/{item_id}/{variant}", get_media),
    Route("/api/navi/album", shoot_album, methods=["GET", "POST", "DELETE"]),
    Route("/api/projects", list_projects),
    Route("/api/projects", create_project, methods=["POST"]),
    Route("/api/projects/{project_id}/preview", preview_project_edit, methods=["POST"]),
    Route("/api/projects/{project_id}/edits", list_project_edits),
    Route("/api/projects/{project_id}/edits", create_project_edit, methods=["POST"]),
    Route("/api/projects/{project_id}/edits/{edit_id}/image", get_project_edit),
    Route("/api/projects/{project_id}/folders", list_project_folders),
    Route("/api/projects/{project_id}/folders", create_project_folder, methods=["POST"]),
    Route("/api/projects/{project_id}/folders/{folder_id}", delete_project_folder, methods=["DELETE"]),
    Route("/api/projects/{project_id}/items", list_project_items),
    Route("/api/projects/{project_id}/items", create_project_items, methods=["POST"]),
    Route("/api/projects/{project_id}/items/order", reorder_project_items, methods=["PATCH"]),
    Route("/api/projects/{project_id}/items/{item_id}", update_project_item, methods=["PATCH"]),
    Route("/api/projects/{project_id}/items/{item_id}", delete_project_item, methods=["DELETE"]),
    Route("/api/projects/{project_id}/items/{item_id}/preview", preview_project_item_draft, methods=["POST"]),
    Route("/api/projects/{project_id}/navi", ask_navi, methods=["POST"]),
    Route("/api/projects/{project_id}/navi/update", update_album, methods=["GET", "POST", "PATCH", "DELETE"]),
    Route("/api/projects/{project_id}/navi/selection", select_photos, methods=["GET", "POST", "PATCH", "DELETE", "PUT"]),
    Route("/api/projects/{project_id}/navi/trip", caption_trip, methods=["POST"]),
    Route("/api/projects/{project_id}/navi/style", navi_preferences, methods=["GET", "PUT"]),
    Route("/api/projects/{project_id}/navi/reject", reject_navi_edit, methods=["POST"]),
    Route("/api/projects/{project_id}/navi/apply", apply_navi_plan, methods=["POST"]),
    Route("/api/projects/{project_id}/items/{item_id}/{variant}", get_project_item_file),
    Route("/api/projects/{project_id}/album/preview", view_album),
    Route("/api/projects/{project_id}/album/text", update_album_text, methods=["PATCH"]),
    Route("/api/projects/{project_id}/album/cover", get_album_cover),
    Route("/api/projects/{project_id}/album/cover", update_album_cover, methods=['PATCH']),
    Route("/api/projects/{project_id}/album/assets/{asset_id}", get_album_asset),
    Route("/api/projects/{project_id}/album/turprep/layout", turprep_layout),
    Route("/api/projects/{project_id}/album/turprep/captions", turprep_captions),
    Route("/api/projects/{project_id}/album/turprep/review", review_trip_dates, methods=["POST"]),
    Route("/api/projects/{project_id}/album/turprep/export", export_trip_days, methods=["POST"]),
    Route("/api/projects/{project_id}/album/export", start_album_export, methods=["POST"]),
    Route("/api/projects/{project_id}/album/export/{export_id}", album_export_status),
    Route("/api/projects/{project_id}/album/export/{export_id}/download", download_album_export),
    Route("/api/sd-cards", list_sd_cards, methods=["GET", "POST"]),
    Route("/api/sd-cards/{card_id}/media", list_sd_media),
    Route("/api/sd-cards/{card_id}/import", import_sd_media, methods=["POST"]),
    Route("/", home),
]
if (DIST / "assets").is_dir():
    routes.append(Mount("/assets", StaticFiles(directory=DIST / "assets")))

app = Starlette(routes=routes, exception_handlers={HTTPException: http_error})
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
