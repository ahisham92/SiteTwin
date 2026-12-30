"""SiteTwin's web pages and API.

Who is signed in is decided by the site SiteTwin is mounted in (Project Control,
in front of ``/sitetwin``), which puts the account into the request under
``SITE_KEY``. SiteTwin has no sign-in of its own. Run alone for development
with ``SITETWIN_DEV_ACCOUNT=me python -m sitetwin_app``.
"""

from __future__ import annotations

import hmac
import json
import math
import os
import time
from typing import Any

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_file, url_for

from . import __version__, ifc
from .store import FILM_OPTION_KEYS, PC_SECONDS_PER_FRAME, PC_SETUP_SECONDS, Store, StoreError, clean_film_options

#: Where a mounting site says who is asking: {"id", "name", "login"}.
SITE_KEY = "sitetwin.site"

MAX_MODEL_MB = 500
#: What a drone survey may be sent as: video and its GPS track, photos, or a finished model.
SURVEY_TYPES = (".mp4", ".mov", ".avi", ".mkv", ".m4v", ".ts", ".srt", ".jpg", ".jpeg", ".tif", ".tiff",
                ".png", ".dng", ".zip", ".glb")

#: Answered without the site's sign-in: the stylesheet, and the render worker's API,
#: where every call carries the worker's own token (SITETWIN_WORKER_TOKEN).
def is_public(path: str) -> bool:
    return path.startswith("/static/") or path.startswith("/api/worker/") or path == "/api/pair"


#: The pipeline every project goes through, in order: (key, name, what it is).
STAGES = [
    ("model", "Model", "The IFC model exported from Revit."),
    ("location", "Location", "Where it stands: the real surroundings are rebuilt from it."),
    ("sequence", "Sequence", "The order it goes up in, storey by storey."),
    ("video", "Video", "The build as a film, made free on your own PC (or on paid cloud GPUs)."),
]

#: Each quality as offered on the page, with a rough render time per frame on one L4 GPU
#: (seconds) for the estimate shown before a film is made. Frame sizes match the worker's.
QUALITY_CHOICES = [
    ("preview", "Preview", "640 × 360", "To check the sequence. Quick and cheap.", 24, 2.0),
    ("draft", "Draft", "1280 × 720 HD", "Good enough to share in a meeting.", 30, 4.0),
    ("final", "Final", "1920 × 1080 Full HD", "For a presentation to the client.", 30, 20.0),
    ("4k", "4K", "3840 × 2160", "For a big screen. Slow.", 30, 70.0),
]
GPU_PRICE_PER_HOUR = 0.80          # L4 on Modal, US dollars
MAX_GPUS = int(os.environ.get("SITETWIN_MAX_GPUS", "10"))
SETUP_SECONDS = 150                # building the scene, once per GPU (measured 2026-11-14)


