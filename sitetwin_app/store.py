"""SiteTwin's projects, on disk: one SQLite database and one folder per project.

Everything lives under ``SITETWIN_DATA_DIR`` (``./data`` when it is not set), so
the code can be replaced without touching anybody's models or videos.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner       TEXT NOT NULL,
    name        TEXT NOT NULL,
    created     REAL NOT NULL,
    latitude    REAL,
    longitude   REAL,
    elevation   REAL,
    location_from TEXT,            -- 'ifc' or 'typed'
    model_name  TEXT,
    model_summary TEXT             -- JSON from ifc.summarise
);
CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    owner       TEXT NOT NULL,
    quality     TEXT NOT NULL,
    seconds     REAL NOT NULL,
    status      TEXT NOT NULL,       -- queued, running, done, failed
    percent     REAL NOT NULL DEFAULT 0,
    message     TEXT,
    worker      TEXT,
    created     REAL NOT NULL,
    started     REAL,
    finished    REAL,
    video       TEXT
);
CREATE TABLE IF NOT EXISTS devices (    -- PCs of people's own that make their free films (Sketch ProMax in Revit)
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner       TEXT NOT NULL,
    name        TEXT NOT NULL,
    token_hash  TEXT NOT NULL UNIQUE,
    created     REAL NOT NULL,
    seen        REAL
);
CREATE TABLE IF NOT EXISTS pair_codes (  -- one-time codes that connect a PC, copied from the Film tab
    code        TEXT PRIMARY KEY,
    owner       TEXT NOT NULL,
    created     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (    -- the site's own settings: the model and map keys the PCs need
    name        TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen (
    name        TEXT PRIMARY KEY,  -- 'worker': the last time a render machine asked for work
    at          REAL NOT NULL,
    detail      TEXT
);
"""

QUALITIES = ("preview", "draft", "final", "4k")
#: Where a film is rendered: 'free' on the person's own PC (tools/windows), or 'gpu' on Modal's
#: paid GPUs.
ENGINES = ("free", "gpu")
#: Columns added after the first release, added to an older database when it is opened.
LATER_COLUMNS = {
    "jobs": [("stage", "TEXT"), ("frames_done", "INTEGER"), ("frames_total", "INTEGER"),
             ("gpus", "INTEGER"), ("updated", "REAL"), ("cost", "REAL"), ("preview", "TEXT"),
             ("kind", "TEXT"),              # 'film' (NULL in older rows) or 'survey'
             ("options", "TEXT"),           # the film options chosen on the page (JSON)
             ("engine", "TEXT"),            # 'free' (the person's own PC) or 'gpu' (Modal; NULL in older rows)
             ("chunks", "TEXT")],           # a film split over machines: frames done by each, {first: done}
    # the project's drone survey: what was sent, how far it is (queued, running, ready, failed),
    # what the worker said, survey.json once made, and where the person placed it
    "projects": [("survey_name", "TEXT"), ("survey_state", "TEXT"), ("survey_message", "TEXT"),
                 ("survey_info", "TEXT"), ("survey_place", "TEXT")],
}
#: What a survey's placement may hold, with its limits.
PLACE_FIELDS = {"east": (-5000.0, 5000.0), "north": (-5000.0, 5000.0), "up": (-500.0, 500.0),
                "turn": (-360.0, 360.0), "width": (0.0, 20000.0), "scale": (0.01, 100.0)}
#: Free films are made on a PC of the person's own (tools/windows), one film at a time.
#: Seconds a frame before that PC has made one (a recent NVIDIA card; Cycles on its GPU, about
#: as fast as Modal's L4), then what it last measured for each quality; and the setup a film
#: takes (surroundings and scene) before its first frame.
PC_SECONDS_PER_FRAME = {"preview": 1.5, "draft": 5.0, "final": 16.0, "4k": 60.0}
PC_SETUP_SECONDS = 420


#: The film options a person can choose on the page: surroundings, the opening from space, the
#: bay length of marine works (built end-on from the root), the hour of their one steady light,
#: the camera's travel round the site (degrees), how many people work, the first day on site
#: (for the clock and the sun), the captions, and the title on the film.
SURROUNDINGS = ("model", "google")
CAPTIONS = ("full", "light", "credits")
NUMBER_OPTIONS = {"bays": (0.0, 200.0, float), "hour": (6, 18, int), "camera": (0.0, 360.0, float),
                  "crews": (0.0, 2.0, float)}
