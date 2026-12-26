"""A single background album job, independent of the initiating browser connection."""
import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from starlette.concurrency import run_in_threadpool as local
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from . import album_critic, navi, navi_style, project_edits, project_media, shoot
from .capture import capture_key
from .navi_progress import Journal

LOG = logging.getLogger(__name__)
NO_CACHE = {"Cache-Control": "no-store"}


@dataclass
class Job:
    id: str = field(default_factory=lambda: uuid4().hex)
    state: str = "running"
    stage: str = "Preparing the shoot"
    completed: int = 0
    total: int = 0
    skipped: int = 0
    error: str = ""
    project: dict | None = None
    sourceProjectId: str | None = None
    cancelled: bool = False
    task: asyncio.Task | None = None
    saved: int = 0
    brief: str = ""
    maximum: int | None = None
    language: str | None = None
    places: bool = False
    located: int = 0
    refine: bool = False
    reference: str | None = None
    _journal: Journal | None = None

    def save(self):
        if self._journal:
            self._journal.save(self)

    def resume(self):
        if self.state not in ("paused", "cancelled", "failed"):
            raise HTTPException(409, "This job cannot be resumed.")
        self.state, self.error, self.cancelled = "running", "", False
        self.skipped = self.completed = 0
        self.stage = "Restoring progress"
        self.save()

    def report(self):
        return {key: value for key, value in vars(self).items() if key != "task" and not key.startswith("_")}

    def check(self):
        if self.cancelled:
            raise HTTPException(499, "Album cancelled.")

    async def is_disconnected(self):
        return self.cancelled

    def progress(self, stage, completed, total):
        self.check()
        self.stage, self.completed, self.total = stage, completed, total


# Fotofiks runs one API process. Keep only the current status, never the working images.
active: Job | None = None
selecting: Job | None = None


