"""Second editions and editorial review. Work only on the job's pinned photos."""
from math import ceil
import re
from shutil import copyfile
from struct import error as StructError

from PIL import Image, ImageDraw, ExifTags
from starlette.concurrency import run_in_threadpool as local
from starlette.exceptions import HTTPException

from . import album_book, navi_preview, organization, project_edits, project_media, shoot, shoot_proof
from .shoot import ReviewProblem, compact, ensure, words


def camera_context(path):
    """Only retain a local camera day and coarse location, never device identifiers."""
    def read(exif):
        stamp = exif.get_ifd(ExifTags.IFD.Exif).get(ExifTags.Base.DateTimeOriginal)
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)

        def degrees(key, plus, minus):
            sign = {plus: 1, minus: -1}[gps[key - 1]]
            d, m, s = map(float, gps[key])
            return sign * (d + m / 60 + s / 3600)

        point = None
        if all(k in gps for k in range(1, 5)):
            point = {"lat": degrees(2, "N", "S"), "lng": degrees(4, "E", "W")}
        day = stamp[:10] if isinstance(stamp, str) and re.fullmatch(r"\d{4}:\d\d:\d\d", stamp[:10]) else None
        return day, point

    try:
        if path.suffix == ".arw":
            tags = Image.Exif()
            with path.open("rb") as stream:
                tags.load_from_fp(stream)
                return read(tags)
        with Image.open(path) as image:
            return read(image.getexif())
    except (KeyError, OSError, SyntaxError, ValueError, TypeError, ArithmeticError, StructError, Image.DecompressionBombError):
        return None, None


def context(library, frames, places):
    metadata = organization.media_metadata(library) if places else {}
    result = {}
    for f in frames:
        data = {}
        if places:
            day, gps = camera_context(f.path)
            pin = metadata.get(f.source["id"], {}).get("location")
            point = pin or gps
            if point and abs(point["lat"]) <= 90 and abs(point["lng"]) <= 180:
                data["pin" if pin else "cameraGPS"] = [round(point[k], 1) for k in ("lat", "lng")]
            if day:
                data["cameraDay"] = day
        result[f.number] = data
    return result


def detail_sheet(batch):
    # Each full composition is paired with a native 380 px eye-line or center detail.
    columns = min(3, len(batch))
    grid = Image.new("RGB", (760 * columns, 416 * ceil(len(batch) / columns)), navi_preview.BACKGROUND)
    draw = ImageDraw.Draw(grid)
    for i, frame in enumerate(batch):
        x, y = i % columns * 760, i // columns * 416
        draw.text((x + 5, y + 2), str(frame.number), fill="white", font_size=23)
        for j, name in enumerate(("before", "before-detail")):
            shoot_proof.paste(grid, frame.picture(name), x + j * 380, y + 30, 380, 380)
    return {"name": "detail.jpg", "data": navi_preview.jpeg(grid)}


def candidates(primary, extras):
    # Distribute the closest alternatives to their original sequence, only once.
    used = {f.capture for f in primary}
    remaining = {}
    for frame in extras:
        if frame.capture not in used and frame.metrics is not None:
            # Reconsider a rejected capture once, even if it has both RAW and JPEG versions.
            remaining.setdefault(frame.capture, frame)
    batches = list(shoot.chunks(primary, 10))
    for index, batch in enumerate(batches):
        def distance(other):
            return min((other.fingerprint ^ f.fingerprint).bit_count() for f in batch)
        count = min(15 - len(batch), ceil(len(remaining) / (len(batches) - index)))
        matches = sorted(remaining.values(), key=distance)[:count]
        for frame in matches:
            del remaining[frame.capture]
        yield batch, matches


def prepare(frame, revision):
    if revision:
        # Decode even unedited RAWs with the export pipeline. Never inspect a RAW proxy as native.
        frame.metrics = shoot_proof.render_proof(frame, frame.draft)
        for suffix in ("", "-detail"):
            copyfile(frame.picture("after" + suffix), frame.picture("before" + suffix))
        with Image.open(frame.picture("before")) as image:
            frame.fingerprint = shoot_proof.fingerprint(image)
    else:
        shoot_proof.analyze(frame, native=True)


