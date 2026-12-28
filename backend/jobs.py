"""Local, durable SQLite queue. Transactions fence claims across worker restarts."""
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
import uuid

logger = logging.getLogger("mixlab.jobs")
ROOT = Path(__file__).resolve().parents[1]
MAX_PENDING = 2000
MAX_ATTEMPTS = 3
LEASE_SECONDS = 360  # exceeds the bounded analysis/render subprocess timeout
CACHE_SECONDS = 7 * 86400


def job_root():
    return Path(os.getenv("MIXLAB_JOB_DIR", ROOT / ".mixlab-jobs")).expanduser().resolve()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class QueueFull(Exception):
    pass


class JobStore:
    def __init__(self, root=None, clock=time.time):
        self.root = Path(root or job_root())
        self.root.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    available REAL NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    claim TEXT, lease REAL, result TEXT, error TEXT
                );
                CREATE INDEX IF NOT EXISTS jobs_pending ON jobs(status, available, created);
                CREATE TABLE IF NOT EXISTS workers (id TEXT PRIMARY KEY, seen REAL NOT NULL);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "jobs.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def row(row):
        if row is None:
            return None
        data = dict(row)
        for field in ("payload", "result"):
            data[field] = json.loads(data[field]) if data[field] else None
        return data

    def get(self, job_id):
        with self.connect() as db:
            return self.row(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    def enqueue(self, kind, payload, *, revive=False):
        job_id = digest([kind, payload])
        now = self.clock()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = self.row(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
            if old and not (revive and old["status"] in ("failed", "succeeded")):
                return old
            count = db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
            if count >= MAX_PENDING:
                raise QueueFull("Local queue is full; try again later.")
            if old:
                db.execute("""UPDATE jobs SET status='queued',attempts=0,available=?,updated=?,
                              claim=NULL,lease=NULL,result=NULL,error=NULL WHERE id=?""",
                           (now, now, job_id))
            else:
                db.execute("""INSERT INTO jobs(id,kind,payload,status,available,created,updated)
                              VALUES(?,?,?,'queued',?,?,?)""",
                           (job_id, kind, json.dumps(payload), now, now, now))
            return self.row(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    def claim(self):
        now = self.clock()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE jobs SET status=CASE WHEN attempts>=? THEN 'failed' ELSE 'queued' END,
                          claim=NULL,lease=NULL,available=?,updated=?,error='Worker lease expired'
                          WHERE status='running' AND lease<=?""", (MAX_ATTEMPTS, now, now, now))
            row = db.execute("""SELECT id FROM jobs WHERE status='queued' AND available<=?
                                ORDER BY CASE kind WHEN 'render' THEN 0 ELSE 1 END, created,id LIMIT 1""",
                             (now,)).fetchone()
            if not row:
                return None
            job_id = row["id"]
            db.execute("""UPDATE jobs SET status='running',attempts=attempts+1,claim=?,lease=?,updated=?
                          WHERE id=?""", (uuid.uuid4().hex, now+LEASE_SECONDS, now, job_id))
            return self.row(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    def finish(self, job, result=None, error=None, retryable=False):
        now = self.clock()
        retry = error is not None and retryable and job["attempts"] < MAX_ATTEMPTS
        status = "queued" if retry else "failed" if error is not None else "succeeded"
        available = now + 5 * 2 ** (job["attempts"]-1) if retry else now
        with self.connect() as db:
            changed = db.execute("""UPDATE jobs SET status=?,available=?,updated=?,claim=NULL,lease=NULL,
                                     result=?,error=? WHERE id=? AND status='running' AND claim=? AND lease>?""",
                                 (status, available, now, json.dumps(result) if result is not None else None,
                                  error, job["id"], job["claim"], now)).rowcount
        if changed:
            logger.info("job_finished id=%s kind=%s status=%s attempt=%s", job["id"], job["kind"], status, job["attempts"])
        return bool(changed)

    def heartbeat(self, worker_id):
        now = self.clock()
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO workers VALUES (?,?)", (worker_id, now))
            db.execute("DELETE FROM workers WHERE seen<?", (now-60,))

    def health(self):
        now = self.clock()
        with self.connect() as db:
            counts = {row[0]:row[1] for row in db.execute("SELECT status,count(*) FROM jobs GROUP BY status")}
            workers = db.execute("SELECT count(*) FROM workers WHERE seen>=?", (now-15,)).fetchone()[0]
        return {"status":"ready" if workers else "worker_offline", "workers":workers,
                "counts":{key:counts.get(key,0) for key in ("queued","running","succeeded","failed")}}

    def prune(self):
        # Keep analysis ledger (deduplication across restarts); expire render artifacts/rows.
        cutoff = self.clock() - CACHE_SECONDS
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""SELECT id,result FROM jobs WHERE kind='render'
                                 AND status IN ('succeeded','failed') AND updated<?""", (cutoff,)).fetchall()
            for row in rows:
                if row["result"]:
                    name = json.loads(row["result"]).get("artifact","")
                    if name and Path(name).name == name:
                        (self.root / name).unlink(missing_ok=True)
                db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
            # Recover abandoned claim artifacts left by an interrupted process.
            active = {json.loads(r[0]).get("artifact") for r in db.execute(
                "SELECT result FROM jobs WHERE kind='render' AND result IS NOT NULL")}
            for path in self.root.glob("*.wav"):
                if path.name not in active and path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)

    def public(self, job):
        return {key:job[key] for key in ("id","kind","status","attempts","created","updated","error")} | {
            "result": ({key:value for key,value in (job["result"] or {}).items() if key != "artifact"}
                       if job["status"] == "succeeded" else None)}
