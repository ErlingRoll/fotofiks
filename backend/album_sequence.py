"""Visual continuity and minimal, evidence-backed text for proposed additions."""
import re
from datetime import datetime

from starlette.concurrency import run_in_threadpool as local

from . import album_book, navi_preview, project_edits, project_media as media, shoot, shoot_proof
from .trip_history import camera_time


MONTHS = "januar februar mars april mai juni juli august september oktober november desember".split()


def date_heading(day, language):
    if language == "nb":
        return f"{day.day}. {MONTHS[day.month - 1]}"
    return day.strftime("%B ") + str(day.day)


def neighbours(items):
    """Map each legal insertion point to the adjacent, indivisible photo spreads."""
    result = {0: []}
    offset = 0
    for spread in album_book.spreads(items):
        photos = [(offset + i, item) for i, item in enumerate(spread) if item["kind"] == "image"]
        result[offset].extend(photos)
        offset += len(spread)
        result[offset] = photos.copy()
    return result


def windows(picks):
    # Keep a contiguous addition together. Bound proof size even with many separate insertions.
    batch = []
    for pick in picks:
        if len(batch) == 24 or (batch and len(batch) >= 6 and batch[-1]["offset"] != pick["offset"]):
            yield batch
            batch = []
        batch.append(pick)
    if batch:
        yield batch


def proof(project, title, context, previous, batch, upcoming, paths):
    """Interleave actual old spreads once, including across adjacent insertion points."""
    # Never show a locked page directly beside a partial run when more new
    # pages belong between them. Only show the two real neighbours on each side.
    visible = previous[-2:] + batch + upcoming[:2]
    left, right = visible[0]["offset"], visible[-1]["offset"]
    omit_left = len(previous) > 2 and previous[-3]["offset"] == left
    omit_right = len(upcoming) > 2 and upcoming[2]["offset"] == right
    photos, rows = {}, []
    old = {}
    for pick in visible:
        offset = pick["offset"]
        old.update(context[offset])
        key = str(pick["number"])
        photos[key] = paths[pick["id"]]
        rows.append((offset, 0, dict(pick["edit"], id=key)))
    for index, item in sorted(old.items()):
        if (omit_left and index < left) or (omit_right and index >= right):
            continue
        label = f"old {index + 1}"
        path = photos[str(visible[0]["number"])].parent / (item["id"] + ".jpg")
        if not path.exists():
            with project_edits.render(media.original_path(project, item), item["adjustments"],
                                      preview=True, overlay=item.get("overlay")) as image:
                shoot_proof.flatten(image).save(path, quality=92)
        photos[label] = path
        rows.append((index, 1, dict(item, id=label)))
    ordered = [row for _, _, row in sorted(rows, key=lambda entry: entry[:2])]
    with album_book.proof(title, ordered, None, photos) as image:
        return {"name": "sequence.jpg", "data": navi_preview.jpeg(image)}


def parse_plan(data, eligible):
    shoot.ensure(data.keys() == {"keep", "places"})
    keep = data["keep"]
    shoot.ensure(isinstance(keep, list) and all(type(n) is int and n in eligible for n in keep))
    shoot.ensure(len(keep) == len(set(keep)))
    places = data["places"]
    shoot.ensure(isinstance(places, dict) and places.keys() <= {str(n) for n in keep})
    result = {}
    for key, row in places.items():
        shoot.ensure(isinstance(row, dict) and row.keys() == {"name", "evidence", "chapter"})
        name = shoot.words(row, "name", 60)
        evidence = shoot.words(row, "evidence", 120)
        shoot.ensure(type(row["chapter"]) is bool and len(name.split()) <= 6)
        shoot.ensure(not re.search(r"[\n!?;:]|[.]$|\d[.,]\d{2,}", name))
        result[int(key)] = (name, evidence, row["chapter"])
    return set(keep), result