def edition_text(language):
    voice = "idiomatic Norwegian Bokmål" if language == "nb" else "English"
    return (
        f"Photo selection task for a new edition. All reader-facing prose including title, chapters, captions "
        f"and review MUST be in {voice}, even if reference text is in another language. "
        "Use place and time clues only when supported. pin or cameraGPS is approximate lat/lon ±0.05 degrees, "
        "not proof of a specific site. Check against signs, distinctive landmarks and the brief. "
        "Never print coordinates, personal addresses or unsupported facts. "
        "Write occasional short, specific captions connecting a visible detail to the journey, viewpoint or "
        "nearby frames. Skip generic descriptions and clichés. No invented voices or feelings.\n"
    )


def section_plan(reply, batch, limit, first):
    required = {"title", "message", "cover", "palette", "typography", "spreads"}
    if not required <= reply.keys() <= required | {"edits"}:
        raise ReviewProblem("Use title, message, cover, palette, typography, spreads and optional edits at root only.")
    if reply["palette"] not in ("paper", "sand", "ink") or reply["typography"] not in ("serif", "sans"):
        raise ReviewProblem("Use palette paper, ink or sand and typography serif or sans.")
    rows = reply["spreads"]
    if not isinstance(rows, list) or not rows:
        raise ReviewProblem("Supply a nonempty list of spreads.")
    available, seen = shoot.numbered(batch), set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() - {"chapter", "photos", "layout"}:
            raise ReviewProblem(f"Spread {i} takes only photos, optional chapter and optional layout.")
        ids = row.get("photos")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 3:
            raise ReviewProblem(f"Spread {i} needs an array of 1 to 3 photo numbers.")
        for n in ids:
            if type(n) is not int or n not in available:
                raise ReviewProblem(f"Spread {i} contains an ID outside the current sheet or a non-integer ID.")
            if n in seen:
                raise ReviewProblem(f"Photo {n} appears twice. Each chosen ID belongs in just one spread.")
            seen.add(n)
        if "layout" in row and (not isinstance(row["layout"], str) or album_book.SIZES.get(row["layout"]) != len(ids)):
            raise ReviewProblem(f"Layout does not match the photo count on spread {i}. Omit layout if unsure.")
    if len(seen) > limit:
        raise ReviewProblem(f"Choose at most {limit} photos including any alternatives.")
    if type(reply["cover"]) is not int or reply["cover"] not in seen:
        raise ReviewProblem("Use a local numeric cover ID that is also in this section's spreads.")
    design = shoot.design_for({k: v for k, v in reply.items() if k != "edits"}, available, limit)
    selected = [n for row in design["spreads"] for n in row["photos"]]
    current = {f.number: {"kind": "image", "style": "classic", "adjustments": project_edits.DEFAULT_ADJUSTMENTS,
                          **(f.draft or {}), "title": "", "caption": ""}
               for f in batch if f.number in selected}
    changes = shoot.parse_edits({"edits": reply.get("edits", {})}, [f for f in batch if f.number in current],
                                current, review=False)
    rework = {n: item for n, item in changes.items() if item["adjustments"] != current[n]["adjustments"]}
    current.update(changes)
    if first:
        design.update(first)
    elif len(selected) > 1 and design["cover"] == selected[0]:
        # Avoid starting the book with two identical pictures. The critic can choose a better cover.
        design["cover"] = next((row["photos"][0] for row in design["spreads"][1:]
                                if len(row["photos"]) == 1), selected[-1])
    return design, current, rework


def proof_image(book, items, frames):
    paths = {key: frames[int(key)].picture("after") for key in {i["id"] for i in items} | {str(book["cover"])}}
    cover = str(book["cover"])
    with album_book.proof(book["title"], items, cover, paths,
                          cover_item=None if any(i["id"] == cover for i in items) else {"id": cover}) as image:
        return {"name": "book.jpg", "data": navi_preview.jpeg(image)}


