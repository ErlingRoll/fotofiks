import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
from base64 import b64encode
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unicodedata import category, normalize
from uuid import uuid4
from weakref import WeakValueDictionary

from anyio import CancelScope
from PIL import Image
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse

from . import develop, library_folders, navi_style, photo_overlay, project_edits, video_render


LOG = logging.getLogger(__name__)
STYLES = {"classic", "playful", "artsy"}
RAW_PREVIEW = "raw-preview.jpg"
_preview_locks = WeakValueDictionary()
_preview_locks_guard = Lock()
_files_guard = Lock()
_active_files: Counter[Path] = Counter()
_pending_cleanup: set[Path] = set()


def connect(project: Path) -> sqlite3.Connection:
    return sqlite3.connect(project / "items.sqlite3", timeout=120)


@contextmanager
def transaction(project: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(project)) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                source_id TEXT UNIQUE NOT NULL,
                position INTEGER NOT NULL,
                record TEXT NOT NULL
            )
        """)
        database.execute("""
            CREATE TABLE IF NOT EXISTS album_settings (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                cover_id TEXT NOT NULL
            )
        """)
        database.execute("BEGIN IMMEDIATE")
        yield database


def load_items(database: sqlite3.Connection) -> list[dict]:
    return [json.loads(record) for (record,) in database.execute("SELECT record FROM items ORDER BY position, id")]


def load_item(database: sqlite3.Connection, item_id: str) -> dict:
    entry = database.execute("SELECT record FROM items WHERE id = ?", (item_id,)).fetchone()
    if entry is None:
        raise HTTPException(404, "Project item not found.")
    return json.loads(entry[0])


def item_revision(item: dict) -> str:
    values = {key: value for key, value in item["adjustments"].items() if key != "preset"}
    if overlay := item.get("overlay"):
        values["overlay"] = overlay
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()[:24]


def display_item(item: dict) -> dict:
    base = f'/api/projects/{item["projectId"]}/items/{item["id"]}'
    revision = item_revision(item)
    return {
        **item,
        "folderId": item.get("folderId"),
        "overlay": item.get("overlay"),
        "previewUrl": f"{base}/preview?v={revision}",
        "thumbnailUrl": f"{base}/thumbnail?v={revision}",
        "originalUrl": f"{base}/original",
        "editedUrl": f"{base}/edited" if item['kind'] == 'image' else None,
    }


def list_items(project: Path) -> list[dict]:
    if not (project / "items.sqlite3").is_file():
        return []
    # A newly created database has no schema until the first writer initializes it.
    with closing(connect(project)) as database:
        if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'items'").fetchone():
            return []
        return [display_item(item) for item in load_items(database)]


def current_cover(database: sqlite3.Connection) -> str | None:
    if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'album_settings'").fetchone():
        return None
    result = database.execute('SELECT cover_id FROM album_settings WHERE singleton = 1').fetchone()
    return result[0] if result else None


def read_album_text(database: sqlite3.Connection) -> dict:
    if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'album_text'").fetchone():
        return {}
    return dict(database.execute("SELECT field, value FROM album_text"))


def save_album_text(project: Path, body: dict) -> dict:
    """Compare just the edited field so parallel edits to unrelated fields are safe."""
    field, item_id = body.get("field"), body.get("itemId")
    limits = {"countDisplay": 6, "albumTitle": 120, "introduction": 2000, "chapter": 120,
              "description": 1000, "title": 120, "caption": 1000}
    if (not isinstance(field, str) or field not in limits or "value" not in body
            or not isinstance(body.get("previous"), str)):
        raise HTTPException(400, "Choose an album text field to change.")
    header = field in ("albumTitle", "introduction", "countDisplay")
    if (header and item_id is not None) or (not header and not isinstance(item_id, str)):
        raise HTTPException(400, "Choose the correct album text field.")
    value = read_text({field: body["value"]}, field, limits[field])
    if field == "countDisplay" and value not in ("shown", "hidden"):
        raise HTTPException(400, "Choose whether to show the album count.")
    if field in ("albumTitle", "chapter") and (not value or "\n" in value):
        raise HTTPException(400, "Enter a heading on a single line.")
    with transaction(project) as database:
        if header:
            default = project_edits.read_record(project / "project.json")["name"] if field == "albumTitle" else ""
            current = read_album_text(database).get(field, "shown" if field == "countDisplay" else default)
        else:
            item = load_item(database, item_id)
            if field in ("chapter", "description") and not item.get("chapter"):
                raise HTTPException(409, "This chapter has changed. Reopen the preview.")
            current = item.get(field, "")
        if current != body["previous"] and current != value:
            raise HTTPException(409, "Text changed elsewhere. Copy your edit and reopen the preview.")
        if header:
            database.execute("CREATE TABLE IF NOT EXISTS album_text (field TEXT PRIMARY KEY, value TEXT NOT NULL)")
            database.execute("INSERT OR REPLACE INTO album_text VALUES (?, ?)", (field, value))
        else:
            item[field] = value
            database.execute("UPDATE items SET record = ? WHERE id = ?", (json.dumps(item, ensure_ascii=False), item_id))
    return {"value": value, "item": None if header else display_item(item)}


def album_contents(project: Path, *, text: dict | None = None) -> tuple[list[dict], str | None]:
    if not (project / 'items.sqlite3').is_file():
        return [], None
    with closing(connect(project)) as database, database:
        database.execute('BEGIN')
        if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'items'").fetchone():
            return [], None
        if text is not None:
            text.update(read_album_text(database))
        return [display_item(item) for item in load_items(database)], current_cover(database)


def get_cover(project: Path) -> str | None:
    if not (project / 'items.sqlite3').is_file():
        return None
    with closing(connect(project)) as database:
        return current_cover(database)


def set_cover(project: Path, item_id: object) -> str | None:
    if item_id is not None and not isinstance(item_id, str):
        raise HTTPException(400, 'Choose a photo from this project as the album cover.')
    with transaction(project) as database:
        write_cover(database, item_id)
    return item_id


def write_cover(database: sqlite3.Connection, item_id: str | None) -> None:
    if item_id is None:
        database.execute('DELETE FROM album_settings WHERE singleton = 1')
    else:
        item = load_item(database, item_id)
        if item['kind'] != 'image':
            raise HTTPException(400, 'Choose a photo as the album cover.')
        database.execute('INSERT OR REPLACE INTO album_settings VALUES (1, ?)', (item_id,))


def get_item(project: Path, item_id: str) -> dict:
    if not (project / "items.sqlite3").is_file():
        raise HTTPException(404, "Project item not found.")
    with closing(connect(project)) as database:
        if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'items'").fetchone():
            raise HTTPException(404, "Project item not found.")
        return display_item(load_item(database, item_id))


def original_path(project: Path, item: dict) -> Path:
    return project / "items" / item["id"] / f'original{item["extension"]}'


def list_folders(project: Path) -> list[dict]:
    with closing(connect(project)) as database:
        if not library_folders.has_table(database, "folders"):
            return []
        return [{"id": key, "parentId": parent or None, "name": name}
                for key, parent, name in database.execute("SELECT id, parent_id, name FROM folders ORDER BY name_key")]


def require_folder(database: sqlite3.Connection, key: object) -> str | None:
    if key is None:
        return None
    if not isinstance(key, str) or not library_folders.has_table(database, "folders") or not database.execute(
        "SELECT 1 FROM folders WHERE id = ?", (key,)
    ).fetchone():
        raise HTTPException(404, "Project folder not found.")
    return key


def create_folder(project: Path, body: dict) -> dict:
    with transaction(project) as database:
        parent = require_folder(database, body.get("parentId"))
        return library_folders.insert_folder(database, parent, body.get("name"))


def delete_folder(project: Path, key: str) -> None:
    with transaction(project) as database:
        require_folder(database, key)
        if database.execute("SELECT 1 FROM folders WHERE parent_id = ?", (key,)).fetchone() or any(
            item.get("folderId") == key for item in load_items(database)
        ):
            raise HTTPException(409, "Only empty folders can be deleted.")
        database.execute("DELETE FROM folders WHERE id = ?", (key,))


def revision(items: list[dict], cover: str | None) -> str:
    data = json.dumps([items, cover], sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def check_revision(database, expected):
    items = [display_item(item) for item in load_items(database)]
    if revision(items, current_cover(database)) != expected:
        raise HTTPException(409, "The project changed. Reload and ask Navi to select again.")
    return items


def add_items(project: Path, sources: list[tuple[dict, Path]], folder_id: object = None,
              *, after_item_id: object = None, expected_revision: str | None = None, finalize=None) -> dict:
    root = project / "items"
    published = []
    try:
        root.mkdir(exist_ok=True)
        with transaction(project) as database, TemporaryDirectory(dir=root) as temporary:
            if expected_revision is not None:
                check_revision(database, expected_revision)
            require_folder(database, folder_id)
            present = {row[0] for row in database.execute("SELECT source_id FROM items")}
            pending = []
            for source, original in sources:
                if source["id"] not in present:
                    pending.append((source, original))
                    present.add(source["id"])

            # Resolve the highlighted copy inside the write transaction. Folder
            # indices are relative to a filtered list and positions can have gaps.
            if after_item_id is None:
                position, = database.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM items").fetchone()
            else:
                if not isinstance(after_item_id, str):
                    raise HTTPException(400, "Choose a project item to insert after.")
                anchor = database.execute("SELECT position FROM items WHERE id = ?", (after_item_id,)).fetchone()
                if anchor is None:
                    raise HTTPException(409, "The selected copy is no longer in this project. Reload and select again.")
                position = anchor[0] + 1
                if pending:
                    database.execute("UPDATE items SET position = position + ? WHERE position >= ?",
                                     (len(pending), position))

            for source, original in pending:
                item = {
                    "id": uuid4().hex,
                    "projectId": project.name,
                    "folderId": folder_id,
                    "sourceId": source["id"],
                    "name": source["name"],
                    "extension": source["extension"],
                    "kind": source["kind"],
                    "size": source["size"],
                    "title": "",
                    "caption": "",
                    "style": "classic",
                    "adjustments": project_edits.DEFAULT_ADJUSTMENTS.copy(),
                }
                destination = original_path(project, item)
                staged = Path(temporary) / item["id"]
                staged.mkdir()
                shutil.copyfile(original, staged / destination.name)
                raw_preview = original.with_name(RAW_PREVIEW)
                if original.suffix == ".arw" and raw_preview.is_file():
                    shutil.copyfile(raw_preview, staged / RAW_PREVIEW)
                staged.rename(destination.parent)
                published.append(destination.parent)
                database.execute("INSERT INTO items VALUES (?, ?, ?, ?)", (
                    item["id"], item["sourceId"], position, json.dumps(item, ensure_ascii=False),
                ))
                position += 1
            if finalize is not None:
                # Placement and review receipts commit or roll back with the new copies.
                finalize(database, len(published))
            items = [display_item(item) for item in load_items(database)]
    except OSError as error:
        for directory in published:
            shutil.rmtree(directory, ignore_errors=True)
        LOG.warning("Could not copy media into project %s", project.name, exc_info=True)
        raise HTTPException(409, "Could not copy these files. Check that they are available and there is enough disk space.") from error
    except Exception:
        for directory in published:
            shutil.rmtree(directory, ignore_errors=True)
        raise
    return {"items": items, "added": len(published)}


def read_text(body: dict, key: str, limit: int) -> str:
    text = body[key]
    if not isinstance(text, str):
        raise HTTPException(400, f"Enter a {key} with up to {limit} characters.")
    text = normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").strip())
    if key == "title":
        text = " ".join(text.split())
    if len(text) > limit or any(character != "\n" and category(character) in ("Cc", "Cs") for character in text):
        raise HTTPException(400, f"Enter a {key} with up to {limit} characters.")
    return text


def read_changes(body: dict) -> dict:
    changes = {}
    for key, limit in (("title", 120), ("caption", 1000)):
        if key in body:
            changes[key] = read_text(body, key, limit)
    if "style" in body:
        style = body["style"]
        if not isinstance(style, str) or style not in STYLES:
            raise HTTPException(400, "Choose a valid text style.")
        changes["style"] = style
    if "adjustments" in body:
        changes["adjustments"] = project_edits.read_adjustments(body)
    return changes


def update_item(project: Path, item_id: str, body: dict) -> dict:
    changes = read_changes(body)
    if not changes and "overlay" not in body and "folderId" not in body:
        raise HTTPException(400, "Choose something to update.")
    with transaction(project) as database:
        item = load_item(database, item_id)
        if "folderId" in body:
            changes["folderId"] = require_folder(database, body["folderId"])
        if "overlay" in body:
            changes["overlay"] = photo_overlay.read_overlay(body["overlay"], item["kind"])
        if "naviSuggestion" in body:
            proposal = project_edits.read_adjustments({"adjustments": body["naviSuggestion"]})
            saved = {key: value for key, value in changes.items() if item.get(key) != value}
            navi_style.record(database, project, "Saved edit", navi_style.describe([saved], proposal))
        item.update(changes)
        database.execute("UPDATE items SET record = ? WHERE id = ?", (json.dumps(item, ensure_ascii=False), item_id))
    return display_item(item)


def reorder_items(project: Path, item_ids: object) -> list[dict]:
    if not isinstance(item_ids, list) or not all(isinstance(item_id, str) for item_id in item_ids):
        raise HTTPException(400, "Send the project items in their new order.")
    with transaction(project) as database:
        items = {item["id"]: item for item in load_items(database)}
        if len(item_ids) != len(items) or set(item_ids) != items.keys():
            raise HTTPException(409, "The project items changed. Reload the project and try again.")
        database.executemany("UPDATE items SET position = ? WHERE id = ?", enumerate(item_ids))
        return [display_item(items[item_id]) for item_id in item_ids]


def remove_item(project: Path, item_id: str) -> list[dict]:
    with transaction(project) as database:
        item = load_item(database, item_id)
        database.execute('DELETE FROM album_settings WHERE cover_id = ?', (item_id,))
        database.execute("DELETE FROM items WHERE id = ?", (item_id,))
        remaining = [display_item(other) for other in load_items(database)]
    with _files_guard:
        cleanup_when_idle(original_path(project, item).parent)
    return remaining


def pin_file(source: Path, destination: Path) -> None:
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def pin_items(project: Path, temporary: Path, *, expected_photos: list[dict] | None = None, text: dict | None = None):
    """Freeze sources and settings together, even if a copy is removed while a job runs."""
    originals = []
    with transaction(project) as database:
        cover_id = current_cover(database)
        if text is not None:
            text.update(read_album_text(database))
        items = load_items(database)
        if expected_photos is not None:
            items = [item for item in items if item["kind"] == "image"]
            if not items or [display_item(item) for item in items] != expected_photos:
                raise HTTPException(409, "Project photos changed. Reload the project and try again.")
        for item in items:
            source = original_path(project, item)
            folder = temporary / item["id"]
            folder.mkdir()
            pinned = folder / source.name
            pin_file(source, pinned)
            if expected_photos is not None and source.suffix == ".arw":
                preview = source.with_name(RAW_PREVIEW)
                if preview.is_file():
                    pin_file(preview, folder / RAW_PREVIEW)
            originals.append((display_item(item), pinned))
    return originals, cover_id


@contextmanager
def snapshot(project: Path, *, text: dict | None = None) -> Iterator[tuple[list[tuple[dict, Path]], str | None]]:
    with TemporaryDirectory(dir=project) as temporary:
        yield pin_items(project, Path(temporary), text=text)


def photo_preview_source(source: Path) -> Path:
    raw_preview = source.with_name(RAW_PREVIEW)
    if source.suffix == ".arw" and raw_preview.is_file():
        return raw_preview
    return source


def pin_source(project: Path, item: dict, temporary: Path, *, preview: bool = True) -> Path:
    original = original_path(project, item)
    with transaction(project) as database:
        load_item(database, item["id"])
        source = photo_preview_source(original) if preview else original
        pinned = temporary / source.name
        pin_file(source, pinned)
    return pinned


def render_draft(project: Path, item: dict, settings: dict, overlay: dict | None) -> tuple[bytes, str]:
    with TemporaryDirectory(dir=project) as temporary:
        source = pin_source(project, item, Path(temporary), preview=not (settings.keys() & develop.RANGES.keys()))
        if item["kind"] == "video":
            return video_render.poster(source, settings), "image/jpeg"
        output = BytesIO()
        with project_edits.render(source, settings, preview=True, overlay=overlay) as image:
            image.save(output, "PNG", compress_level=1)
        return output.getvalue(), "image/png"


def png_data_url(image: Image.Image) -> str:
    output = BytesIO()
    image.save(output, 'PNG', compress_level=1)
    return 'data:image/png;base64,' + b64encode(output.getvalue()).decode('ascii')


def render_photo_layers(project: Path, item: dict, settings: dict, overlay: dict | None) -> dict:
    if item['kind'] != 'image':
        raise HTTPException(400, 'Layered preview is available for photos.')
    with TemporaryDirectory(dir=project) as temporary:
        source = pin_source(project, item, Path(temporary), preview=not (settings.keys() & develop.RANGES.keys()))
        with project_edits.render(source, settings, preview=True) as image:
            result = {'url': png_data_url(image), 'width': image.width, 'height': image.height, 'caption': None}
            if overlay and (placement := photo_overlay.layout(*image.size, overlay)):
                badge, x, y, margin = placement
                with badge:
                    result['caption'] = {'url': png_data_url(badge), 'x': x, 'y': y, 'margin': margin,
                                         'width': badge.width, 'height': badge.height}
        return result


class EditedPhotoResponse(FileResponse):
    def __init__(self, path: Path, filename: str, temporary: TemporaryDirectory):
        super().__init__(path, filename=filename, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
        self.temporary = temporary

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await run_in_threadpool(self.temporary.cleanup)


def download_edited_photo(project: Path, item: dict) -> FileResponse:
    if item['kind'] != 'image':
        raise HTTPException(404, 'Only photos can be downloaded as an edited image.')
    temporary = TemporaryDirectory(dir=project, ignore_cleanup_errors=True)
    try:
        folder = Path(temporary.name)
        source = pin_source(project, item, folder, preview=False)
        rendered = project_edits.write_photo(source, folder / 'edited', item)
        return EditedPhotoResponse(rendered, f"{Path(item['name']).stem}-edited{rendered.suffix}", temporary)
    except BaseException:
        temporary.cleanup()
        raise


def preview_lock(path: Path):
    with _preview_locks_guard:
        lock = _preview_locks.get(path)
        if lock is None:
            lock = Lock()
            _preview_locks[path] = lock
        return lock


def cleanup_when_idle(path: Path) -> None:
    # Called with _files_guard held, including the check before deleting.
    directory = path.is_dir()
    if path in _active_files or (directory and any(file.parent == path for file in _active_files)):
        _pending_cleanup.add(path)
        return
    _pending_cleanup.discard(path)
    try:
        if directory:
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        # A file opened outside this process can still prevent removal on Windows.
        LOG.debug("Could not clean up project media %s", path.name, exc_info=True)


class MediaFileResponse(FileResponse):
    def __init__(self, path: Path, **options):
        super().__init__(path, **options)
        with _files_guard:
            if not path.is_file():
                raise HTTPException(404, "Project file not found.")
            _active_files[path] += 1

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with _files_guard:
                _active_files[self.path] -= 1
                if _active_files[self.path] == 0:
                    del _active_files[self.path]
                    for pending in (self.path, self.path.parent):
                        if pending in _pending_cleanup:
                            cleanup_when_idle(pending)


def prune_previews(path: Path, kind: str) -> None:
    with _files_guard:
        prior = sorted(
            (candidate for candidate in path.parent.glob(f"{kind}-*{path.suffix}") if candidate != path),
            key=lambda candidate: candidate.stat().st_mtime_ns,
            reverse=True,
        )
        for retained in [path, *prior[:1]]:
            _pending_cleanup.discard(retained)
        for expired in prior[1:]:
            cleanup_when_idle(expired)


def write_preview(source: Path, staged: Path, item: dict, thumbnail: bool) -> None:
    settings = item["adjustments"]
    if staged.suffix == ".jpg":
        staged.write_bytes(video_render.poster(source, settings))
    elif staged.suffix == ".mp4":
        video_render.encode(source, staged, settings, preview=True)
    else:
        with project_edits.render(source, settings, preview=True, overlay=item.get("overlay")) as image:
            if thumbnail:
                image.thumbnail((280, 280))
            image.save(staged, "PNG", compress_level=1)


def preview_response(
    project: Path, item: dict, *, thumbnail: bool = False,
    headers: dict | None = None, requested_revision: str | None = None,
) -> FileResponse:
    video = item["kind"] == "video"
    extension = (".jpg" if thumbnail else ".mp4") if video else ".png"
    kind = "thumbnail" if thumbnail else "preview"
    directory = original_path(project, item).parent
    media_type = {".jpg": "image/jpeg", ".mp4": "video/mp4", ".png": "image/png"}[extension]
    with preview_lock(directory / kind):
        while True:
            with transaction(project) as database:
                state = load_item(database, item["id"])
                revision = item_revision(state)
                path = directory / f"{kind}-{revision}{extension}"
                if requested_revision is not None and requested_revision != revision:
                    if re.fullmatch(r"[0-9a-f]{24}", requested_revision):
                        prior = directory / f"{kind}-{requested_revision}{extension}"
                        return MediaFileResponse(prior, media_type=media_type, headers=headers)
                    raise HTTPException(404, "Preview version not found.")
                if path.is_file():
                    prune_previews(path, kind)
                    return MediaFileResponse(path, media_type=media_type, headers=headers)
            with TemporaryDirectory(dir=project) as temporary:
                source = pin_source(project, item, Path(temporary),
                                    preview=not (state["adjustments"].keys() & develop.RANGES.keys()))
                staged = Path(temporary) / path.name
                write_preview(source, staged, state, thumbnail)
                with transaction(project) as database:
                    current = load_item(database, item["id"])
                    if item_revision(current) != revision:
                        continue
                    staged.replace(path)
                    prune_previews(path, kind)
                    return MediaFileResponse(path, media_type=media_type, headers=headers)


def library_video_preview(directory: Path, source: Path) -> Path:
    path = directory / "browser-preview.mp4"
    with preview_lock(path):
        if not path.is_file():
            with TemporaryDirectory(dir=directory) as temporary:
                staged = Path(temporary) / path.name
                video_render.encode(source, staged, preview=True)
                staged.replace(path)
    return path