def library_photo(library, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise HTTPException(400, "Choose photos from this library.")
    folder = library / key
    try:
        item = project_edits.read_record(folder / "item.json")
    except FileNotFoundError as error:
        raise HTTPException(409, "A selected photo has left the library.") from error
    if item["kind"] != "image" or item["id"] != key:
        raise HTTPException(400, "Choose photos from this library.")
    return item, folder / ("original" + item["extension"])


def sources(library, groups, cache):
    captures = []
    seen = set()
    for i, ids in enumerate(groups, 1):
        if not isinstance(ids, list) or not 1 <= len(ids) <= 2:
            raise HTTPException(400, "Select photos or RAW and JPEG pairs.")
        versions = []
        for key in ids:
            if not isinstance(key, str) or key in seen:
                raise HTTPException(400, "Choose each file once.")
            seen.add(key)
            item, path = library_photo(library, key)
            versions.append(shoot.Frame(len(seen), i, item, path, cache))
        if len(versions) == 2 and (versions[0].path.suffix not in (".jpg", ".jpeg") or versions[1].path.suffix != ".arw"):
            raise HTTPException(400, "Invalid RAW and JPEG pair.")
        captures.append(versions)
    # Keep bursts together independent of import order.
    captures.sort(key=lambda pair: pair[0].source["name"].casefold())
    for number, frame in enumerate((f for pair in captures for f in pair), 1):
        frame.number = number
    return captures


def project_sources(project: Path, expected: list[dict], cache: Path):
    photos, _ = project_media.pin_items(project, cache, expected_photos=expected)
    # Only consider versions actually copied into this project. Keep the project sequence.
    matches = {}
    frames = []
    for item, path in photos:
        source = {**item, "id": item["sourceId"]}
        draft = {key: item[key] for key in ("adjustments", "title", "caption", "style", "overlay")}
        frame = shoot.Frame(0, 0, source, path, cache, draft=draft)
        frames.append(frame)
        if path.suffix in (".arw", ".jpg", ".jpeg"):
            key = capture_key(path, Path(item["name"]).stem)
            if key:
                matches.setdefault((item["folderId"], key), []).append(frame)

    companions = {}
    for pair in matches.values():
        if len(pair) == 2 and sum(frame.path.suffix == ".arw" for frame in pair) == 1:
            companions[pair[0].source["id"]] = pair[1]
    groups = []
    number = 0
    for frame in frames:
        if frame.number:
            continue
        group = [frame]
        if other := companions.get(frame.source["id"]):
            group.append(other)
        groups.append(group)
        for version in group:
            number += 1
            version.number, version.capture = number, len(groups)
    return groups


def stage(job, cache, result, brief, count):
    design, selected, frames, review = result
    record = {"id": job.id, "name": design["title"], "review": review,
              "direction": design["message"], "brief": brief or design["message"][:400],
              "selected": len(selected), "captures": count, "skipped": job.skipped}
    if job.places:
        record["located"] = job.located
    directory = cache / job.id
    directory.mkdir()
    picked = [frames[int(item["id"])] for item in selected]
    copies = project_media.add_items(directory, [(f.source, f.path) for f in picked])["items"]
    with project_media.transaction(directory) as db:
        for item, edit in zip(copies, selected, strict=True):
            saved = project_media.load_item(db, item["id"])
            saved.update({k: v for k, v in edit.items() if k not in ("id", "kind")})
            db.execute("UPDATE items SET record = ? WHERE id = ?", (json.dumps(saved), item["id"]))
            if int(edit["id"]) == design["cover"]:
                project_media.write_cover(db, item["id"])
    (directory / "project.json").write_text(json.dumps(record), encoding="utf-8")
    return record, directory


async def run(job, library, host, groups, brief, maximum):
    projects = library / ".projects"
    try:
        staging = projects / ".staging"
        staging.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=staging) as temp:
            cache = Path(temp)
            if job.sourceProjectId:
                project = project_edits.project_directory(projects, job.sourceProjectId)
                captures = await local(project_sources, project, groups, cache)
            else:
                project = projects / job.id
                captures = await local(sources, library, groups, cache)
            prefs = await local(navi_style.preferences, project)
            style = {"personal": prefs["notes"]}
            if job.sourceProjectId:
                style["project direction"] = prefs["direction"]
                if prefs["learning"] and prefs["albumLook"]:
                    style["approved look"] = prefs["albumLook"]
                brief = brief or prefs["direction"]
            if prefs["learning"]:
                style["choices"] = prefs["lessons"][:6]
            if job.language:
                # Bound the optional history without cutting the brief or instructions.
                while style.get("choices") and len(shoot.compact(style)) > 1800:
                    style["choices"].pop()
            chat = navi.ProjectChat(host, project, job._journal)
            director = shoot.Director(job, chat, brief, min(maximum or len(captures), len(captures)), style)
            count = len(captures)
            if job.language:
                alternatives = []
                if job.reference:
                    ref = project_edits.project_directory(projects, job.reference)
                    expected = job._journal.inputs(host)["reference"]
                    other = cache / "reference"
                    other.mkdir()
                    extra = await local(project_sources, ref, expected, other)
                    original = [f for pair in captures for f in pair]
                    known = {f.source["id"] for f in original}
                    for pair in extra:
                        if not any(f.source["id"] in known for f in pair):
                            f = pair[0]
                            count += 1
                            f.number, f.capture = len(original) + len(alternatives) + 1, count
                            alternatives.append(f)
                result = await album_critic.make(director, captures, library, alternatives)
            else:
                # Resume old jobs using their original prompts and receipt keys.
                result = await director.direct(captures)
            job.progress("Saving reviewed project", 0, 1)
            record, directory = await local(stage, job, cache, result, brief, count)
            job.check()
            # Only a fully approved project becomes visible. No existing project is modified.
            directory.rename(projects / job.id)
            job.project, job.state = record, "ready"
    except HTTPException as error:
        job.state, job.error = ("cancelled", "") if job.cancelled else ("failed", str(error.detail))
    except Exception:
        LOG.exception("Could not prepare shoot album")
        job.state, job.error = "failed", "Could not finish the album. Check the selected files and disk space."

    finally:
        job.save()