def critique(reply, items, book, frames):
    message = words(reply, "message", 600)
    if reply.get("approved") is True:
        ensure(reply.keys() == {"approved", "message"})
        return message, None
    ensure(reply.get("approved") is False)
    ensure(reply.keys() <= {"approved", "message", "drop", "cover", "edits", "title", "chapters", "swap"})
    active = {int(item["id"]): item for item in items}
    revised = dict(book)
    if "cover" in reply:
        ensure(type(reply["cover"]) is int and reply["cover"] in active)
        revised["cover"] = reply["cover"]
    if "title" in reply:
        revised["title"] = words(reply, "title", 64)
    drop = reply.get("drop", [])
    shoot.choose(drop, {n: frames[n] for n in active}, len(items)-1, 0)
    ensure(revised["cover"] not in drop)
    for n in drop:
        del active[n]
    changes = shoot.parse_edits({"edits": reply.get("edits", {})}, [frames[n] for n in active], active, review=False)
    rework = {n: row for n, row in changes.items() if row["adjustments"] != active[n]["adjustments"]}
    active.update(changes)
    order = list(active)
    if "swap" in reply:
        a, b = reply["swap"]
        ensure(type(a) is int and type(b) is int and a in active and b in active)
        i, j = order.index(a), order.index(b)
        order[i], order[j] = b, a
    headings = reply.get("chapters", {})
    ensure(isinstance(headings, dict) and headings.keys() <= {str(n) for n in active})
    result = []
    pending = ""
    for item in items:
        pending = item.get("chapter") or pending
        if int(item["id"]) in drop:
            continue
        n = order[len(result)]
        chapter = project_media.read_text(headings, str(n), 64) if str(n) in headings else pending
        result.append({**active[n], "chapter": chapter, "layout": item["layout"]})
        pending = ""
    ensure(result != items or revised != book)
    return message, (revised, result, rework)


async def final_review(director, book, ordered, frames):
    # Keep each visual legible. Adjacent windows overlap by a full spread.
    job = director.job
    for attempt in range(4):
        groups = list(album_book.spreads(ordered))
        windows, window, size = [], [], 0
        for group in groups:
            weight = len(compact([[i["id"], i["title"], i["caption"], i["chapter"]] for i in group]))
            if window and (len(window) >= 80 or size + weight + len(director.prefix) > 12100):
                windows.append(window)
                window = [window[-1]]
                size = len(compact([[i["id"], i["title"], i["caption"], i["chapter"]] for i in window[-1]]))
            window.append(group)
            size += weight
        windows.append(window)
        start = 0
        for index, window in enumerate(windows):
            job.progress("Independent book review", index + 1, len(windows))
            items = [i for row in window for i in row]
            script = [[i["id"], i["title"], i["caption"], i["chapter"]] for i in items if
                      i["title"] or i["caption"] or i["chapter"]]
            review, correction = await director.ask("Independent book critic",
                f"Ignore earlier approvals. Inspect this rendered book, part {index+1}/{len(windows)}. "
                "Check cover and opening for immediate repeats, weak images, chapter transitions, pacing, "
                "detail scale, crops, language and accuracy. Keep the best quiet moments. Only require changes "
                "for real problems. Return {\"approved\":true,\"message\":\"concrete evidence\"} or "
                '{"approved":false,"message":"why","drop":[5],"swap":[1,2],"cover":3,"title":"...",'
                '"chapters":{"3":"..."},"edits":{"3":{"caption":"..."}}}. Only include needed corrections. '
                "Use numeric IDs printed under photos in this part. Swap exchanges two positions. "
                "Do not drop the cover without replacing it. " + shoot.EDIT +
                f" Book {compact(book)}. Text [id,title,caption,chapter]: {compact(script)}.",
                await local(proof_image, book, items, frames),
                lambda data: critique(data, items, book, frames),
                correction="Use boolean approved and a finding in message (1–600 chars). Only reject with concrete "
                           "changes to the current proof. Approval requires no corrections. JSON only.")
            if correction:
                book, revised, changes = correction
                if changes:
                    design = {**book, "spreads": [{"photos": list(changes)}]}
                    fixed = await director.develop(frames, design, rework=changes)
                    for item in revised:
                        if corrected := fixed.get(int(item["id"])):
                            for key in ("adjustments", "caption", "title"):
                                item[key] = corrected[key]
                ordered[start:start + len(items)] = revised
                break
            start += len(items) - len(window[-1])
        else:
            return book, ordered, frames, review
    raise HTTPException(422, "The book still needs revisions. No unfinished edition was published.")