FILM_OPTION_KEYS = ("surroundings", "fly_in", "bays", "hour", "camera", "crews", "start", "captions", "title", "closeups")


def clean_film_options(raw: Any) -> dict[str, Any]:
    """Film options (a dict, or its JSON), checked: unknown or out-of-range values are dropped,
    so an old job or a hand-made request falls back to the defaults."""
    import datetime as dt
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raw = {}
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    if raw.get("surroundings") in SURROUNDINGS:
        out["surroundings"] = raw["surroundings"]
    if raw.get("captions") in CAPTIONS:
        out["captions"] = raw["captions"]
    if raw.get("closeups") not in (None, ""):
        out["closeups"] = str(raw["closeups"]).lower() in ("1", "true", "yes", "on")
    if raw.get("fly_in") not in (None, ""):
        out["fly_in"] = str(raw["fly_in"]).lower() in ("1", "true", "yes", "on")
    for key, (lo, hi, kind) in NUMBER_OPTIONS.items():
        if raw.get(key) in (None, ""):
            continue
        try:
            v = kind(float(raw[key]))
        except (TypeError, ValueError):
            continue
        if lo <= v <= hi:
            out[key] = v
    try:
        start = dt.date.fromisoformat(str(raw.get("start") or ""))
        if 1990 <= start.year <= 2100:
            out["start"] = start.isoformat()
    except ValueError:
        pass
    title = " ".join(str(raw.get("title") or "").split())[:80]
    if title:
        out["title"] = title
    return out


#: What a render goes through, in order, as the worker reports it.
JOB_STAGES = ("queued", "starting", "surroundings", "scene", "frames", "joining", "uploading", "done")
#: A job a worker took and has not reported on for this long is offered again.
STALE_SECONDS = 30 * 60


class StoreError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def data_folder() -> Path:
    return Path(os.environ.get("SITETWIN_DATA_DIR") or Path.cwd() / "data")


