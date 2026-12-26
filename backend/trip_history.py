"""Local, read-only alignment of camera clocks and owner-supplied trip exports."""
from bisect import bisect_left
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import math
import re
from struct import error as StructError
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from PIL import ExifTags, Image
from starlette.exceptions import HTTPException

from . import project_media

ZONES = ("Asia/Tokyo", "Europe/Oslo", "UTC")
WINDOW = 120
MAX_ACCURACY = 150


@dataclass(frozen=True)
class Fix:
    time: float
    lat: float
    lon: float
    accuracy: float | None
    source: int
    end: float | None = None


def timestamp(value):
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, (float, int)) or isinstance(value, str) and value.isdigit():
        t = float(value)
        if t >= 1e12:
            t /= 1000
        if not 0 < t < 1e11:
            raise ValueError
        return t
    if not isinstance(value, str):
        raise ValueError
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError
    return dt.timestamp()


def rows(raw):
    """Accept Timeline exports, OwnTracks Recorder JSON and tab-prefixed .rec lines."""
    raw = raw.lstrip("\ufeff \r\n\t")
    if raw.startswith("<"):
        if re.search("<!(DOCTYPE|ENTITY)", raw, re.I):
            raise ValueError
        for node in ElementTree.fromstring(raw).iter():
            if node.tag.split("}")[-1] in ("trkpt", "wpt", "rtept"):
                yield {**node.attrib, "time": node.findtext("{*}time")}
        return
    if raw.startswith(("{", "[")):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            yield from data
            return
        if isinstance(data, dict):
            for name in ("semanticSegments", "rawSignals", "timelineObjects", "locations", "data", "points"):
                if isinstance(data.get(name), list):
                    yield from data[name]
            yield data
            return
    if "{" in raw.split("\n", 1)[0] or raw.startswith("{"):
        for line in raw.splitlines():
            if "{" in line:
                try:
                    yield json.loads(line[line.index("{"):])
                except json.JSONDecodeError:
                    continue
    else:
        yield from csv.DictReader(StringIO(raw))


def coordinates(row):
    if "latitudeE7" in row:
        return float(row["latitudeE7"]) / 1e7, float(row["longitudeE7"]) / 1e7
    point = row.get("point") or row.get("latLng") or row.get("LatLng") or row.get("placeLocation")
    if isinstance(point, dict):
        return coordinates(point)
    if isinstance(point, str):
        a, b = point.removeprefix("geo:").replace("°", "").split(",")
        return float(a), float(b)
    return float(row.get("lat", row.get("latitude"))), float(row.get("lon", row.get("lng", row.get("longitude"))))


def parse(raw, source):
    points = []

    def add(row, instant, end=None):
        try:
            lat, lon = coordinates(row)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat, lon) == (0, 0):
                return
            accuracy = row.get("acc", row.get("accuracy", row.get("accuracyMeters")))
            if accuracy not in (None, ""):
                accuracy = float(accuracy)
                if not 0 <= accuracy <= MAX_ACCURACY:
                    return
            else:
                accuracy = None
            t = timestamp(instant)
            until = timestamp(end) if end is not None else None
            if until is not None and not t < until <= t + 86400:
                return
            points.append(Fix(t, lat, lon, accuracy, source, until))
        except (TypeError, ValueError, KeyError, OverflowError, AttributeError):
            return

    try:
        for row in rows(raw):
            if not isinstance(row, dict) or row.get("_type", "location") != "location":
                continue
            if isinstance(row.get("position"), dict):
                row = row["position"]
            add(row, row.get("tst") or row.get("timestamp") or row.get("time") or row.get("timestampMs"))
            if isinstance(row.get("timelinePath"), list):
                for point in row["timelinePath"]:
                    if not isinstance(point, dict):
                        continue
                    time = point.get("time")
                    if not time and "durationMinutesOffsetFromStartTime" in point:
                        try:
                            time = timestamp(row.get("startTime")) + 60 * float(point["durationMinutesOffsetFromStartTime"])
                        except (ValueError, TypeError, OverflowError):
                            continue
                    add(point, time)
            visit = row.get("visit") or row.get("placeVisit")
            if isinstance(visit, dict):
                span = visit.get("duration") or row
                place = visit.get("topCandidate") or visit.get("location")
                if isinstance(span, dict) and isinstance(place, dict):
                    start = span.get("startTime") or span.get("startTimestamp") or span.get("startTimestampMs")
                    end = span.get("endTime") or span.get("endTimestamp") or span.get("endTimestampMs")
                    if end:
                        add(place, start, end)
    except (TypeError, ValueError, OverflowError, RecursionError, csv.Error, ElementTree.ParseError) as error:
        raise HTTPException(400, f"Could not read trip file {source}. Check the export format.") from error
    if not points:
        raise HTTPException(400, f"No usable positions in file {source}. Check the timestamps, time zones and accuracy.")
    return points