async def make(director, groups, library, alternatives):
    job = director.job
    director.prefix += edition_text(job.language)
    pool = [f for group in groups for f in group]
    if job.refine and director.maximum >= len(groups):
        primary = [group[0] for group in groups]
    else:
        primary = list((await director.shortlist(groups)).values())
    while len(primary) > director.maximum:
        # Preserve the entire timeline when a small maximum was requested.
        narrowed = []
        for start in range(0, len(primary), 60):
            part = primary[start:start+60]
            quota = ((start + len(part)) * director.maximum // len(primary)
                     - start * director.maximum // len(primary))
            if quota:
                narrowed.extend(await director.select(part, quota))
        primary = narrowed
    all_frames = pool + alternatives
    frames = shoot.numbered(all_frames)
    for index, f in enumerate(all_frames):
        job.progress("Checking native detail and alternatives", index, len(all_frames))
        if not job.refine and f.metrics is None:
            continue  # Already counted as unreadable during selection.
        try:
            await local(prepare, f, job.refine)
        except (ValueError, OSError, Image.DecompressionBombError, HTTPException) as error:
            if isinstance(error, HTTPException) and error.status_code != 422:
                raise
            job.skipped += 1
            f.metrics = None
    primary = [f for f in primary if f.metrics is not None]
    if not primary:
        raise HTTPException(422, "No readable photos to review.")
    info = await local(context, library, all_frames, job.places)
    job.located = sum("pin" in row or "cameraGPS" in row for row in info.values())
    book, ordered, last_chapter = None, [], ""
    for originals, choices in candidates(primary, all_frames):
        batch = originals + choices
        remaining = director.maximum - len(ordered)
        if remaining < 1:
            break
        limit = min(len(originals), remaining)
        job.progress("Editing spreads and writing captions", primary.index(originals[0]), len(primary))
        notes = {}
        for f in batch:
            saved = f.draft or {}
            notes[f.number] = {
                **info[f.number], "readings": f.metrics,
                "chapter": f.source.get("chapter", ""), "text": (saved.get("title", "") + " " +
                    saved.get("caption", "")).strip()[:100],
                "settings": {k: v for k, v in saved.get("adjustments", {}).items()
                             if project_edits.DEFAULT_ADJUSTMENTS.get(k) != v},
            }
        direction = (f"Continue {compact(book)}. Current chapter {compact(last_chapter)}. Give a local cover "
                     "only for schema. " if book else "Choose a memorable cover distinct from the opening. ")
        if len(compact(notes)) + len(director.prefix) > 11900:
            for row in notes.values():
                row.pop("text")
                row.pop("chapter")
                row["settings"] = {k: v for k, v in row["settings"].items()
                                   if k in ("zoom", "exposure", "shadows", "straighten", "crop", "maskLight")}
        design, current, changes = await director.ask("Edition selection",
            direction + f"Originals {[f.number for f in originals]}, optional alternatives "
            f"{[f.number for f in choices]}. Keep 1 to {limit} in this part. Compare expressions, focus and "
            "redundancy. Each number shows full frame left and native eye/central detail right. Use hero for "
            "exceptional images, smaller supporting frames for irreplaceable soft moments. Reject weaker repeats. "
            "Start a chapter only on scene changes. " + shoot.DESIGN +
            ' Add optional "edits":{"3":{"caption":"...","adjustments":{...}}} at root for selected images. '
            "Text starts blank. Supply meaningful captions where warranted. Correct dark faces with local light, "
            "tilt with straighten, black lens corners with zoom. Preserve authentic night and silhouettes. " +
            shoot.EDIT + " Data: " + compact(notes),
            await local(detail_sheet, batch), lambda data: section_plan(data, batch, limit, book),
            correction=f"Rebuild the complete JSON for this section only. Allowed IDs {list(notes)}. "
                       f"At most {limit} photos. Keep schema keys and enum values in English. "
                       "Only edit chosen photos. Give one short message (1–500 chars). "
                       "Use a local cover already included in spreads. No approval or explanation outside JSON.")
        if not book:
            book = {k: v for k, v in design.items() if k != "spreads"}
        for row in design["spreads"]:
            last_chapter = row["chapter"] or last_chapter
        # Previously approved unmodified images have now also been inspected at native scale.
        if not job.refine:
            changes = current
        if changes:
            current = await director.develop(frames, design, previous=current, rework=changes)
        ordered.extend(shoot.arrange(design, current))
    result = await final_review(director, book, ordered, frames)
    for item in result[1]:
        item["language"] = job.language
    return result
