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

from . import navi, navi_style, project_edits, project_media, shoot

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
    cancelled: bool = False
    task: asyncio.Task | None = None

    def report(self):
        return {key: value for key, value in vars(self).items() if key != "task"}

    def check(self):
        if self.cancelled:
            raise HTTPException(499, "Album cancelled.")

    async def wait(self):
        for _ in range(10):
            self.check()
            await asyncio.sleep(.5)

    async def is_disconnected(self):
        return self.cancelled

    def progress(self, stage, completed, total):
        self.check()
        self.stage, self.completed, self.total = stage, completed, total


# Fotofiks runs one API process. Keep only the current status, never the working images.
active: Job | None = None


def sources(library, groups, cache):
    captures = []
    seen = set()
    for i, ids in enumerate(groups, 1):
        if not isinstance(ids, list) or not 1 <= len(ids) <= 2:
            raise HTTPException(400, "Select photos or RAW and JPEG pairs.")
        versions = []
        for key in ids:
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key) or key in seen:
                raise HTTPException(400, "Choose each file once.")
            seen.add(key)
            folder = library / key
            if not (folder / "item.json").is_file():
                raise HTTPException(409, "A selected photo has left the library.")
            item = project_edits.read_record(folder / "item.json")
            if item["kind"] != "image" or item["id"] != key:
                raise HTTPException(400, "Choose photos from this library.")
            path = folder / ("original" + item["extension"])
            versions.append(shoot.Frame(len(seen), i, item, path, cache))
        if len(versions) == 2 and (versions[0].path.suffix not in (".jpg", ".jpeg") or versions[1].path.suffix != ".arw"):
            raise HTTPException(400, "Invalid RAW and JPEG pair.")
        captures.append(versions)
    # Keep bursts together independent of import order.
    captures.sort(key=lambda pair: pair[0].source["name"].casefold())
    for number, frame in enumerate((f for pair in captures for f in pair), 1):
        frame.number = number
    return captures


def stage(job, cache, result, brief, count):
    design, selected, frames, review = result
    record = {"id": job.id, "name": design["title"], "review": review,
              "direction": design["message"], "brief": brief or design["message"][:400],
              "selected": len(selected), "captures": count, "skipped": job.skipped}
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
            captures = await local(sources, library, groups, cache)
            prefs = await local(navi_style.preferences, projects / job.id)
            style = {"personal": prefs["notes"]}
            if prefs["learning"]:
                style["choices"] = prefs["lessons"][:6]
            director = shoot.Director(job, host, brief, min(maximum, len(captures)), style)
            result = await director.direct(captures)
            job.progress("Saving reviewed project", 0, 1)
            record, directory = await local(stage, job, cache, result, brief, len(captures))
            job.check()
            # Only a fully approved project becomes visible. No existing project is modified.
            directory.rename(projects / job.id)
            job.project, job.state = record, "ready"
    except HTTPException as error:
        job.state, job.error = ("cancelled", "") if job.cancelled else ("failed", str(error.detail))
    except Exception:
        LOG.exception("Could not prepare shoot album")
        job.state, job.error = "failed", "Could not finish the album. Check the selected files and disk space."


async def endpoint(request, library):
    global active
    if request.method == "GET":
        return JSONResponse(active.report() if active else None, headers=NO_CACHE)
    body = await project_edits.read_payload(request)
    if request.method == "DELETE":
        if not active or active.id != body.get("id"):
            raise HTTPException(409, "That job has already ended.")
        if active.state == "running":
            active.cancelled = True
        return JSONResponse(active.report(), headers=NO_CACHE)
    if active and active.state == "running":
        raise HTTPException(409, "Navi is already making an album.")
    groups = body.get("groups")
    maximum = body.get("maximum", 40)
    if not isinstance(groups, list) or not groups or type(maximum) is not int or not 1 <= maximum <= shoot.MAX_BOOK:
        raise HTTPException(400, "Select a shoot and a limit between 1 and 60 photos.")
    brief = project_media.read_text(body, "brief", 400) if "brief" in body else ""
    host = navi.configured_host()
    active = Job(total=len(groups))
    active.task = asyncio.create_task(run(active, library, host, groups, brief, maximum))
    return JSONResponse(active.report(), status_code=202, headers=NO_CACHE)
