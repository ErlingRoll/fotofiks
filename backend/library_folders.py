import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from unicodedata import category, normalize
from uuid import uuid4

from starlette.exceptions import HTTPException
from starlette.requests import Request


def database_path(library: Path) -> Path:
    return library / "library-folders.sqlite3"


@contextmanager
def write_transaction(library: Path):
    library.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path(library))) as database, database:
        database.execute("BEGIN IMMEDIATE")
        yield database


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


def require_folder(library: Path, folder_id: object, *, database: sqlite3.Connection | None = None) -> str | None:
    if folder_id is None:
        return None
    if not isinstance(folder_id, str) or not re.fullmatch(r"[0-9a-f]{32}", folder_id):
        raise HTTPException(400, "Choose a library folder.")
    if database is not None:
        if has_table(database, "folders") and database.execute(
            "SELECT 1 FROM folders WHERE id = ?", (folder_id,)
        ).fetchone():
            return folder_id
    elif database_path(library).is_file():
        with closing(sqlite3.connect(database_path(library))) as reader:
            return require_folder(library, folder_id, database=reader)
    raise HTTPException(404, "This library folder could not be found.")


def create_folder(library: Path, parent: object, name: object) -> dict:
    with write_transaction(library) as database:
        parent = require_folder(library, parent, database=database)
        return insert_folder(database, parent, name)


def insert_folder(database: sqlite3.Connection, parent: str | None, name: object) -> dict:
    name = normalize("NFC", name.strip()) if isinstance(name, str) else ""
    if (
        not 1 <= len(name) <= 80 or name.endswith(".")
        or any(character in '/\\:*?"<>|' or category(character) in ("Cc", "Cs") for character in name)
    ):
        raise HTTPException(400, "Enter a folder name of up to 80 characters without path symbols or a trailing period.")

    folder_id = uuid4().hex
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


def archived_ids(library: Path, *, item_id: str | None = None) -> set[str]:
    if not database_path(library).is_file():
        return set()
    with closing(sqlite3.connect(database_path(library))) as db:
        if not has_table(db, "archived_media"):
            return set()
        if item_id is not None:
            return {item_id} if db.execute("SELECT 1 FROM archived_media WHERE item_id=?", (item_id,)).fetchone() else set()
        return {row[0] for row in db.execute("SELECT item_id FROM archived_media")}


def set_archived(database: sqlite3.Connection, item_ids: list[str], archived: bool) -> None:
    # Keep files and immutable manifests in place so digest checks still find them.
    database.execute("CREATE TABLE IF NOT EXISTS archived_media (item_id TEXT PRIMARY KEY)")
    command = "INSERT OR IGNORE INTO archived_media VALUES (?)" if archived else "DELETE FROM archived_media WHERE item_id=?"
    database.executemany(command, ((key,) for key in item_ids))


def placements(library: Path, *, item_id: str | None = None) -> dict[str, str | None]:
    path = database_path(library)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as database:
        return read_placements(database, item_id=item_id)


def read_placements(database: sqlite3.Connection, *, item_id: str | None = None) -> dict[str, str | None]:
    if not has_table(database, "media_placements"):
        return {}
    if item_id is None:
        return dict(database.execute("SELECT item_id, folder_id FROM media_placements"))
    return dict(database.execute("SELECT item_id, folder_id FROM media_placements WHERE item_id = ?", (item_id,)))


def move_media(database: sqlite3.Connection, item_ids: list[str], folder_id: str | None) -> None:
    # Keep original manifests immutable and move paired versions together in one transaction.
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


def subtree(library: Path, database: sqlite3.Connection, folder_id: str, current: str | None) -> list[dict]:
    require_folder(library, folder_id, database=database)
    rows = database.execute("""
        WITH RECURSIVE subtree(id, parent_id, name) AS (
            SELECT id, parent_id, name FROM folders WHERE id = ? AND parent_id = ?
            UNION ALL
            SELECT child.id, child.parent_id, child.name FROM folders child JOIN subtree ON child.parent_id = subtree.id
        )
        SELECT id, parent_id, name FROM subtree
    """, (folder_id, current or ""))
    folders = [{"id": child_id, "parentId": parent or None, "name": name} for child_id, parent, name in rows]
    if not folders:
        raise HTTPException(409, "Only folders inside the open folder can be deleted.")
    return folders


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
