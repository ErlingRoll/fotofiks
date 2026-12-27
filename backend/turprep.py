"""Project-local date review and PDF-free, independently importable day archives."""
from datetime import date, datetime
from html import escape
import json
from zipfile import ZipFile
from zoneinfo import ZoneInfo, available_timezones

from starlette.exceptions import HTTPException

from . import project_media, trip_history


def review(project, options):
    zones = sorted(available_timezones())
    trip = options.get("trip", "")
    camera = options.get("camera", "")
    if any(zone != "" and zone not in zones for zone in (trip, camera)):
        raise HTTPException(400, "Choose a valid time zone.")
    with project_media.snapshot(project) as (snapshot, cover):
        rows = []
        for item, source in snapshot:
            clock = trip_history.camera_time(source) if item["kind"] == "image" else None
            stamp = trip_history.instant(clock, camera, 0) if clock and trip else None
            local = datetime.fromtimestamp(stamp, ZoneInfo(trip)) if stamp is not None else None
            rows.append(dict(id=item["id"], name=item["name"], title=item["title"],
                             chapter=item.get("chapter", ""), thumbnail=item["thumbnailUrl"],
                             captured=clock.isoformat(" ") if clock else "",
                             embedded=bool(clock and clock.tzinfo),
                             local=local.isoformat(" ") if local else ""))
        return dict(rows=rows, zones=zones, revision=project_media.revision([i for i, _ in snapshot], cover))


def validate(plan, snapshot, cover):
    items = [i for i, _ in snapshot]
    if not isinstance(plan, dict) or plan.get("revision") != project_media.revision(items, cover):
        raise HTTPException(409, "The album changed. Review the dates again.")
    dates = plan.get("dates")
    if not isinstance(dates, dict) or set(dates) != {i["id"] for i in items}:
        raise HTTPException(400, "Assign every photo to exactly one day.")
    try:
        first, last = (date.fromisoformat(plan[k]) for k in ("first", "last"))
        if (last - first).days >= 60:
            raise ValueError
        for value in dates.values():
            day = date.fromisoformat(value)
            if not first <= day <= last or day.isoformat() != value:
                raise ValueError
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, "Choose dates within a trip of up to 60 days.") from None
    return dates


def album_text(item):
    """Exactly the text a follower sees, including the start of a chapter."""
    chapter = item.get("chapter", "")
    return {
        "title": " · ".join(filter(None, [chapter, item["title"]])),
        "caption": "\n".join(filter(None, [item.get("description") if chapter else "", item["caption"]])),
    }


def caption_rows(project):
    # No image decoding, file pinning, paths, EXIF or original filenames.
    items, _ = project_media.album_contents(project)
    return [dict(fotofiksId=item["id"], **album_text(item)) for item in items]


def write_days(folder, title, snapshot, cover, job, media_writer, progress):
    groups = {}
    for item, path in snapshot:
        groups.setdefault(job.dates[item["id"]], []).append((item, path))
    days = []
    for day, entries in sorted(groups.items()):
        if len(entries) > 200:
            raise HTTPException(400, f"{day} exceeds Turprep’s 200 files per day.")
        target = folder / f"{day}.zip"
        with ZipFile(target, "w") as archive:
            figures = []
            cover_html = ""
            for index, (item, source) in enumerate(entries, 1):
                # Turprep also understands older exports with just h2 and p in each figure.
                # Carry chapter starts into that display without modifying project text.
                chapter = item.get("chapter", "")
                row = dict(item, **album_text(item))
                markup, url = media_writer(archive, folder, row, source, index, preview=job.quality == "preview")
                if archive.getinfo(url).file_size > 50 * 1024**2:
                    raise HTTPException(400, f'{item["name"]} exceeds 50 MB. Try the smaller preview.')
                if item["id"] == cover:
                    cover_html = f'<img src="{url}" alt="">'
                clock = trip_history.camera_time(source) if item["kind"] == "image" else None
                attrs = f'data-captured="{clock.isoformat() if clock else ""}" data-chapter="{escape(chapter or "")}"'
                figures.append(markup.replace("<figure ", f"<figure {attrs} ", 1))
                progress()
            page = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(title)}</title>'
                    f'<header data-trip-date="{day}"><h1>{escape(title)}</h1>{cover_html}</header>'
                    f'<main>{"".join(figures)}</main></html>')
            if len(page.encode()) > 1024**2:
                raise HTTPException(400, f"{day} has too much text for Turprep.")
            archive.writestr("index.html", page)
            archive.comment = json.dumps(dict(format="fotofiks-days-v1", date=day, batch=job.id,
                                              ids=[i["id"] for i, _ in entries])).encode()
        size = target.stat().st_size
        days.append(dict(date=day, count=len(entries), size=size))
    return days