class Store:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or data_folder())
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)
            for table, cols in LATER_COLUMNS.items():
                have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in cols:
                    if name not in have:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.folder / "sitetwin.db")
        db.row_factory = sqlite3.Row
        return db

    def project_folder(self, pid: int) -> Path:
        folder = self.folder / "projects" / str(pid)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["model_summary"] = json.loads(out["model_summary"]) if out["model_summary"] else None
        for key in ("survey_info", "survey_place"):
            out[key] = json.loads(out[key]) if out.get(key) else None
        return out

    def projects(self, owner: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM projects WHERE owner=? ORDER BY created DESC", (owner,))
            return [self._row(r) for r in rows]

    def project(self, owner: str, pid: int) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT * FROM projects WHERE id=? AND owner=?", (pid, owner)).fetchone()
        if row is None:
            raise StoreError(404, "There is no such project.")
        return self._row(row)

    def create(self, owner: str, name: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            raise StoreError(400, "Give the project a name.")
        with self._db() as db:
            cur = db.execute("INSERT INTO projects (owner, name, created) VALUES (?,?,?)",
                             (owner, name[:200], time.time()))
            pid = cur.lastrowid
        return self.project(owner, pid)

    def rename(self, owner: str, pid: int, name: str) -> dict[str, Any]:
        self.project(owner, pid)
        name = (name or "").strip()
        if not name:
            raise StoreError(400, "Give the project a name.")
        self._update(pid, {"name": name[:200]})
        return self.project(owner, pid)

    def set_model(self, owner: str, pid: int, filename: str, summary: dict[str, Any]) -> dict[str, Any]:
        project = self.project(owner, pid)
        fields: dict[str, Any] = {"model_name": filename, "model_summary": json.dumps(summary)}
        # The model's own location wins over nothing, never over one typed in.
        if project["location_from"] != "typed" and summary.get("latitude") is not None:
            fields.update(latitude=summary["latitude"], longitude=summary["longitude"],
                          elevation=summary.get("elevation"), location_from="ifc")
        self._update(pid, fields)
        return self.project(owner, pid)

    def set_location(self, owner: str, pid: int, latitude: float, longitude: float,
                     elevation: float | None = None) -> dict[str, Any]:
        self.project(owner, pid)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise StoreError(400, "That is not a place on Earth.")
        self._update(pid, {"latitude": latitude, "longitude": longitude,
                           "elevation": elevation, "location_from": "typed"})
        return self.project(owner, pid)

    def delete(self, owner: str, pid: int) -> None:
        self.project(owner, pid)
        with self._db() as db:
            db.execute("DELETE FROM jobs WHERE project_id=?", (pid,))
            db.execute("DELETE FROM projects WHERE id=?", (pid,))

    # ---- render jobs ----------------------------------------------------------------

    def queue_render(self, owner: str, pid: int, quality: str = "draft", seconds: float = 150,
                     options: dict[str, Any] | None = None, engine: str = "free") -> dict[str, Any]:
        project = self.project(owner, pid)
        if not project["model_name"]:
            raise StoreError(400, "Upload the IFC model first.")
        if project["latitude"] is None:
            raise StoreError(400, "Set the location first: the surroundings are fetched from it.")
        if quality not in QUALITIES:
            raise StoreError(400, "Unknown quality.")
        if engine not in ENGINES:
            raise StoreError(400, "Unknown way of rendering.")
        seconds = float(seconds)
        if not 10 <= seconds <= 600:
            raise StoreError(400, "A film runs between 10 seconds and 10 minutes.")
        with self._db() as db:
            busy = db.execute("SELECT id FROM jobs WHERE project_id=? AND status IN ('queued','running') "
                              "AND COALESCE(kind,'film')='film'", (pid,)).fetchone()
            if busy:
                raise StoreError(409, "A video of this project is already being made.")
            if project.get("survey_state") in ("queued", "running"):
                raise StoreError(409, "The drone survey is still being made: the film waits for it.")
            cur = db.execute("INSERT INTO jobs (project_id, owner, quality, seconds, status, stage, created, kind, "
                             "options, engine) VALUES (?,?,?,?,'queued','queued',?,'film',?,?)",
                             (pid, owner, quality, seconds, time.time(), json.dumps(clean_film_options(options)), engine))
            jid = cur.lastrowid
        return self.job(jid)

    def job(self, jid: int) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if row is None:
            raise StoreError(404, "There is no such job.")
        return dict(row)

    def jobs(self, owner: str, pid: int, kind: str = "film") -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM jobs WHERE project_id=? AND owner=? AND COALESCE(kind,'film')=? "
                              "ORDER BY id DESC", (pid, owner, kind)).fetchall()
        return [dict(r) for r in rows]

    # ---- the drone survey -------------------------------------------------------------

    def queue_survey(self, owner: str, pid: int, name: str) -> dict[str, Any]:
        """A survey was sent (a video, photos or a finished model): the worker makes it ready."""
        self.project(owner, pid)
        with self._db() as db:
            db.execute("UPDATE jobs SET status='failed', message='Replaced by a newer survey.', finished=? "
                       "WHERE project_id=? AND kind='survey' AND status IN ('queued','running')", (time.time(), pid))
            cur = db.execute("INSERT INTO jobs (project_id, owner, quality, seconds, status, stage, created, kind) "
                             "VALUES (?,?,'survey',0,'queued','queued',?,'survey')", (pid, owner, time.time()))
            jid = cur.lastrowid
        self._update(pid, {"survey_name": name[:200], "survey_state": "queued", "survey_info": None,
                           "survey_message": "Waiting for the cloud machine"})
        return self.job(jid)

    def survey_done(self, jid: int, info: dict[str, Any] | None, message: str = "") -> dict[str, Any]:
        """The worker finished a survey job: ``info`` is its survey.json, or None if it failed."""
        job = self.job(jid)
        with self._db() as db:
            db.execute("UPDATE jobs SET status=?, message=?, finished=?, updated=?, percent=?, stage=? WHERE id=?",
                       ("done" if info else "failed", (message or "")[:1000], time.time(), time.time(),
                        100.0 if info else 0.0, "done" if info else None, jid))
        self._update(job["project_id"], {"survey_state": "ready" if info else "failed",
                                         "survey_info": json.dumps(info) if info else None,
                                         "survey_message": (message or "")[:1000]})
        return self.job(jid)

    def survey_progress(self, pid: int, message: str) -> None:
        self._update(pid, {"survey_state": "running", "survey_message": (message or "")[:300]})

    def set_survey_place(self, owner: str, pid: int, place: dict[str, Any]) -> dict[str, Any]:
        self.project(owner, pid)
        clean: dict[str, float] = {}
        for key, (lo, hi) in PLACE_FIELDS.items():
            v = place.get(key)
            if v in (None, ""):
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise StoreError(400, f"The survey's {key} must be a number.")
            if not lo <= f <= hi:
                raise StoreError(400, f"The survey's {key} must be between {lo:g} and {hi:g}.")
            clean[key] = f
        self._update(pid, {"survey_place": json.dumps(clean)})
        return self.project(owner, pid)

    def drop_survey(self, owner: str, pid: int) -> None:
        self.project(owner, pid)
        with self._db() as db:
            db.execute("UPDATE jobs SET status='failed', message='Survey removed.', finished=? "
                       "WHERE project_id=? AND kind='survey' AND status IN ('queued','running')", (time.time(), pid))
        self._update(pid, {"survey_name": None, "survey_state": None, "survey_info": None,
                           "survey_message": None, "survey_place": None})

    @staticmethod
    def _which(engine: str) -> str:
        if engine == "free":
            return "COALESCE(kind,'film')='film' AND engine='free'"
        return "(kind='survey' OR COALESCE(engine,'gpu')='gpu')"

    def waiting(self, engine: str = "gpu", owner: str | None = None) -> int:
        """How many jobs for this kind of machine wait (or were dropped by a quiet worker)."""
        mine, args = ("AND owner=?", (owner,)) if owner else ("", ())
        with self._db() as db:
            return db.execute(f"SELECT COUNT(*) FROM jobs WHERE ({self._which(engine)}) {mine} AND (status='queued' OR "
                              "(status='running' AND COALESCE(updated, started) < ?))",
                              (*args, time.time() - STALE_SECONDS)).fetchone()[0]

    def claim(self, worker: str, engine: str = "gpu", owner: str | None = None) -> dict[str, Any] | None:
        """The oldest waiting job (or one whose worker went quiet), now running for this worker.
        ``engine='free'``: only films for GitHub's free runners; otherwise (the paid cloud machine)
        drone surveys and the films asked for on GPUs."""
        now = time.time()
        which = self._which(engine)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                f"SELECT * FROM jobs WHERE ({which}) {'AND owner=?' if owner else ''} AND (status='queued' OR "
                "(status='running' AND COALESCE(updated, started) < ?)) ORDER BY id LIMIT 1",
                (*((owner,) if owner else ()), now - STALE_SECONDS)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET status='running', worker=?, started=?, updated=?, percent=0, message=?, "
                       "stage='starting', frames_done=0, chunks=NULL WHERE id=?",
                       (worker[:100], now, now, "Picked up by the render machine", row["id"]))
        return self.job(row["id"])

    def progress(self, jid: int, percent: float, message: str, **more: Any) -> None:
        """What the worker says it is doing. ``more`` may carry stage, frames_done, frames_total, gpus, cost."""
        fields: dict[str, Any] = {"percent": max(0.0, min(100.0, float(percent))),
                                  "message": (message or "")[:300], "updated": time.time()}
        if more.get("stage") in JOB_STAGES:
            fields["stage"] = more["stage"]
        for key in ("frames_done", "frames_total", "gpus"):
            if more.get(key) is not None:
                fields[key] = int(more[key])
        if more.get("cost") is not None:
            fields["cost"] = float(more["cost"])
        with self._db() as db:
            if more.get("chunk") is not None and more.get("chunk_done") is not None:
                # one of several runners: the film's frames done are the sum of theirs
                row = db.execute("SELECT chunks, frames_total FROM jobs WHERE id=?", (jid,)).fetchone()
                done = json.loads(row["chunks"] or "{}") if row else {}
                done[str(int(more["chunk"]))] = int(more["chunk_done"])
                fields["chunks"] = json.dumps(done)
                fields["frames_done"] = sum(done.values())
                total = fields.get("frames_total") or (row["frames_total"] if row else None)
                if total:
                    fields["percent"] = max(fields["percent"], min(95.0, 10.0 + 85.0 * fields["frames_done"] / total))
            cols = ", ".join(f"{k}=?" for k in fields)
            db.execute(f"UPDATE jobs SET {cols} WHERE id=? AND status='running'", (*fields.values(), jid))

    def set_preview(self, jid: int, name: str) -> None:
        with self._db() as db:
            db.execute("UPDATE jobs SET preview=?, updated=? WHERE id=?", (name, time.time(), jid))

    def finish(self, jid: int, video: str | None, message: str = "") -> dict[str, Any]:
        status = "done" if video else "failed"
        with self._db() as db:
            db.execute("UPDATE jobs SET status=?, video=?, message=?, finished=?, updated=?, percent=?, stage=? "
                       "WHERE id=?", (status, video, (message or "")[:1000], time.time(), time.time(),
                                      100.0 if video else 0.0, "done" if video else None, jid))
        return self.job(jid)

    def cancel(self, owner: str, pid: int, jid: int) -> dict[str, Any]:
        job = self.job(jid)
        if job["project_id"] != pid or job["owner"] != owner:
            raise StoreError(404, "There is no such job.")
        if job["status"] not in ("queued", "running"):
            raise StoreError(409, "That video is not being made.")
        return self.finish(jid, None, "Stopped by you.")

    # ---- PCs that make free films ---------------------------------------------------------

    PAIR_SECONDS = 30 * 60

    def pair_code(self, owner: str) -> str:
        """A one-time code to connect a PC of this person's (valid half an hour)."""
        import secrets
        code = secrets.token_urlsafe(9)
        with self._db() as db:
            db.execute("DELETE FROM pair_codes WHERE created < ?", (time.time() - self.PAIR_SECONDS,))
            db.execute("INSERT INTO pair_codes (code, owner, created) VALUES (?,?,?)", (code, owner, time.time()))
        return code

    def pair(self, code: str, name: str) -> str:
        """Use a code: the PC gets its own token (shown once), for its owner's free films only."""
        import hashlib
        import secrets
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM pair_codes WHERE code=? AND created >= ?",
                             (str(code), time.time() - self.PAIR_SECONDS)).fetchone()
            if row is None:
                raise StoreError(404, "That connect code is not valid any more: copy a new one from the Film tab.")
            db.execute("DELETE FROM pair_codes WHERE code=?", (code,))
            token = "pc_" + secrets.token_urlsafe(32)
            db.execute("INSERT INTO devices (owner, name, token_hash, created) VALUES (?,?,?,?)",
                       (row["owner"], (" ".join(str(name).split()) or "PC")[:60],
                        hashlib.sha256(token.encode()).hexdigest(), time.time()))
        return token

    def device(self, token: str) -> dict[str, Any] | None:
        """The PC this token belongs to (and it is seen now), or None."""
        import hashlib
        if not token.startswith("pc_"):
            return None
        h = hashlib.sha256(token.encode()).hexdigest()
        with self._db() as db:
            row = db.execute("SELECT * FROM devices WHERE token_hash=?", (h,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE devices SET seen=? WHERE id=?", (time.time(), row["id"]))
        return dict(row)

    def devices(self, owner: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("SELECT id, name, created, seen FROM devices WHERE owner=? ORDER BY COALESCE(seen, created) DESC",
                              (owner,)).fetchall()
        return [dict(r) for r in rows]

    def forget_device(self, owner: str, did: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM devices WHERE id=? AND owner=?", (did, owner))

    def setting(self, name: str) -> str:
        with self._db() as db:
            row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        return row["value"] if row else ""

    def set_setting(self, name: str, value: str) -> None:
        with self._db() as db:
            db.execute("INSERT INTO settings (name, value) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                       (name, value))

    def saw(self, name: str, detail: str = "") -> None:
        with self._db() as db:
            db.execute("INSERT INTO seen (name, at, detail) VALUES (?,?,?) "
                       "ON CONFLICT(name) DO UPDATE SET at=excluded.at, detail=excluded.detail",
                       (name, time.time(), detail[:200]))

    def last_seen(self, name: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM seen WHERE name=?", (name,)).fetchone()
        return dict(row) if row else None

    def _update(self, pid: int, fields: dict[str, Any]) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._db() as db:
            db.execute(f"UPDATE projects SET {cols} WHERE id=?", (*fields.values(), pid))
