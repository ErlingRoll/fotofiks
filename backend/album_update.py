"""Incremental album reviews. The only writable photos are newly staged copies."""
import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from starlette.concurrency import run_in_threadpool as local
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

from . import (album_book, navi, navi_preview, navi_selection, navi_style, project_edits,
               project_media as media, shoot, shoot_jobs, shoot_proof)
from .capture import capture_key
from .navi_progress import Journal, fingerprint
from .trip_history import camera_time


@dataclass
class Update(navi_selection.Selection):
    reviewed: list = field(default_factory=list)
    findings: list = field(default_factory=list)


jobs: dict[Path, Update] = {}


def current(project):
    if project not in jobs:
        job = Journal.load(project / ".navi-update.sqlite3", Update)
        if job and job.sourceProjectId == project.name:
            jobs[project] = job
    return jobs.get(project)


def snapshot(project):
    text = {}
    items, cover = media.album_contents(project, text=text)
    if not items:
        raise HTTPException(400, "Add photos to the project before updating it.")
    title = text.get("albumTitle") or project_edits.read_record(project / "project.json")["name"]
    return items, cover, title, fingerprint([items, cover, text])


def identity(item, path):
    if path.suffix in (".arw", ".jpg", ".jpeg"):
        return capture_key(path, Path(item["name"]).stem)


def candidates(project, library, records, items):
    # The immutable project record predates inline editing. Its publication time
    # excludes the outtakes from the original shoot, even for legacy albums.
    start = (project / "project.json").stat().st_mtime
    with media.transaction(project) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='update_seen'").fetchone():
            seen = {row[0] for row in db.execute("SELECT source FROM update_seen")}
        else:
            seen = set()
    seen.update(item["sourceId"] for item in items)
    existing = {identity(i, media.original_path(project, i)) for i in items if i["kind"] == "image"}
    groups = defaultdict(list)
    for photo in records():
        if photo["kind"] != "image":
            continue
        key = photo["id"]
        path = library / key / ("original" + photo["extension"])
        pair = identity(photo, path)
        if pair and pair in existing:
            continue
        groups[pair or key].append(photo)
    result = []
    for versions in groups.values():
        fresh = [v for v in versions if v["id"] not in seen
                 and datetime.fromisoformat(v["importedAt"]).timestamp() > start]
        if not fresh:
            continue
        raw = [v for v in versions if v["extension"] == ".arw"]
        if len(versions) == 2 and len(raw) == 1:
            # A late second format of an old capture is not another new moment.
            if len(fresh) == 2:
                result.append(sorted(fresh, key=lambda v: v["extension"] == ".arw"))
        else:
            result.extend([photo] for photo in fresh)
    result.sort(key=lambda group: (group[0]["importedAt"], group[0]["id"]))
    return result


def place(project, items, frames):
    """Find capture-time neighbours without breaking a pair/trio or sorting old pages."""
    spreads = list(album_book.spreads(items))
    anchors = []
    offset = 0
    for spread in spreads:
        times = [camera_time(media.original_path(project, item)) for item in spread if item["kind"] == "image"]
        if known := [t for t in times if t]:
            anchors.append((known, offset, offset + len(spread)))
        offset += len(spread)
    clocks = {f.number: camera_time(f.path) for f in frames}
    # Compare absolute instants only when every camera specifies its offset.
    aware = (all(t.tzinfo for times, _, _ in anchors for t in times)
             and all(t.tzinfo for t in clocks.values() if t))

    def timeline(t):
        return t.astimezone(timezone.utc).replace(tzinfo=None) if aware else t.replace(tzinfo=None)

    # Every spread is indivisible. Use one midpoint so two new shots taken
    # inside the same pair or trio cannot swap sides and reverse their order.
    centers = []
    for times, left, right in anchors:
        instants = [timeline(t) for t in times]
        start = min(instants)
        centers.append((start + (max(instants) - start) / 2, left, right))

    def slot(f):
        t = clocks[f.number]
        if not t or not centers:
            return len(items)
        instant = timeline(t)
        nearest, left, right = min(centers, key=lambda a: abs(a[0] - instant))
        return left if instant < nearest else right

    positions = defaultdict(list)
    for frame in sorted(frames, key=lambda f: timeline(clocks[f.number]) if clocks[f.number] else datetime.max):
        positions[slot(frame)].append(frame)
    return sorted(positions.items()), clocks


