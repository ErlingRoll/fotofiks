import re
import sqlite3
from contextlib import closing
from pathlib import Path
from unicodedata import category, normalize
from uuid import uuid4

from starlette.exceptions import HTTPException
from starlette.requests import Request


def database_path(library: Path) -> Path:
    return library / "library-folders.sqlite3"


def list_folders(library: Path) -> list[dict]:
    path = database_path(library)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as database:
        if not has_table(database, "folders"):
            return []
        return [
            {"id": folder_id, "parentId": parent or None, "name": name}
            for folder_id, parent, name in database.execute(
                "SELECT id, parent_id, name FROM folders ORDER BY name_key, id"
            )
        ]


def has_table(database: sqlite3.Connection, name: str) -> bool:
    return database.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def require_folder(library: Path, folder_id: object) -> str | None:
    if folder_id is None:
        return None
    if not isinstance(folder_id, str) or not re.fullmatch(r"[0-9a-f]{32}", folder_id):
        raise HTTPException(400, "Choose a library folder.")
    path = database_path(library)
    if path.is_file():
        with closing(sqlite3.connect(path)) as database:
            if has_table(database, "folders") and database.execute(
                "SELECT 1 FROM folders WHERE id = ?", (folder_id,)
            ).fetchone():
                return folder_id
    raise HTTPException(404, "This library folder could not be found.")


def create_folder(library: Path, parent: str | None, name: object) -> dict:
    name = normalize("NFC", name.strip()) if isinstance(name, str) else ""
    if (
        not 1 <= len(name) <= 80 or name.endswith(".")
        or any(character in '/\\:*?"<>|' or category(character) in ("Cc", "Cs") for character in name)
    ):
        raise HTTPException(400, "Enter a folder name of up to 80 characters without path symbols or a trailing period.")

    library.mkdir(parents=True, exist_ok=True)
    folder_id = uuid4().hex
    with closing(sqlite3.connect(database_path(library))) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS folders (
                id TEXT PRIMARY KEY,
                parent_id TEXT NOT NULL,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                UNIQUE (parent_id, name_key)
            )
        """)
        result = database.execute(
            "INSERT INTO folders VALUES (?, ?, ?, ?) ON CONFLICT (parent_id, name_key) DO NOTHING",
            (folder_id, parent or "", name, name.casefold()),
        )
        if not result.rowcount:
            raise HTTPException(409, "A folder with this name already exists here.")
    return {"id": folder_id, "parentId": parent, "name": name}


def placements(library: Path, *, item_id: str | None = None) -> dict[str, str | None]:
    path = database_path(library)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as database:
        if not has_table(database, "media_placements"):
            return {}
        if item_id is None:
            return dict(database.execute("SELECT item_id, folder_id FROM media_placements"))
        return dict(database.execute("SELECT item_id, folder_id FROM media_placements WHERE item_id = ?", (item_id,)))


def move_media(library: Path, item_ids: list[str], folder_id: str | None) -> None:
    # Keep original manifests immutable and move paired versions together in one transaction.
    with closing(sqlite3.connect(database_path(library))) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS media_placements (
                item_id TEXT PRIMARY KEY,
                folder_id TEXT
            )
        """)
        database.executemany(
            "INSERT INTO media_placements VALUES (?, ?) ON CONFLICT (item_id) DO UPDATE SET folder_id = excluded.folder_id",
            ((item_id, folder_id) for item_id in item_ids),
        )


async def read_payload(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Send folder requests as JSON.")
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(400, "Invalid folder request.") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Invalid folder request.")
    return body
