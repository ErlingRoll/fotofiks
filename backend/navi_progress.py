"""One durable Navi job per source and workflow. Keep receipts, never the preview images."""
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from starlette.exceptions import HTTPException


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class Journal:
    def __init__(self, path: Path, job_id: str):
        self.path = path
        self.id = job_id

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM job WHERE id=?", (self.id,)).fetchone():
                raise HTTPException(409, "This job was replaced. Refresh to continue.")
            yield db

    @classmethod
    def start(cls, path, job, host, inputs):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS job(id TEXT PRIMARY KEY, status TEXT, host TEXT, inputs TEXT, thread TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS calls(digest TEXT PRIMARY KEY, message TEXT UNIQUE, reply TEXT)")
            db.execute("DELETE FROM calls")
            db.execute("DELETE FROM job")
            db.execute("INSERT INTO job VALUES(?,?,?,?,NULL)",
                       (job.id, json.dumps(job.report()), host, json.dumps(inputs)))
        return cls(path, job.id)

    @classmethod
    def load(cls, path, kind):
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path)) as db:
            row = db.execute("SELECT status, (SELECT count(*) FROM calls WHERE reply IS NOT NULL) FROM job").fetchone()
        if not row:
            return None
        job = kind(**json.loads(row[0]))
        job._journal = cls(path, job.id)
        job.saved = row[1]
        if job.state == "running":
            job.state = "cancelled" if job.cancelled else "paused"
        return job

    def inputs(self, host):
        with self.transaction() as db:
            expected, inputs = db.execute("SELECT host, inputs FROM job").fetchone()
            if host != expected:
                raise HTTPException(409, "The Navi server changed. Reconnect to the original server to resume.")
            return json.loads(inputs)

    def save(self, job):
        with self.transaction() as db:
            db.execute("UPDATE job SET status=?", (json.dumps(job.report()),))

    def clear(self):
        with self.transaction() as db:
            db.execute("DELETE FROM calls")
            db.execute("DELETE FROM job")

    def bind(self, thread):
        with self.transaction() as db:
            if not db.execute("UPDATE job SET thread=? WHERE thread IS NULL OR thread=?", (thread, thread)).rowcount:
                raise HTTPException(409, "The original Navi chat is unavailable. Start over to use a new chat.")

    def receipt(self, data):
        digest = fingerprint(data)
        with self.transaction() as db:
            row = db.execute("SELECT message, reply FROM calls WHERE digest=?", (digest,)).fetchone()
            if row:
                return row[0], True, row[1]
            message = str(uuid4())
            db.execute("INSERT INTO calls VALUES(?,?,NULL)", (digest, message))
            return message, False, None

    def reject(self, data):
        # A confirmed, malformed correction needs another chance on manual resume.
        with self.transaction() as db:
            return db.execute("DELETE FROM calls WHERE digest=? AND reply IS NOT NULL", (fingerprint(data),)).rowcount

    def complete(self, message, reply):
        with self.transaction() as db:
            db.execute("UPDATE calls SET reply=? WHERE message=?", (reply, message))