def proof(project, title, items, offset, batch, edits):
    """Show edited additions in situ between the locked neighbouring spreads."""
    boundary = list(album_book.spreads(items[:offset]))[-1:] + list(album_book.spreads(items[offset:]))[:1]
    paths = {str(f.number): f.picture("after") for f in batch}
    rows = []
    for spread in boundary:
        for item in spread:
            if item["kind"] != "image":
                continue
            key = item["id"]
            path = batch[0].cache / (key + ".jpg")
            if not path.exists():
                with project_edits.render(media.original_path(project, item), item["adjustments"],
                                          preview=True, overlay=item.get("overlay")) as image:
                    shoot_proof.flatten(image).save(path, quality=92)
            label = "old " + str(len(rows) + 1)
            paths[label] = path
            rows.append(dict(item, id=label))
    split = sum(item["kind"] == "image" for item in boundary[0]) if offset else 0
    palette, _ = album_book.theme(items) or ("paper", "serif")
    additions = [dict(edits[f.number], id=str(f.number), layout="hero", palette=palette) for f in batch]
    rows[split:split] = additions
    with album_book.proof(title, rows, None, paths) as image:
        return {"name": "update.jpg", "data": navi_preview.jpeg(image)}


async def review(director, project, title, items, positions, clocks, edits, reasons):
    job = director.job
    theme = album_book.theme(items)
    picks, findings = [], []
    completed = 0
    for offset, frames in positions:
        chapter = next((item["chapter"] for item in reversed(items[:offset]) if item.get("chapter")), "")
        may_open = bool(theme and (offset == len(items) or items[offset].get("chapter")))
        for batch in shoot.chunks(frames, 12):
            job.progress("Reviewing the updated sequence", completed, len(edits))
            numbers = [f.number for f in batch]
            info = {n: [clocks[n].isoformat() if clocks[n] else None, edits[n]["caption"]] for n in numbers}

            def parse(data):
                shoot.ensure(data.keys() <= {"keep", "chapter", "message"})
                keep = data["keep"]
                shoot.choose(keep, shoot.numbered(batch), len(batch), 0)
                heading = media.read_text(data, "chapter", 64) if "chapter" in data else ""
                shoot.ensure(not heading or (may_open and keep and "\n" not in heading))
                return set(keep), heading, shoot.words(data, "message", 300)

            keep, heading, finding = await director.ask("Album update review",
                "Judge the proposed edited pages in sequence. Old neighbours are locked context. "
                "Check rhythm, framing, color, repeats, captions and relevance. Keep only additions "
                "that work here. Use the printed new numbers only, in their existing order. "
                f"Current chapter: {shoot.compact(chapter)}. New numbers, capture times and captions: {shoot.compact(info)}. "
                + ("Optionally open a new chapter at the first kept photo if the scene or day changes. "
                   "Use chapter (max 64 characters). " if may_open else "Continue this section. Omit chapter. ")
                + 'Return {"keep":[1,2],"message":"specific review, max 300 characters"}. Empty keep is OK.',
                await local(proof, project, title, items, offset, batch, edits), parse,
                correction="Keep only eligible numbers. Omit chapter if unavailable.")
            findings.append(finding)
            for frame in batch:
                n = frame.number
                if n not in keep:
                    continue
                if heading:
                    chapter = heading
                edit = edits[n].copy()
                if theme:
                    edit.update(layout="hero", palette=theme[0], typography=theme[1], chapter=heading)
                if job.language:
                    edit["language"] = job.language
                picks.append(dict(id=frame.source["id"], name=frame.source["name"], edit=edit,
                                  reason=reasons[frame.source["id"]], offset=offset, section=chapter,
                                  taken=info[n][0]))
                heading = ""
            completed += len(batch)
    return picks, findings