def album_journal(library, project_id):
    projects = library / ".projects"
    root = project_edits.project_directory(projects, project_id) if project_id else projects
    return root / ".navi-album.sqlite3"


def current_album(library, project_id):
    if active and active.state == "running":
        return active
    job = Journal.load(album_journal(library, project_id), Job)
    if job and job.state == "paused":
        # A restart can occur just after the final atomic rename.
        record = library / ".projects" / job.id / "project.json"
        if record.is_file():
            job.project, job.state = project_edits.read_record(record), "ready"
            job.save()
    return job


async def endpoint(request, library):
    global active
    if request.method == "GET":
        job = current_album(library, request.query_params.get("projectId"))
        return JSONResponse(job.report() if job else None, headers=NO_CACHE)
    body = await project_edits.read_payload(request)
    if request.method == "DELETE":
        if not active or active.id != body.get("id"):
            raise HTTPException(409, "That job has already ended.")
        if active.state == "running":
            active.cancelled = True
            active.save()
        return JSONResponse(active.report(), headers=NO_CACHE)
    if selecting and selecting.state == "running":
        raise HTTPException(409, "Navi is already selecting photos. Finish that selection first.")
    if active and active.state == "running":
        raise HTTPException(409, "Navi is already making an album.")
    project_id = body.get("projectId")
    if "resume" in body:
        if project_id is not None and not isinstance(project_id, str):
            raise HTTPException(400, "Choose the original project.")
        job = current_album(library, project_id)
        if not job or job.id != body["resume"] or job.sourceProjectId != project_id:
            raise HTTPException(409, "This album job has ended.")
        host = navi.configured_host()
        inputs = job._journal.inputs(host)
        job.resume()
        active = job
        active.task = asyncio.create_task(run(job, library, host, inputs["groups"], job.brief, job.maximum))
        return JSONResponse(active.report(), status_code=202, headers=NO_CACHE)
    if "projectId" in body:
        if not isinstance(project_id, str) or "groups" in body:
            raise HTTPException(400, "Choose a single project as the album source.")
        project_edits.project_directory(library / ".projects", project_id)
        groups = body.get("items")
    else:
        groups = body.get("groups")
    maximum = body.get("maximum")
    if not isinstance(groups, list) or not groups or (maximum is not None and (type(maximum) is not int or maximum < 1)):
        raise HTTPException(400, "Select a shoot and leave the limit blank or enter a positive whole number.")
    brief = project_media.read_text(body, "brief", 400) if "brief" in body else ""
    host = navi.configured_host()
    language = body.get("language")
    places, refine, reference = body.get("places", False), body.get("refine", False), body.get("reference")
    if (language not in (None, "nb", "en") or type(places) is not bool or type(refine) is not bool
            or (refine and not project_id) or ((refine or places) and not language)):
        raise HTTPException(400, "Choose a supported album language and source.")
    inputs = {"groups": groups}
    if reference is not None:
        if not refine or not isinstance(reference, str) or reference == project_id:
            raise HTTPException(400, "Choose a different project for alternatives.")
        ref = project_edits.project_directory(library / ".projects", reference)
        inputs["reference"] = [i for i in project_media.list_items(ref) if i["kind"] == "image"]
        if not inputs["reference"]:
            raise HTTPException(400, "The comparison project has no photos.")
    job = Job(total=len(groups), sourceProjectId=project_id, brief=brief, maximum=maximum,
              language=language, places=places, refine=refine, reference=reference)
    job._journal = Journal.start(album_journal(library, project_id), job, host, inputs)
    active = job
    active.task = asyncio.create_task(run(active, library, host, groups, brief, maximum))
    return JSONResponse(active.report(), status_code=202, headers=NO_CACHE)