def camera_time(path):
    def read(tags):
        exif = tags.get_ifd(ExifTags.IFD.Exif)
        value = exif.get(ExifTags.Base.DateTimeOriginal) or tags.get(ExifTags.Base.DateTimeOriginal)
        offset = exif.get(ExifTags.Base.OffsetTimeOriginal) or tags.get(ExifTags.Base.OffsetTimeOriginal)
        clock = datetime.strptime(value.strip(), "%Y:%m:%d %H:%M:%S")
        if offset and offset.strip():
            return datetime.strptime(value.strip() + offset.strip(), "%Y:%m:%d %H:%M:%S%z")
        return clock
    try:
        if path.suffix.lower() == ".arw":
            tags = Image.Exif()
            with path.open("rb") as file:
                tags.load_from_fp(file)
                return read(tags)
        with Image.open(path) as photo:
            return read(photo.getexif())
    except (ValueError, TypeError, AttributeError, OSError, SyntaxError, StructError, OverflowError,
            Image.DecompressionBombError):
        return None


def instant(clock, zone, correction):
    if clock.tzinfo is None:
        if not zone:
            return None
        local = clock.replace(tzinfo=ZoneInfo(zone))
        # DST gaps and repeated wall times cannot be resolved from a bare timestamp.
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return None
        clock = local
    return (clock.astimezone(timezone.utc) + timedelta(seconds=correction)).timestamp()


def distance(a, b):
    lat = math.radians((a.lat + b.lat) / 2)
    return 111320 * math.hypot(a.lat - b.lat, math.remainder(a.lon - b.lon, 360) * math.cos(lat))


class History:
    def __init__(self, points):
        self.fixes = sorted((p for p in points if p.end is None), key=lambda p: p.time)
        self.times = [p.time for p in self.fixes]
        self.visits = sorted((p for p in points if p.end is not None), key=lambda p: p.time)
        self.starts = [p.time for p in self.visits]

    def match(self, t):
        if t is None:
            return None
        i = bisect_left(self.times, t - WINDOW)
        near = self.fixes[i:bisect_left(self.times, t + WINDOW + 0.001)]
        i = bisect_left(self.starts, t - 86400)
        visits = [v for v in self.visits[i:bisect_left(self.starts, t + 0.001)] if v.time <= t < v.end]
        if not near and not visits:
            return None
        best = min(near, key=lambda p: (abs(t - p.time), p.accuracy if p.accuracy is not None else MAX_ACCURACY)) if near else visits[0]
        gap = abs(t - best.time) if near else 0
        # Discard conflicting fixes and crossings rather than interpolating through transit or gaps.
        rivals = [p for p in near if abs(p.time - t) <= gap + 10]
        if any(distance(best, p) > 500 for p in rivals + visits):
            return {"conflict": True}
        return {"area": [round(best.lat, 2), round(best.lon, 2)], "source": best.source,
                "seconds": round(gap) if near else None}


def inspect(project, items, body):
    files = body.get("files", [])
    zone = body.get("zone", "")
    correction = body.get("correction", 0)
    if (not isinstance(files, list) or any(not isinstance(f, str) for f in files)
            or zone not in ("", *ZONES) or type(correction) is not int or abs(correction) > 86400):
        raise HTTPException(400, "Check the trip files, camera zone and clock correction.")
    history = History([point for n, raw in enumerate(files, 1) for point in parse(raw, n)])
    photos = []
    counts = dict.fromkeys(ZONES, 0)
    for item in items:
        if item["kind"] != "image":
            continue
        clock = camera_time(project_media.original_path(project, item))
        match = None
        if clock and files:
            match = history.match(instant(clock, zone, correction))
            if clock.tzinfo is None:
                for choice in counts:
                    candidate = history.match(instant(clock, choice, correction))
                    if candidate and "area" in candidate:
                        counts[choice] += 1
        photos.append({"id": item["id"], "clock": clock.isoformat(" ") if clock else None,
                       "hasZone": bool(clock and clock.tzinfo), "match": match})
    return {"photos": photos, "counts": counts}
