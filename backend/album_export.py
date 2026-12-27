import logging
import re
from base64 import b64encode
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from threading import Lock, Thread, Timer
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image
from anyio import CancelScope
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, HTMLResponse, JSONResponse

from . import turprep, album_book, project_edits, project_media, video_render


LOG = logging.getLogger(__name__)
TEMPLATE = Template(Path(__file__).with_name("album.html").read_text(encoding="utf-8"))
VIEWER_SCRIPT = Path(__file__).with_name("album_viewer.js").read_text(encoding="utf-8").strip()
VIEWER_HASH = b64encode(sha256(VIEWER_SCRIPT.encode("utf-8")).digest()).decode("ascii")
EDITOR_SCRIPT = Path(__file__).with_name("album_editor.js").read_text(encoding="utf-8").strip()
EDITOR_HASH = b64encode(sha256(EDITOR_SCRIPT.encode("utf-8")).digest()).decode("ascii")
STYLES = {"classic", "playful", "artsy"}
QUALITIES = {"full", "preview"}
JOB_LIFETIME = 3600
MAX_JOBS = 4
NO_CACHE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
ALBUM_SECURITY = {
    **NO_CACHE,
    "Content-Security-Policy": (
        "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; "
        f"script-src 'sha256-{VIEWER_HASH}' 'sha256-{EDITOR_HASH}'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    ),
}


def caption(item: dict) -> str:
    title = f'<h2>{escape(item["title"])}</h2>' if item["title"] else ""
    description = f'<p>{escape(item["caption"])}</p>' if item["caption"] else ""
    return f"<figcaption>{title}{description}</figcaption>" if title or description else ""


def dimensions(item, source, *, rendered=False):
    if item["kind"] != "image":
        return ""
    try:
        with Image.open(project_media.photo_preview_source(source)) as photo:
            w, h = photo.size
            if not rendered:
                settings = item["adjustments"]
                if (photo.getexif().get(274, 1) in (5, 6, 7, 8)) != bool(settings["rotation"] % 180):
                    w, h = h, w
                w, h = project_edits.CROP_RATIOS[settings["crop"]] or (w, h)
        return f' width="{w}" height="{h}"'
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return ""


def figure(item: dict, source: str, poster: str | None = None, size="") -> str:
    url = escape(source, quote=True)
    label = item["title"] or item["name"]
    overlay_text = (item.get("overlay") or {}).get("text")
    if overlay_text and overlay_text != label:
        label = f"{label} — {overlay_text}"
    label = escape(label, quote=True)
    if item["kind"] == "video":
        poster_attribute = f' poster="{escape(poster, quote=True)}"' if poster else ""
        media = (
            f'<video src="{url}" aria-label="{label}" preload="none" playsinline controls{poster_attribute}>'
            "Your browser could not play this video.</video>"
        )
    else:
        action = f"Vis {label} i fullskjerm" if item.get("language") == "nb" else f"View {label} full screen"
        media = (
            f'<a class="album-photo" href="{url}" data-album-photo aria-label="{action}">'
            f'<img src="{url}" alt="{label}"{size} loading="lazy" decoding="async"></a>'
        )
    style = item["style"] if item["style"] in STYLES else "classic"
    # Keep the project item's identity across edits, reordering and export qualities.
    media_id = escape(item["id"], quote=True)
    return f'<figure class="{style}" data-fotofiks-id="{media_id}">{media}{caption(item)}</figure>'


def album_count(items, design, nb):
    count = len(items)
    if not design:
        noun = "item" if count == 1 else "items"
    else:
        noun = "photo" if count == 1 else "photos"
        if any(item["kind"] == "video" for item in items):
            noun = "items"
        if nb:
            noun = {"items": "elementer", "photo": "bilde", "photos": "bilder"}[noun]
    return f"{count} {noun}"


def spread_layout(group):
    layout = group[0].get("layout")
    if layout in ("panorama", "opener", "feature", "details") and len(group) == album_book.SIZES[layout]:
        return layout
    return ""


def book_layout(project: Path) -> dict:
    """Only saved book structure and text. Images and captions stay in Turprep."""
    text = {}
    items, cover = project_media.album_contents(project, text=text)
    if not items:
        raise HTTPException(400, "Add photos before exporting the layout.")
    design = album_book.theme(items)
    nb = any(item.get("language") == "nb" for item in items)
    pages = []
    for group in album_book.spreads(items):
        for index, item in enumerate(group):
            first = design and index == 0
            chapter = item.get("chapter", "") if first else ""
            pages.append(dict(
                id=item["id"], style=item["style"] if item["style"] in STYLES else "classic",
                span=len(group) if first else 0, layout=spread_layout(group) if first else "",
                chapter=chapter, description=item.get("description", "") if chapter else "",
            ))
    return dict(
        format="fotofiks-book-v1", title=text.get("albumTitle", project_name(project)),
        introduction=text.get("introduction", ""), cover=cover, items=pages,
        theme="book " + " ".join(design) if design else "",
        count="" if text.get("countDisplay") == "hidden" else album_count(items, design, nb),
    )


def gallery(title: str, figures: list[str], cover_url: str | None = None, *, items: list[dict],
            introduction: str = "", editor: bool = False, show_count: bool = True) -> str:
    design = album_book.theme(items)
    nb = any(i.get("language") == "nb" for i in items)
    classes = ""
    if design:
        palette, typography = design
        classes = f"book {palette} {typography}"
    if design:
        summary = f'<p>{album_count(items, design, nb)}</p>'
        blocks = []
        chapter = 0
        offset = 0
        for group in album_book.spreads(items):
            if heading := group[0].get("chapter"):
                chapter += 1
                blocks.append(f'<h2 class="chapter"><span>{chapter:02}</span>{escape(heading)}</h2>')
                if description := group[0].get("description"):
                    blocks.append(f'<div class="description">{escape(description)}</div>')
            end = offset + len(group)
            layout = spread_layout(group)
            modifier = f" {layout}" if layout else ""
            blocks.append(f'<div class="spread spread-{len(group)}{modifier}">' + "".join(figures[offset:end]) + "</div>")
            offset = end
        body = "".join(blocks)
    elif figures:
        summary = f"<p>{album_count(items, design, nb)}</p>"
        body = '<div class="gallery">' + "\n".join(figures) + "</div>"
    else:
        summary = ""
        body = '<p class="empty">Add photos or videos to see your album here.</p>'
    if summary and not show_count:
        # Keep the localized count available to turn back on in the editor only.
        summary = summary.replace("<p>", "<p hidden>") if editor else ""
    cover = ''
    if cover_url:
        url = escape(cover_url, quote=True)
        action = "Vis forsidebildet i fullskjerm" if nb else "View cover photo full screen"
        cover = (f'<div class="album-cover"><a class="album-photo" href="{url}" data-cover-photo '
                 f'aria-label="{action}"><img src="{url}" alt=""></a></div>')
    template = TEMPLATE
    if nb:
        source = TEMPLATE.template
        for original, translation in (('lang="en"', 'lang="nb"'), ("Full-screen photo viewer", "Bildevisning"),
                                      ("Previous photo", "Forrige bilde"), ("Next photo", "Neste bilde"),
                                      ("This photo could not be loaded.", "Kunne ikke laste bildet."), (">Close<", ">Lukk<")):
            source = source.replace(original, translation)
        template = Template(source)
    intro = f'<div class="introduction">{escape(introduction)}</div>' if introduction else ""
    return template.substitute(classes=classes, title=escape(title), summary=summary, introduction=intro,
                               cover=cover, gallery=body, viewer=VIEWER_SCRIPT,
                               editor=f"<script>{EDITOR_SCRIPT}</script>" if editor else "")


def project_name(project: Path) -> str:
    return project_edits.read_record(project / "project.json")["name"]


def album_preview(project: Path, *, editor: bool = False) -> HTMLResponse:
    base = f"/api/projects/{project.name}/album/assets"
    text = {}
    items, cover_id = project_media.album_contents(project, text=text)
    figures = [
        figure(item, f"{base}/{item['id']}", item.get("thumbnailUrl"),
               dimensions(item, project_media.original_path(project, item)))
        for item in items
    ]
    return HTMLResponse(gallery(text.get("albumTitle", project_name(project)), figures,
                                f'{base}/{cover_id}' if cover_id else None, items=items,
                                introduction=text.get("introduction", ""), editor=editor,
                                show_count=text.get("countDisplay") != "hidden"), headers=ALBUM_SECURITY)


def album_asset(project: Path, asset_id: str) -> FileResponse:
    item = project_media.get_item(project, asset_id)
    return project_media.preview_response(project, item, headers=NO_CACHE)


@dataclass
class ExportJob:
    id: str
    project: Path
    quality: str
    dates: dict | None = None
    days: list | None = None
    introduction: str = ""
    show_count: bool = True
    total: int = 0
    completed: int = 0
    state: str = "queued"
    error: str | None = None
    folder: TemporaryDirectory | None = None
    filename: str = "album.zip"
    expires_at: float = 0
    downloads: int = 0
    timer: Timer | None = None

    def report(self) -> dict:
        result = {
            "id": self.id, "state": self.state, "quality": self.quality,
            "completed": self.completed, "total": self.total,
        }
        if self.state == "ready" and self.days:
            result["days"] = self.days
        if self.error:
            result["error"] = self.error
        return result


JOBS: dict[str, ExportJob] = {}
JOBS_LOCK = Lock()


def remove_job(job: ExportJob) -> None:
    JOBS.pop(job.id)
    if job.timer:
        job.timer.cancel()
    if job.folder:
        job.folder.cleanup()


def expire_job(job_id: str) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job and not job.downloads:
            remove_job(job)


def release_download(job: ExportJob) -> None:
    with JOBS_LOCK:
        job.downloads -= 1
        if not job.downloads and job.expires_at <= monotonic():
            remove_job(job)


def reserve_export(project: Path, quality: str) -> ExportJob:
    with JOBS_LOCK:
        if any(job.state in ("queued", "running") for job in JOBS.values()):
            raise HTTPException(409, "An album is already being exported. Try again when it finishes.")
        if len(JOBS) >= MAX_JOBS:
            oldest = next((job for job in JOBS.values() if not job.downloads), None)
            if oldest is None:
                raise HTTPException(409, "Album downloads are in progress. Try again when one finishes.")
            remove_job(oldest)
        job = ExportJob(uuid4().hex, project, quality)
        JOBS[job.id] = job
        return job


def archive_media(archive: ZipFile, folder: Path, item: dict, source: Path, index: int, *, preview: bool) -> tuple[str, str]:
    basename = f"media/{index:03}"
    poster_url = None
    if item["kind"] == "video":
        url = f"{basename}.mp4"
        target = folder / "render.mp4"
        video_render.encode(source, target, item["adjustments"], preview=preview)
        poster_url = f"{basename}-poster.jpg"
        archive.writestr(poster_url, video_render.poster(target))
    else:
        target = project_edits.write_photo(source, folder / 'render', item, preview=preview)
        url = basename + target.suffix
    archive.write(target, url)
    size = dimensions(item, target, rendered=True)
    target.unlink()
    return figure(item, url, poster_url, size), url


def write_archive(
    folder: Path, title: str, snapshot: list[tuple[dict, Path]], cover_id: str | None, job: ExportJob,
) -> None:
    figures = []
    items = [item for item, _ in snapshot]
    media = {}
    cover_url = None
    with ZipFile(folder / "album.zip", "w") as archive:
        for index, (item, source) in enumerate(snapshot, 1):
            try:
                markup, url = archive_media(archive, folder, item, source, index, preview=job.quality == "preview")
                figures.append(markup)
                media[item["id"]] = url
                if item['id'] == cover_id:
                    cover_url = url
            except HTTPException as error:
                raise HTTPException(error.status_code, f'{item["name"]}: {error.detail}') from error
            with JOBS_LOCK:
                job.completed = index
        archive.writestr("index.html", gallery(title, figures, cover_url, items=items,
                                                introduction=job.introduction, show_count=job.show_count))
        if album_book.theme(items) and all(item["kind"] == "image" for item in items):
            target = folder / "book.pdf"
            album_book.write_pdf(archive, target, title, items, cover_id, media, introduction=job.introduction)
            archive.write(target, "book.pdf")
            target.unlink()


def build_export(
    job: ExportJob, title: str, snapshot: list[tuple[dict, Path]], cover_id: str | None, resources: ExitStack,
) -> None:
    with JOBS_LOCK:
        job.state = "running"
    folder = None
    message = None
    try:
        with resources:
            folder = TemporaryDirectory(prefix="fotofix-album-", ignore_cleanup_errors=True)
            if job.dates:
                def progress():
                    with JOBS_LOCK:
                        job.completed += 1
                job.days = turprep.write_days(Path(folder.name), title, snapshot, cover_id, job, archive_media, progress)
            else:
                write_archive(Path(folder.name), title, snapshot, cover_id, job)
    except HTTPException as error:
        message = str(error.detail)
    except Exception:
        LOG.exception("Could not export album for project %s", job.project.name)
        message = "Could not build this album. Check available disk space and try again."
    if message and folder:
        folder.cleanup()
        folder = None
    with JOBS_LOCK:
        job.state = "failed" if message else "ready"
        job.error = message
        job.folder = folder
        job.expires_at = monotonic() + JOB_LIFETIME
        timer = Timer(JOB_LIFETIME, expire_job, (job.id,))
        timer.daemon = True
        job.timer = timer
        timer.start()


def start_export(project: Path, *, quality: str = "full", trip_plan=None) -> JSONResponse:
    if quality not in QUALITIES:
        raise HTTPException(400, "Choose a full-quality export or a preview copy.")
    job = reserve_export(project, quality)
    try:
        with ExitStack() as resources:
            text = {}
            snapshot, cover_id = resources.enter_context(project_media.snapshot(project, text=text))
            if not snapshot:
                raise HTTPException(400, "Add at least one photo or video before exporting.")
            if trip_plan is not None:
                job.dates = turprep.validate(trip_plan, snapshot, cover_id)
            title = text.get("albumTitle", project_name(project))
            job.introduction = text.get("introduction", "")
            job.show_count = text.get("countDisplay") != "hidden"
            filename = re.sub(r'[<>:"/\\|?*]', "-", title).strip(" .") or "Fotofix"
            suffix = "-album-preview.zip" if quality == "preview" else "-album.zip"
            job.filename = f"{filename}{suffix}"
            job.total = len(snapshot)
            result = job.report()
            owned = resources.pop_all()
            worker = Thread(target=build_export, args=(job, title, snapshot, cover_id, owned), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                owned.close()
                raise
    except Exception:
        with JOBS_LOCK:
            remove_job(job)
        raise
    return JSONResponse(result, status_code=202, headers=NO_CACHE)


def find_job(project: Path, export_id: str) -> ExportJob:
    job = JOBS.get(export_id)
    if not job or job.project != project or (job.expires_at and job.expires_at <= monotonic()):
        raise HTTPException(404, "This export has expired. Create another copy of the album.")
    return job


def export_status(project: Path, export_id: str) -> JSONResponse:
    with JOBS_LOCK:
        return JSONResponse(find_job(project, export_id).report(), headers=NO_CACHE)


class ArchiveResponse(FileResponse):
    def __init__(self, job: ExportJob, path: Path, filename=None):
        super().__init__(path, media_type="application/zip", filename=filename or job.filename, headers=NO_CACHE)
        self.job = job

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await run_in_threadpool(release_download, self.job)


def download_export(project: Path, export_id: str, day: str | None = None) -> FileResponse:
    with JOBS_LOCK:
        job = find_job(project, export_id)
        if not job.folder:
            raise HTTPException(409, job.error or "This album is still being prepared.")
        if job.days or day is not None:
            if not any(d["date"] == day for d in job.days or []):
                raise HTTPException(404, "Unknown trip day.")
            response = ArchiveResponse(job, Path(job.folder.name) / f"{day}.zip", f"{day}-turprep.zip")
        else:
            response = ArchiveResponse(job, Path(job.folder.name) / "album.zip")
        job.downloads += 1
        return response