def estimate(quality: str, seconds: float, engine: str = "gpu",
             pc_speed: dict[str, float] | None = None) -> dict[str, Any]:
    """About how long a film takes and what it costs, as the render machines will split it.
    Free films are made on the person's own PC, at the speed it last measured (``pc_speed``)."""
    q = next((c for c in QUALITY_CHOICES if c[0] == quality), QUALITY_CHOICES[1])
    if engine == "free":
        frames = int(round(seconds * q[4]))
        measured = (pc_speed or {}).get(q[0])
        per = float(measured) if measured else PC_SECONDS_PER_FRAME.get(q[0], 5.0)
        wall = PC_SETUP_SECONDS + frames * per + 60
        return {"frames": frames, "gpus": 1, "minutes": max(1, round(wall / 60)), "cost": 0.0,
                "free": True, "measured": bool(measured), "too_long": wall > 36 * 3600}
    fps, per_frame = q[4], q[5]
    frames = int(round(seconds * fps))
    gpus = max(1, min(MAX_GPUS, int(frames // (fps * 15)) or 1))
    gpu_seconds = frames * per_frame + gpus * SETUP_SECONDS
    wall = SETUP_SECONDS + frames * per_frame / gpus + 60
    return {"frames": frames, "gpus": gpus, "minutes": max(1, round(wall / 60)),
            "cost": round(gpu_seconds / 3600 * GPU_PRICE_PER_HOUR, 2)}


def options_word(raw: Any) -> str:
    """A film's chosen options in a few words, for its line in the list of films."""
    o = clean_film_options(raw)
    bits = []
    if o.get("surroundings"):
        bits.append("modelled surroundings" if o["surroundings"] == "model" else "Google 3D surroundings")
    if o.get("closeups") is False:
        bits.append("no close-ups")
    if o.get("fly_in") is False:
        bits.append("no opening from space")
    if o.get("bays") is not None:
        bits.append("all at once" if not o["bays"] else f"{o['bays']:g} m bays")
    if o.get("hour") is not None:
        bits.append(f"light at {o['hour']}:00")
    if o.get("camera"):
        bits.append(f"camera turns {o['camera']:g}°")
    if o.get("crews") is not None and o["crews"] != 1:
        bits.append("no people" if not o["crews"] else ("fewer people" if o["crews"] < 1 else "busier site"))
    if o.get("start"):
        bits.append(f"from {o['start']}")
    if o.get("captions") and o["captions"] != "full":
        bits.append("light captions" if o["captions"] == "light" else "credits only")
    if o.get("title"):
        bits.append(f"titled \"{o['title']}\"")
    return ", ".join(bits)


def stage_states(project: dict[str, Any], job: dict[str, Any] | None = None,
                 done: dict[str, Any] | None = None) -> dict[str, str]:
    """Each stage as done, active (being worked on), next (the one to do now) or later."""
    have_model = bool(project.get("model_name"))
    have_place = project.get("latitude") is not None
    have_steps = bool((project.get("model_summary") or {}).get("sequence"))
    status = (job or {}).get("status")
    if status in ("queued", "running"):
        video = "active"
    elif done:
        video = "done"
    elif status == "failed":
        video = "failed"
    else:
        video = "next" if have_model and have_place else "later"
    return {
        "model": "done" if have_model else "next",
        "location": "done" if have_place else ("next" if have_model else "later"),
        "sequence": "done" if have_steps else "later",
        "video": video,
    }


def tile_url(lat: float | None, lon: float | None, zoom: int = 17) -> str | None:
    """The satellite picture of a place, one map tile (for a project's card)."""
    if lat is None or lon is None:
        return None
    n = 2 ** zoom
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{y}/{x}"


def _steps_file(summary) -> dict[str, Any]:
    """What the 3D view needs beside the model: each step's elements, and for a staged model
    how each element comes and goes in the film."""
    return {"ids": {str(k): v for k, v in summary.step_ids.items()}, "film": summary.film}


def create_app(store: Store | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_MODEL_MB * 1024 * 1024
    app.store = store or Store()
    app.jinja_env.globals.update(tile_url=tile_url, QUALITY_CHOICES=QUALITY_CHOICES, VERSION=__version__)

    def wants_json() -> bool:
        return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json" \
            or request.headers.get("X-Requested-With") == "fetch"

    @app.errorhandler(StoreError)
    def _store_error(exc: StoreError):
        if wants_json():
            return jsonify(error=exc.message), exc.status
        return render_template("message.html", message=exc.message, who=None), exc.status

    @app.errorhandler(ifc.IfcError)
    def _ifc_error(exc: ifc.IfcError):
        return _store_error(StoreError(400, str(exc)))

    @app.errorhandler(413)
    def _too_big(exc):
        return _store_error(StoreError(413, f"That is bigger than {MAX_MODEL_MB} MB. For a drone video, send a "
                                            "shorter cut (a minute or two of slow flying is plenty)."))

    def account() -> dict[str, Any]:
        site = request.environ.get(SITE_KEY)
        if site is None and os.environ.get("SITETWIN_DEV_ACCOUNT"):
            site = {"id": os.environ["SITETWIN_DEV_ACCOUNT"], "name": "Developer"}
        if not site:
            raise StoreError(401, "Sign in to use SiteTwin.")
        return site

    def site_root() -> str:
        """The address of the site SiteTwin is mounted in: its home page and sign-out."""
        root = request.script_root or ""
        return root[: -len("/sitetwin")] if root.endswith("/sitetwin") else ""

    def done_or_back(pid: int, payload: dict[str, Any] | None = None):
        if wants_json():
            return jsonify(state(pid, payload))
        return redirect(url_for("project_page", pid=pid))

    # ---- what a page shows, also as JSON for the page to stay live ------------------

    def pc_speed() -> dict[str, float]:
        seen = app.store.last_seen("pc speed")
        try:
            return json.loads(seen["detail"]) if seen and seen.get("detail") else {}
        except ValueError:
            return {}

    def keys_ready() -> bool:
        """The site has the Sketchfab token and Google key, so a PC's free film gets the real plant, crews and city."""
        return all(app.store.setting(f"key_{k}") for k in ("sketchfab", "google"))

    def machine() -> dict[str, Any]:
        seen = app.store.last_seen("worker")
        ago = time.time() - seen["at"] if seen else None
        try:
            pcs = app.store.devices(account()["id"])
        except StoreError:
            pcs = []
        last = next((d for d in pcs if d.get("seen")), None)
        free_ago = time.time() - last["seen"] if last else None
        return {"configured": bool(worker_token()), "seen_ago": ago,
                "seen_detail": (seen or {}).get("detail"),
                "awake": ago is not None and ago < 6 * 60,
                "free_seen_ago": free_ago, "free_awake": free_ago is not None and free_ago < 3 * 60,
                "pc_name": (last or {}).get("name"), "pcs": pcs, "pc_connected": bool(pcs),
                "keys_ready": keys_ready()}

    def job_view(pid: int, job: dict[str, Any] | None) -> dict[str, Any] | None:
        if not job:
            return None
        out = dict(job)
        now = time.time()
        out["elapsed"] = (job.get("finished") or now) - job["started"] if job.get("started") else None
        out["waiting"] = now - job["created"] if job["status"] == "queued" else None
        out["quiet"] = now - (job.get("updated") or job.get("started") or now) if job["status"] == "running" else None
        left = None
        if job["status"] == "running" and job.get("frames_total") and job.get("frames_done") and out["elapsed"]:
            rate = job["frames_done"] / max(1.0, out["elapsed"])
            left = (job["frames_total"] - job["frames_done"]) / rate if rate > 0 else None
        out["left"] = left
        if job["status"] == "done" and job.get("video"):
            out["video_url"] = url_for("video", pid=pid, jid=job["id"])
        if job.get("preview"):
            out["preview_url"] = url_for("preview", pid=pid, jid=job["id"], v=int(job.get("updated") or 0))
        out["estimate"] = estimate(job["quality"], job["seconds"], job.get("engine") or "gpu", pc_speed())
        out["options_word"] = options_word(job.get("options"))
        return out

    def survey_view(project: dict[str, Any]) -> dict[str, Any] | None:
        """The drone survey as the page shows it: how far it is, its plan and where it goes."""
        if not project.get("survey_name"):
            return None
        info = project.get("survey_info") or {}
        out = {"name": project["survey_name"], "state": project.get("survey_state"),
               "message": project.get("survey_message"), "place": project.get("survey_place") or {},
               "metric": bool(info.get("metric")), "extent": info.get("extent"),
               "centre": info.get("centre"), "faces": info.get("faces"), "notes": info.get("notes") or []}
        if project.get("survey_state") == "ready" and info.get("plan"):
            out["plan_url"] = url_for("survey_plan", pid=project["id"], v=int(info.get("made") or 0))
        return out

    def state(pid: int, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        who = account()
        project = app.store.project(who["id"], pid)
        jobs = app.store.jobs(who["id"], pid)
        job = jobs[0] if jobs else None
        done = next((j for j in jobs if j["status"] == "done"), None)
        out = {"project": project, "stages": stage_states(project, job, done),
               "job": job_view(pid, job), "done": job_view(pid, done),
               "history": [job_view(pid, j) for j in jobs[:10]], "machine": machine(),
               "survey": survey_view(project)}
        if extra:
            out.update(extra)
        return out

    # ---- pages -------------------------------------------------------------

    @app.get("/")
    def home():
        who = account()
        projects = app.store.projects(who["id"])
        films = 0
        for p in projects:
            jobs = app.store.jobs(who["id"], p["id"])
            done = next((j for j in jobs if j["status"] == "done"), None)
            p["job"] = jobs[0] if jobs else None
            p["done"] = done
            p["states"] = stage_states(p, p["job"], done)
            films += sum(1 for j in jobs if j["status"] == "done")
        return render_template("index.html", who=who, projects=projects, films=films, machine=machine(),
                               site_root=site_root())

    @app.post("/projects")
    def new_project():
        who = account()
        project = app.store.create(who["id"], request.form.get("name", ""))
        return redirect(url_for("project_page", pid=project["id"]))

    @app.get("/projects/<int:pid>")
    def project_page(pid: int):
        who = account()
        data = state(pid)
        return render_template("project.html", who=who, s=data, p=data["project"], stages=STAGES,
                               states=data["stages"], site_root=site_root(),
                               estimates={c[0]: estimate(c[0], 150, "free", pc_speed()) for c in QUALITY_CHOICES},
                               view_state={"pid": pid, "max_gpus": MAX_GPUS})

    @app.get("/projects/<int:pid>/state.json")
    def project_state(pid: int):
        return jsonify(state(pid))

    @app.get("/projects/<int:pid>/estimate.json")
    def project_estimate(pid: int):
        account()
        try:
            seconds = float(request.args.get("seconds", 150))
        except ValueError:
            seconds = 150.0
        return jsonify(estimate(request.args.get("quality", "draft"), max(10.0, min(600.0, seconds)),
                                request.args.get("engine", "free"), pc_speed()))

    def site_address() -> str:
        """This site's own address, as a PC outside reaches it."""
        site = url_for("home", _external=True).rstrip("/")
        if site.startswith("http://") and not any(h in site for h in ("//localhost", "//127.0.0.1")):
            site = "https://" + site[len("http://"):]
        return site

    @app.post("/pc/connect")
    def pc_connect():
        """A one-time connect code for a PC of this person's: copied here, picked up by Sketch ProMax in Revit
        (SiteTwin films), which then makes this person's free films on that PC."""
        who = account()
        code = app.store.pair_code(who["id"])
        return jsonify(code=code, connect=f"SITETWIN-CONNECT {site_address()} {code}")

    @app.post("/api/pair")
    def api_pair():
        """A PC turns a connect code into its own token (once)."""
        data = request.get_json(silent=True) or request.form
        token = app.store.pair(str(data.get("code", "")), str(data.get("name", "PC")))
        return jsonify(token=token, site=site_address())

    @app.post("/pc/<int:did>/forget")
    def pc_forget(did: int):
        who = account()
        app.store.forget_device(who["id"], did)
        return jsonify(devices=app.store.devices(who["id"]))

    @app.post("/projects/<int:pid>/rename")
    def rename_project(pid: int):
        who = account()
        app.store.rename(who["id"], pid, request.form.get("name", ""))
        return done_or_back(pid)

    @app.post("/projects/<int:pid>/render")
    def render_video(pid: int):
        who = account()
        form = request.form
        app.store.queue_render(who["id"], pid, form.get("quality", "draft"), form.get("seconds", 150),
                               {k: form.get(k) for k in FILM_OPTION_KEYS}, form.get("engine", "free"))
        wake_renderer()
        return done_or_back(pid)

    @app.post("/projects/<int:pid>/jobs/<int:jid>/cancel")
    def cancel_job(pid: int, jid: int):
        who = account()
        app.store.project(who["id"], pid)
        app.store.cancel(who["id"], pid, jid)
        return done_or_back(pid)

    def wake_renderer() -> None:
        """Tell a cloud renderer there is work now (SITETWIN_WAKE_URL), rather than at its next look."""
        url = os.environ.get("SITETWIN_WAKE_URL")
        if not url:
            return
        import json as _json
        import urllib.request
        try:
            req = urllib.request.Request(url, data=_json.dumps({"token": worker_token()}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=4).close()
        except Exception:                                  # noqa: BLE001 - it will look by itself soon
            pass

    @app.get("/projects/<int:pid>/video/<int:jid>.mp4")
    def video(pid: int, jid: int):
        who = account()
        app.store.project(who["id"], pid)
        job = app.store.job(jid)
        if job["project_id"] != pid or job["status"] != "done" or not job["video"]:
            abort(404)
        return send_file(app.store.project_folder(pid) / job["video"], mimetype="video/mp4", conditional=True)

    @app.get("/projects/<int:pid>/preview/<int:jid>.jpg")
    def preview(pid: int, jid: int):
        who = account()
        app.store.project(who["id"], pid)
        job = app.store.job(jid)
        if job["project_id"] != pid or not job.get("preview"):
            abort(404)
        answer = send_file(app.store.project_folder(pid) / job["preview"], mimetype="image/jpeg")
        answer.headers["Cache-Control"] = "no-cache"
        return answer

    @app.get("/projects/<int:pid>/model.ifc")
    def model_file(pid: int):
        who = account()
        project = app.store.project(who["id"], pid)
        path = app.store.project_folder(pid) / "model.ifc"
        if not project["model_name"] or not path.exists():
            abort(404)
        return send_file(path, mimetype="application/x-step", download_name=project["model_name"],
                         conditional=True)

    @app.get("/projects/<int:pid>/steps.json")
    def steps(pid: int):
        """The draft sequence with each step's elements by STEP id, for the 3D preview."""
        who = account()
        project = app.store.project(who["id"], pid)
        path = app.store.project_folder(pid) / "steps.json"
        if not project["model_name"]:
            abort(404)
        if not path.exists():                            # a model uploaded before steps were kept
            summary = ifc.summarise_file(app.store.project_folder(pid) / "model.ifc")
            path.write_text(json.dumps(_steps_file(summary)))
        kept = json.loads(path.read_text())
        ids, film = (kept["ids"], kept.get("film") or {}) if "ids" in kept else (kept, {})
        return jsonify(steps=(project["model_summary"] or {}).get("sequence", []), ids=ids, film=film)

    @app.post("/projects/<int:pid>/model")
    def upload_model(pid: int):
        who = account()
        app.store.project(who["id"], pid)
        upload = request.files.get("model")
        if upload is None or not upload.filename:
            raise StoreError(400, "Choose an .ifc file exported from Revit.")
        name = upload.filename.lower()
        if not name.endswith((".ifc", ".ifc.gz")):
            raise StoreError(400, "SiteTwin reads .ifc files. In Revit: File > Export > IFC.")
        folder = app.store.project_folder(pid)
        path = folder / "model.ifc"
        if name.endswith(".gz"):                    # a big model sent zipped (a fifth of the size)
            import gzip
            import shutil
            with gzip.open(upload.stream, "rb") as src, open(path, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        else:
            upload.save(path)
        summary = ifc.summarise_file(path)
        (folder / "steps.json").write_text(json.dumps(_steps_file(summary)))
        app.store.set_model(who["id"], pid, upload.filename, summary.as_dict())
        return done_or_back(pid)

    # ---- the drone survey ------------------------------------------------------------

    @app.post("/projects/<int:pid>/survey")
    def upload_survey(pid: int):
        """A drone video (with its .SRT track if there is one), drone photos, or a finished
        photogrammetry model (.zip of an OBJ, or .glb): kept, then made ready by the worker."""
        who = account()
        app.store.project(who["id"], pid)
        files = [f for f in request.files.getlist("survey") if f and f.filename]
        if not files:
            raise StoreError(400, "Choose the drone video, the photos, or the model (.zip or .glb).")
        names = [f.filename for f in files]
        bad = [n for n in names if not n.lower().endswith(SURVEY_TYPES)]
        if bad:
            raise StoreError(400, f"SiteTwin cannot use {bad[0]}: send a video (.mp4, .mov), its .srt, "
                                  "photos (.jpg), or a model (.zip of an OBJ, or .glb).")
        if all(n.lower().endswith(".srt") for n in names):
            raise StoreError(400, "Send the video with its .srt file.")
        import shutil
        from werkzeug.utils import secure_filename
        folder = app.store.project_folder(pid) / "survey"
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "source").mkdir(parents=True)
        for i, f in enumerate(files):
            f.save(folder / "source" / (secure_filename(f.filename) or f"file{i}"))
        label = names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"
        app.store.queue_survey(who["id"], pid, label)
        wake_renderer()
        return done_or_back(pid)

    @app.post("/projects/<int:pid>/survey/place")
    def place_survey(pid: int):
        who = account()
        form = request.get_json(silent=True) or request.form
        app.store.set_survey_place(who["id"], pid, {k: form.get(k) for k in ("east", "north", "up", "turn",
                                                                             "width", "scale")})
        return done_or_back(pid)

    @app.post("/projects/<int:pid>/survey/delete")
    def delete_survey(pid: int):
        who = account()
        app.store.drop_survey(who["id"], pid)
        import shutil
        shutil.rmtree(app.store.project_folder(pid) / "survey", ignore_errors=True)
        return done_or_back(pid)

    @app.get("/projects/<int:pid>/survey/plan.png")
    def survey_plan(pid: int):
        who = account()
        app.store.project(who["id"], pid)
        path = app.store.project_folder(pid) / "survey" / "plan.png"
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="image/png", max_age=86400)

    @app.post("/projects/<int:pid>/location")
    def set_location(pid: int):
        who = account()
        form = request.get_json(silent=True) or request.form
        try:
            lat, lon = float(form["latitude"]), float(form["longitude"])
            elev = form.get("elevation")
            elev = float(elev) if elev not in (None, "") else None
        except (KeyError, TypeError, ValueError):
            raise StoreError(400, "Latitude and longitude must be numbers.")
        app.store.set_location(who["id"], pid, lat, lon, elev)
        return done_or_back(pid)

    @app.post("/projects/<int:pid>/delete")
    def delete_project(pid: int):
        who = account()
        app.store.delete(who["id"], pid)
        return redirect(url_for("home"))

    # ---- the render worker ---------------------------------------------------
    # A machine with Blender polls for work, renders, and posts the film back.
    # Each call carries the worker token; nothing here uses the site's sign-in.

    def worker_token() -> str:
        return os.environ.get("SITETWIN_WORKER_TOKEN", "")

    def worker() -> str:
        """The worker asking: the cloud machine (the site's worker token) or a person's own PC (its own token,
        from a connect code), which may only make that person's free films (g.device)."""
        expected = worker_token()
        auth = request.headers.get("Authorization", "")
        given = auth[7:] if auth.lower().startswith("bearer ") else ""
        g.device = None
        if expected and given and hmac.compare_digest(given, expected):
            return request.headers.get("X-Worker-Name", "worker")
        device = app.store.device(given) if given else None
        if device is None:
            raise StoreError(401, "Not a SiteTwin worker.")
        g.device = device
        return "pc-" + device["name"]

    def running(jid: int) -> dict[str, Any]:
        job = app.store.job(jid)
        if g.get("device") and (job["owner"] != g.device["owner"] or job.get("engine") != "free"):
            raise StoreError(403, "That film is not for this PC.")
        if job["status"] != "running":
            raise StoreError(409, "That job is not running.")
        return job

    @app.post("/api/worker/next")
    def worker_next():
        name = worker()
        engine = request.args.get("engine", "gpu")
        owner = None
        if g.device:
            engine, owner = "free", g.device["owner"]
            if not keys_ready():
                # A film made without the real plant models and Google's city would look plain: it waits instead.
                return jsonify(job=None, held="keys")
        else:
            app.store.saw("free worker" if engine == "free" else "worker", name)
        job = app.store.claim(name, engine, owner)
        if job is None:
            return jsonify(job=None)
        return job_payload(job)

    @app.get("/api/worker/waiting")
    def worker_waiting():
        """Is anything waiting for this kind of machine? (a cheap look, without taking it)"""
        name = worker()
        engine = request.args.get("engine", "gpu")
        if g.device:
            return jsonify(waiting=app.store.waiting("free", g.device["owner"]))
        app.store.saw("free worker" if engine == "free" else "worker", name)
        return jsonify(waiting=app.store.waiting(engine))

    @app.route("/api/worker/keys", methods=["GET", "POST"])
    def worker_keys():
        """The Sketchfab token and Google key the films need (real plant models, Google's 3D city), kept on the
        site so a PC needs no setting up. Set (POST) only with the site's own worker token, as the repository's
        "Give the website the keys" workflow does; read (GET) by any worker."""
        worker()
        if request.method == "POST":
            if g.device:
                raise StoreError(403, "Only the site's worker token sets the keys.")
            data = request.get_json(silent=True) or {}
            for key in ("sketchfab", "google"):
                if str(data.get(key) or "").strip():
                    app.store.set_setting(f"key_{key}", str(data[key]).strip())
        return jsonify({k: app.store.setting(f"key_{k}") for k in ("sketchfab", "google")})

    @app.get("/api/worker/jobs/<int:jid>")
    def worker_job(jid: int):
        """A running job again, for a machine that renders only a part of it."""
        worker()
        return job_payload(running(jid))

    def job_payload(job: dict[str, Any]):
        p = app.store.project(job["owner"], job["project_id"])
        project = {"id": p["id"], "name": p["name"], "latitude": p["latitude"],
                   "longitude": p["longitude"], "model_name": p["model_name"]}
        folder = app.store.project_folder(p["id"]) / "survey"
        if job.get("kind") == "survey":
            app.store.survey_progress(p["id"], "Picked up by the cloud machine")
            sources = sorted(x.name for x in (folder / "source").iterdir()) if (folder / "source").exists() else []
            return jsonify(job=job, project=project,
                           sources=[url_for("worker_survey_source", jid=job["id"], name=n) for n in sources])
        extra: dict[str, Any] = {}
        if p.get("survey_state") == "ready" and (folder / "survey.zip").exists():
            extra = {"survey_url": url_for("worker_survey", jid=job["id"]), "survey_place": p.get("survey_place") or {}}
        return jsonify(job=job, project=project, model_url=url_for("worker_model", jid=job["id"]), **extra)

    @app.get("/api/worker/jobs/<int:jid>/survey/<path:name>")
    def worker_survey_source(jid: int, name: str):
        worker()
        job = running(jid)
        folder = app.store.project_folder(job["project_id"]) / "survey" / "source"
        path = (folder / name).resolve()
        if path.parent != folder.resolve() or not path.exists():
            abort(404)
        return send_file(path, download_name=name)

    @app.get("/api/worker/jobs/<int:jid>/survey.zip")
    def worker_survey(jid: int):
        worker()
        job = running(jid)
        path = app.store.project_folder(job["project_id"]) / "survey" / "survey.zip"
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="application/zip", download_name="survey.zip")

    @app.post("/api/worker/jobs/<int:jid>/survey")
    def worker_survey_done(jid: int):
        """The survey made ready: a zip of survey.glb, survey.json and plan.png."""
        worker()
        job = running(jid)
        if job.get("kind") != "survey":
            raise StoreError(409, "That job is not a survey.")
        upload = request.files.get("survey")
        if upload is None:
            raise StoreError(400, "Send the survey.")
        import shutil
        import zipfile
        folder = app.store.project_folder(job["project_id"]) / "survey"
        folder.mkdir(exist_ok=True)
        upload.save(folder / "survey.zip")
        with zipfile.ZipFile(folder / "survey.zip") as z:
            info = json.loads(z.read("survey.json"))
            if "plan.png" in z.namelist():
                (folder / "plan.png").write_bytes(z.read("plan.png"))
        info["made"] = time.time()
        shutil.rmtree(folder / "source", ignore_errors=True)      # the video is big and done with
        return jsonify(job=app.store.survey_done(jid, info, request.form.get("message", "")))

    @app.get("/api/worker/jobs/<int:jid>/model.ifc")
    def worker_model(jid: int):
        worker()
        job = running(jid)
        return send_file(app.store.project_folder(job["project_id"]) / "model.ifc",
                         mimetype="application/x-step", download_name="model.ifc")

    @app.post("/api/worker/jobs/<int:jid>/progress")
    def worker_progress(jid: int):
        worker()
        running(jid)
        data = request.get_json(silent=True) or {}
        job = app.store.job(jid)
        if job.get("kind") == "survey":
            app.store.survey_progress(job["project_id"], data.get("message", ""))
        app.store.progress(jid, data.get("percent", 0), data.get("message", ""),
                           **{k: data.get(k) for k in ("stage", "frames_done", "frames_total", "gpus", "cost",
                                                       "chunk", "chunk_done")})
        return jsonify(ok=True)

    @app.post("/api/worker/jobs/<int:jid>/preview")
    def worker_preview(jid: int):
        """The latest frame rendered, as a small JPEG, so the page shows the film as it is made."""
        worker()
        job = running(jid)
        upload = request.files.get("frame")
        if upload is None:
            raise StoreError(400, "Send the frame.")
        name = f"preview_{jid}.jpg"
        upload.save(app.store.project_folder(job["project_id"]) / name)
        app.store.set_preview(jid, name)
        return jsonify(ok=True)

    @app.post("/api/worker/jobs/<int:jid>/video")
    def worker_video(jid: int):
        worker()
        job = running(jid)
        upload = request.files.get("video")
        if upload is None:
            raise StoreError(400, "Send the video.")
        name = f"video_{jid}.mp4"
        upload.save(app.store.project_folder(job["project_id"]) / name)
        if job.get("engine") == "free" and request.form.get("per_frame"):
            # the PC's own speed, so the next estimate is its own
            try:
                speed = pc_speed()
                speed[job["quality"]] = round(float(request.form["per_frame"]), 2)
                app.store.saw("pc speed", json.dumps(speed))
            except ValueError:
                pass
        return jsonify(job=app.store.finish(jid, name, request.form.get("message", "")))

    @app.post("/api/worker/jobs/<int:jid>/failed")
    def worker_failed(jid: int):
        worker()
        running(jid)
        data = request.get_json(silent=True) or {}
        if app.store.job(jid).get("kind") == "survey":
            return jsonify(job=app.store.survey_done(jid, None, data.get("message", "The survey could not be made.")))
        return jsonify(job=app.store.finish(jid, None, data.get("message", "The render failed.")))

    # ---- API ---------------------------------------------------------------

    @app.get("/api/projects")
    def api_projects():
        return jsonify(projects=app.store.projects(account()["id"]))

    @app.get("/api/projects/<int:pid>")
    def api_project(pid: int):
        who = account()
        project = app.store.project(who["id"], pid)
        return jsonify(state(project["id"]))

    return app