def sections(project, items, picks, places, language):
    """Only start sections where the next locked page cannot inherit the new heading."""
    themed = album_book.theme(items)
    previous = None
    for pick in picks:
        offset = pick["offset"]
        if previous != offset:
            previous = offset
            section = next((i["chapter"] for i in reversed(items[:offset]) if i.get("chapter")), "")
            last = next((i for i in reversed(items[:offset]) if i["kind"] == "image"), None)
            clock = camera_time(media.original_path(project, last)) if last else None
            day = clock.date() if clock else None
            named = {section.casefold()}
            can_open = themed and (offset == len(items) or items[offset].get("chapter"))
        taken = datetime.fromisoformat(pick["taken"]).date() if pick["taken"] else None
        name, _, chapter = places.get(pick["number"], ("", "", False))
        if name.casefold() in named:
            name = ""
        heading = ""
        if can_open:
            if name and chapter:
                heading, name = name, ""
            elif taken and taken != day:
                heading = date_heading(taken, language)
        if taken:
            day = taken
        if heading:
            section = heading
            named = {section.casefold()}
        if name:
            named.add(name.casefold())
        pick["section"] = section
        edit = pick["edit"]
        edit.update(title="", caption=name)
        if themed:
            edit["chapter"] = heading


def verify(data, places):
    shoot.ensure(data.keys() == {"verified", "message"})
    verified = data["verified"]
    shoot.ensure(isinstance(verified, list) and all(type(n) is int and n in places for n in verified))
    return set(verified), shoot.words(data, "message", 300)


async def review(director, project, title, items, picks, paths):
    job = director.job
    context = neighbours(items)
    # Never carry draft prose into the album. Only verified place names can be reinstated.
    candidates = []
    for number, pick in enumerate(picks, 1):
        edit = dict(pick["edit"], title="", caption="")
        edit.pop("chapter", None)
        candidates.append(dict(pick, number=number, edit=edit))
    kept, places = [], {}
    for batch in windows(candidates):
        start = batch[0]["number"] - 1
        job.progress("Reviewing the sequence", start, len(candidates))
        upcoming = candidates[start + len(batch):start + len(batch) + 3]
        info = [[p["number"], p["offset"], p["taken"]] for p in batch]
        keep, names = await director.ask("Album sequence",
            "Read left to right in album order. Each row below lists photo number, original page position "
            "after which it goes, and camera time. Only these numbers are eligible. Old pages and other "
            "numbers are locked neighbours. Gaps in old page numbers omit unchanged pages. "
            "Judge the transition, pacing, repeats and relevance together. Keep strong additions in order. "
            "Use very sparse proper place names only. No object labels, people, events, poetic titles, "
            "descriptions or invented geography. Only name a place if a readable sign, unmistakable landmark "
            "or explicit photographer identification supports it. Explain that evidence briefly. Otherwise "
            "omit it. Set chapter true only where a distinct named location begins a group of photos. "
            "Day headings are automatic. Use the most specific certain name once. "
            'Return {"keep":[1,2],"places":{"2":{"name":"...","evidence":"...","chapter":false}}}. '
            'Places may be {}. Maximum 6 words and 60 characters per name, 120 characters per evidence. '
            f"Eligible rows: {shoot.compact(info)}.",
            await local(proof, project, title, context, kept, batch, upcoming, paths),
            lambda data: parse_plan(data, {p["number"] for p in batch}),
            correction="Use eligible integers and only evidenced place names for kept photos, or empty places.")
        kept.extend(p for p in batch if p["number"] in keep)
        places.update(names)

    await local(sections, project, items, kept, places, job.language)
    findings, verified = [], {}
    start = 0
    for batch in windows(kept):
        job.progress("Checking chapters and place names", start, len(kept))
        previous = kept[max(0, start - 3):start]
        upcoming = kept[start + len(batch):start + len(batch) + 3]
        proposed = {p["number"]: places[p["number"]][:2] for p in batch if p["number"] in places}
        good, message = await director.ask("Sequence proof",
            "Inspect the resulting edited sequence in order including chapter transitions. "
            "Old pages are locked. Independently verify only the proposed proper place names below "
            "against the visual evidence and photographer's brief. Reject uncertain locations, generic "
            "descriptions, creative names, unsupported inferences and sentences. Camera dates are automatic. "
            "Use an empty verified list if none. Give one brief factual assessment of the sequence in "
            "the album language, without photo numbers or unverified names. This is a review note only. "
            f"Proposed photo numbers with name and evidence: {shoot.compact(proposed)}. "
            'Return {"verified":[],"message":"review up to 300 characters"}.',
            await local(proof, project, title, context, previous, batch, upcoming, paths),
            lambda data: verify(data, proposed), correction="Only verify listed place numbers or return [].")
        findings.append(message)
        verified.update({n: places[n] for n in good})
        start += len(batch)
    await local(sections, project, items, kept, verified, job.language)
    for pick in kept:
        del pick["number"]
    return kept, findings
