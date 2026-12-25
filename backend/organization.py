import sqlite3
from contextlib import closing
from pathlib import Path


def read_labels(database: sqlite3.Connection, item_id: str | None = None) -> dict:
    query = "SELECT item_id, kind, name FROM media_labels"
    parameters = ()
    if item_id is not None:
        query += " WHERE item_id = ?"
        parameters = (item_id,)

    items = {}
    for media_id, kind, name in database.execute(query + " ORDER BY label_key", parameters):
        labels = items.setdefault(media_id, {"albums": [], "tags": []})
        labels[f"{kind}s"].append(name)
    return items


def media_metadata(library: Path, item_id: str | None = None) -> dict:
    path = library / "organization.sqlite3"
    if not path.is_file():
        return {}

    with closing(sqlite3.connect(path)) as database:
        # A reader can see the file as the first write is creating the schema.
        tables = {row[0] for row in database.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        items = read_labels(database, item_id) if "media_labels" in tables else {}
        if "photo_locations" in tables:
            query = "SELECT item_id, latitude, longitude FROM photo_locations"
            if item_id is not None:
                query += " WHERE item_id = ?"
            for key, lat, lng in database.execute(query, () if item_id is None else (item_id,)):
                item = items.setdefault(key, {"albums": [], "tags": []})
                item["location"] = {"lat": lat, "lng": lng}
        return items


def update_locations(library: Path, ids: list[str], location: dict | None) -> None:
    with closing(sqlite3.connect(library / "organization.sqlite3")) as database, database:
        database.execute("BEGIN IMMEDIATE")
        database.execute("""
            CREATE TABLE IF NOT EXISTS photo_locations (
                item_id TEXT PRIMARY KEY,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL
            )
        """)
        if location is None:
            database.executemany("DELETE FROM photo_locations WHERE item_id = ?", ((key,) for key in ids))
        else:
            database.executemany(
                "INSERT OR REPLACE INTO photo_locations (item_id, latitude, longitude) VALUES (?, ?, ?)",
                ((key, location["lat"], location["lng"]) for key in ids),
            )


def update_labels(library: Path, item_ids: list[str], kind: str, action: str, name: str) -> dict:
    with closing(sqlite3.connect(library / "organization.sqlite3")) as database, database:
        database.execute("BEGIN IMMEDIATE")
        database.execute("""
            CREATE TABLE IF NOT EXISTS media_labels (
                item_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                label_key TEXT NOT NULL,
                name TEXT NOT NULL,
                PRIMARY KEY (item_id, kind, label_key)
            )
        """)
        database.execute("""
            CREATE INDEX IF NOT EXISTS media_labels_lookup ON media_labels (kind, label_key)
        """)

        key = name.casefold()
        if action == "add":
            existing = database.execute(
                "SELECT name FROM media_labels WHERE kind = ? AND label_key = ? LIMIT 1", (kind, key)
            ).fetchone()
            display_name = existing[0] if existing else name
            database.executemany(
                "INSERT OR IGNORE INTO media_labels (item_id, kind, label_key, name) VALUES (?, ?, ?, ?)",
                ((item_id, kind, key, display_name) for item_id in item_ids),
            )
        else:
            database.executemany(
                "DELETE FROM media_labels WHERE item_id = ? AND kind = ? AND label_key = ?",
                ((item_id, kind, key) for item_id in item_ids),
            )

        return {
            item_id: read_labels(database, item_id).get(item_id, {"albums": [], "tags": []})
            for item_id in item_ids
        }