async def run(job, project, library, host, groups, items, title):
    try:
        with TemporaryDirectory(dir=project) as tmp:
            captures = await local(shoot_jobs.sources, library, groups, Path(tmp))
            prefs = await local(navi_style.preferences, project)
            chat = navi.ProjectChat(host, project, job._journal)
            selector = navi_selection.Selector(job, chat, prefs, None)
            selector.prefix += f"Existing album: {shoot.compact(title)}. Only new imports are eligible. "
            if job.language == "nb":
                selector.prefix += "Explain your choices in Norwegian Bokmål. "
            selected = await selector.select(captures, None)
            reasons = {row["id"]: row["reason"] for row in selected}
            frames = [f for pair in captures for f in pair if f.source["id"] in reasons]
            # Keep unreadable captures eligible on a later import review.
            reviewed = [f.source["id"] for pair in captures if all(f.metrics for f in pair) for f in pair]
            picks, findings = [], []
            if frames:
                positions, clocks = await local(place, project, items, frames)
                ordered = [f for _, additions in positions for f in additions]
                style = {"personal": prefs["notes"], "direction": prefs["direction"]}
                if prefs["learning"]:
                    style["choices"] = prefs["lessons"][:5]
                    if prefs["albumLook"]:
                        style["albumLook"] = prefs["albumLook"]
                director = shoot.Director(job, chat, job.brief, len(frames), style, update=True)
                language = {"nb": "Norwegian Bokmål", "en": "English"}.get(job.language, "the album's language")
                director.prefix += (f"Album {shoot.compact(title)}. Use {language} for new headings and text. "
                                    "Captions optional, only short supported place, object or event labels. "
                                    "No sentences, invented locations or repeated titles. ")
                design = {"cover": "locked", "message": "Match the existing album and protect natural framing.",
                          "spreads": [{"photos": [f.number for f in ordered]}]}
                edits = await director.develop(shoot.numbered(ordered), design)
                picks, findings = await review(director, project, title, items, positions, clocks, edits, reasons)
            job.check()
        job.picks, job.findings, job.reviewed = picks, findings, reviewed
        job.state = "ready"
    except HTTPException as error:
        job.state, job.error = ("cancelled", "") if job.cancelled else ("failed", str(error.detail))
    except Exception:
        logging.exception("Album update failed")
        job.state, job.error = "failed", "Could not review the additions. Check the photos and disk space."
    finally:
        job.save()


def apply(project, library, job, ids):
    allowed = {p["id"] for p in job.picks}
    if (not isinstance(ids, list) or not all(isinstance(k, str) for k in ids)
            or len(set(ids)) != len(ids) or not set(ids) <= allowed):
        raise HTTPException(400, "Choose only reviewed additions.")
    chosen = set(ids)
    photos = [shoot_jobs.library_photo(library, key) for key in ids]

    def finish(db, added):
        rows = media.load_items(db)
        fresh = {i["sourceId"]: i for i in rows if i["sourceId"] in chosen}
        old = [i for i in rows if i["sourceId"] not in chosen]
        state = [[media.display_item(i) for i in old], media.current_cover(db), media.read_album_text(db)]
        if added != len(ids) or fingerprint(state) != job.revision:
            raise HTTPException(409, "The album changed. Discard this proposal and review again.")
        db.execute("CREATE TABLE IF NOT EXISTS update_seen (source TEXT PRIMARY KEY)")
        if db.execute("SELECT 1 FROM update_seen WHERE source=?", (job.id,)).fetchone():
            raise HTTPException(409, "This review was already applied.")
        db.executemany("INSERT OR IGNORE INTO update_seen VALUES (?)", ((key,) for key in [job.id, *job.reviewed]))
        additions = defaultdict(list)
        pending = {}
        for pick in job.picks:
            edit = pick["edit"]
            if edit.get("chapter"):
                pending[pick["offset"]] = edit["chapter"]
            if pick["id"] not in chosen:
                continue
            item = fresh[pick["id"]]
            item.update(edit)
            if pick["offset"] in pending:
                item["chapter"] = pending.pop(pick["offset"])
            additions[pick["offset"]].append(item["id"])
            db.execute("UPDATE items SET record=? WHERE id=?", (json.dumps(item), item["id"]))
        order = []
        for offset, item in enumerate(old):
            order.extend(additions[offset])
            order.append(item["id"])
        order.extend(additions[len(old)])
        if ids:
            db.executemany("UPDATE items SET position=? WHERE id=?", enumerate(order))

    return media.add_items(project, photos, finalize=finish)


