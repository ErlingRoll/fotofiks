"""Local photographic preferences shared by the projects in one Fotofiks library."""
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import median
from uuid import uuid4

from starlette.exceptions import HTTPException

from . import project_edits


def attach(database: sqlite3.Connection, project: Path):
    # Attach to the project transaction so saving (or undoing) and learning succeed together.
    database.execute("ATTACH DATABASE ? AS taste", (str(project.parent / "navi.sqlite3"),))
    database.execute("CREATE TABLE IF NOT EXISTS taste.notes (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    database.execute("""CREATE TABLE IF NOT EXISTS taste.lessons (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, sample TEXT NOT NULL
    )""")


def learning(database: sqlite3.Connection) -> bool:
    return database.execute("SELECT value FROM taste.notes WHERE key = 'learning'").fetchone() != ("off",)


def preferences(project: Path, update: dict | None = None) -> dict:
    with closing(sqlite3.connect(":memory:")) as db, db:
        attach(db, project)
        if update is not None:
            from .project_media import read_text

            if type(update.get("learning")) is not bool or not {"notes", "direction"} <= update.keys():
                raise HTTPException(400, "Supply your style and project direction.")
            db.executemany("INSERT OR REPLACE INTO taste.notes VALUES (?, ?)", [
                ("notes", read_text(update, "notes", 400)),
                (project.name, read_text(update, "direction", 400)),
                ("learning", "on" if update["learning"] else "off"),
            ])
            if update.get("forget") is True:
                db.execute("DELETE FROM taste.lessons")
        notes = dict(db.execute("SELECT key, value FROM taste.notes WHERE key IN ('notes', ?)", (project.name,)))
        history = db.execute("SELECT project, sample FROM taste.lessons ORDER BY rowid DESC LIMIT 12").fetchall()
        reference = next((sample for owner, sample in history
                          if owner == project.name and sample.startswith("Saved album")), None)
        default = ""
        if project.name not in notes and (project / "project.json").is_file():
            default = project_edits.read_record(project / "project.json").get("brief", "")
        return {"notes": notes.get("notes", ""), "direction": notes.get(project.name, default),
                "learning": learning(db), "lessons": [sample for _, sample in history], "albumLook": reference}


def describe(changes: list[dict], proposed: dict | None = None) -> str:
    """Retain choices, never image data, filenames, prompts or caption contents."""
    parts = []
    settings = [change["adjustments"] for change in changes if "adjustments" in change]
    if settings:
        for key in ("brightness", "contrast", "saturation", "warmth"):
            value = round(median(s[key] for s in settings))
            if proposed and value != proposed[key]:
                parts.append(f"{key} {proposed[key]} → {value}")
            elif value:
                parts.append(f"{key} {value}")
        for key in ("exposure", "highlights", "shadows", "temperature", "tint", "sharpen", "denoise"):
            value = round(median(s.get(key, 0) for s in settings))
            if proposed and value != proposed.get(key, 0):
                parts.append(f"{key} {proposed.get(key, 0)} → {value}")
            elif value:
                parts.append(f"{key} {value}")
        if not parts:
            parts.append("neutral color")
        crops = Counter(s["crop"] for s in settings)
        if (crop := crops.most_common(1)[0][0]) != "original":
            parts.append(crop + " crop")
    styles = Counter(c["style"] for c in changes if "style" in c)
    if styles:
        parts.append(styles.most_common(1)[0][0] + " text")
    lengths = [len(c["caption"]) for c in changes if "caption" in c]
    if lengths:
        parts.append(f"caption ~{round(median(lengths))} characters")
    overlays = [c["overlay"] for c in changes if "overlay" in c]
    if overlays:
        parts.append("overlay " + overlays[0]["appearance"] if overlays[0] else "no overlay")
    if any("title" in change for change in changes):
        parts.append("titles")
    return ", ".join(parts)


def record(db: sqlite3.Connection, project: Path, label: str, sample: str) -> str | None:
    if not sample:
        return None
    attach(db, project)
    if not learning(db):
        return None
    key = uuid4().hex
    db.execute("INSERT INTO taste.lessons VALUES (?, ?, ?)", (key, project.name, f"{label} · {sample}"))
    db.execute("DELETE FROM taste.lessons WHERE rowid NOT IN (SELECT rowid FROM taste.lessons ORDER BY rowid DESC LIMIT 12)")
    return key


def undo(db: sqlite3.Connection, project: Path, key: str | None):
    if key is not None:
        if not isinstance(key, str):
            raise HTTPException(400, "Invalid style history entry.")
        attach(db, project)
        db.execute("DELETE FROM taste.lessons WHERE project = ? AND id = ?", (project.name, key))