def preview(library, pick):
    _, path = shoot_jobs.library_photo(library, pick["id"])
    with project_edits.render(path, pick["edit"]["adjustments"], preview=True) as image:
        out = BytesIO()
        shoot_proof.flatten(image).save(out, "JPEG", quality=90)
        return Response(out.getvalue(), media_type="image/jpeg", headers=shoot_jobs.NO_CACHE)


async def start(project, library, records, body):
    items, cover, title, revision = await local(snapshot, project)
    host = navi.configured_host()
    if "resume" in body:
        job = current(project)
        if not job or job.id != body["resume"] or job.revision != revision:
            raise HTTPException(409, "Album changed. Discard the proposal and review again.")
        groups = job._journal.inputs(host)["groups"]
        navi_selection.check_idle()
        job.resume()
    else:
        if body.get("items") != items or body.get("coverItemId") != cover:
            raise HTTPException(409, "Album changed. Reload the project.")
        brief = media.read_text(body, "brief", 400) if "brief" in body else ""
        available = await local(candidates, project, library, records, items)
        eligible = {group[0]["id"]: [p["id"] for p in group] for group in available}
        groups = body.get("groups")
        if (not groups or not isinstance(groups, list)
                or any(not isinstance(g, list) or not g or not isinstance(g[0], str) or eligible.get(g[0]) != g
                       for g in groups) or len({g[0] for g in groups}) != len(groups)):
            raise HTTPException(409, "New imports changed. Reopen the update to check the photos.")
        navi_selection.check_idle()
        if current(project):
            raise HTTPException(409, "Finish the current update first.")
        job = Update(sourceProjectId=project.name, revision=revision, brief=brief,
                     language=next((i["language"] for i in items if i.get("language")), None),
                     stage="Preparing new imports", total=len(groups))
        job._journal = Journal.start(project / ".navi-update.sqlite3", job, host, {"groups": groups})
    shoot_jobs.selecting = jobs[project] = job
    job.task = asyncio.create_task(run(job, project, library, host, groups, items, title))
    return job


async def endpoint(request, project, library, records):
    if request.method == "GET":
        job = current(project)
        if key := request.query_params.get("photo"):
            if job and job.state == "ready" and request.query_params.get("id") == job.id:
                pick = next((p for p in job.picks if p["id"] == key), None)
                if pick:
                    return await local(preview, library, pick)
            raise HTTPException(404, "Update preview unavailable.")
        if job:
            return JSONResponse({"job": job.report()}, headers=shoot_jobs.NO_CACHE)
        items, _, _, _ = await local(snapshot, project)
        groups = await local(candidates, project, library, records, items)
        fields = ("id", "name", "thumbnailUrl")
        previews = [[{key: item.get(key) for key in fields} for item in group] for group in groups]
        return JSONResponse({"groups": previews}, headers=shoot_jobs.NO_CACHE)
    body = await project_edits.read_payload(request)
    if request.method == "POST":
        job = await start(project, library, records, body)
        return JSONResponse({"job": job.report()}, status_code=202)
    job = current(project)
    if not job or body.get("id") != job.id or getattr(job, "_applying", False):
        raise HTTPException(409, "Update changed. Reopen the project.")
    result = {}
    if request.method == "DELETE":
        if job.state == "running":
            job.cancelled = True
            job.save()
            return JSONResponse({"job": job.report()})
    else:
        if job.state != "ready":
            raise HTTPException(409, "Wait for Navi’s review.")
        job._applying = True
        try:
            result = await local(apply, project, library, job, body.get("ids"))
        finally:
            job._applying = False
    job._journal.clear()
    del jobs[project]
    return JSONResponse(result)
