"""A website film made for free on GitHub's runners (see .github/workflows/free-film.yml).

The repository is public, so GitHub's standard runners cost nothing. A film is cut into parts of at most
a few hours of rendering each, 20 at a time, the way modal_app.py splits it across GPUs:

    peek    is a free film waiting? (before Blender is installed)
    claim   take the next free film from the site, fetch its surroundings and plan it once
            (the folder is handed to the other runners through the Actions cache), and say
            how it is split
    render  render one part of the frames and send that segment to the site
    join    fetch the segments from the site, join them, and send the film

Nothing about the project is printed: the logs of a public repository can be read by anyone.
The model and the drone survey are fetched by each runner from the site and never cached.

Environment: SITETWIN_SITE_URL, SITETWIN_WORKER_TOKEN (as for the Modal worker), and the
Google key and Sketchfab token for the surroundings and the plant.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sitetwin_worker.serve import Reporter, Site, Stopped, fetch_survey, mount_prefix  # noqa: E402

WORK = Path(os.environ.get("SITETWIN_FREE_WORK", "work"))      # cached between the runners
PRIVATE = Path(os.environ.get("SITETWIN_FREE_PRIVATE", "/tmp/sitetwin-private"))  # never cached
MAX_PARTS = 250                 # a matrix holds at most 256 jobs; GitHub runs 20 at a time


def say(msg: str) -> None:
    print(msg, flush=True)


def output(**values) -> None:
    """Step outputs for the workflow (plain numbers only: they show in the run's page)."""
    path = os.environ.get("GITHUB_OUTPUT")
    lines = "".join(f"{k}={v}\n" for k, v in values.items())
    if path:
        with open(path, "a") as f:
            f.write(lines)
    else:
        print(lines, end="")


def site() -> Site:
    return Site(os.environ["SITETWIN_SITE_URL"].strip(), os.environ["SITETWIN_WORKER_TOKEN"].strip(),
                "github-free")


def fetch(s: Site, got: dict) -> tuple[Path, Path | None]:
    """The model and the survey, outside the cached folder."""
    PRIVATE.mkdir(parents=True, exist_ok=True)
    ifc = PRIVATE / "model.ifc"
    s.download(mount_prefix(s.base) + got["model_url"], ifc)
    return ifc, fetch_survey(s, got, PRIVATE)


def args_of(got: dict, ifc: Path, survey: Path | None) -> dict:
    job, project = got["job"], got["project"]
    return dict(seconds=job["seconds"], quality=job["quality"], title=project["name"],
                survey=survey, survey_place=got.get("survey_place") or {}, options=job.get("options"))


def fail(s: Site, jid: int, exc: BaseException) -> None:
    traceback.print_exc()
    try:
        s.json("POST", f"/api/worker/jobs/{jid}/failed",
               {"message": f"Free render: {type(exc).__name__}: {exc}"[:900]})
    except urllib.error.URLError:
        pass


def cmd_peek() -> int:
    try:
        n = site().json("GET", "/api/worker/waiting?engine=free").get("waiting", 0)
    except urllib.error.HTTPError as exc:
        # 404: the website still runs a SiteTwin without free films (git pull and reload it)
        say(f"The site answered {exc.code}: it may not have the free films yet.")
        n = 0
    except urllib.error.URLError as exc:
        say(f"The site could not be reached ({exc.reason}).")
        n = 0
    say(f"{n} free film{'s' if n != 1 else ''} waiting.")
    output(waiting=n)
    return 0


def cmd_claim() -> int:
    from sitetwin_worker.render import chunks, run
    s = site()
    got = s.json("POST", "/api/worker/next?engine=free")
    if not got.get("job"):
        say("No free film is waiting.")
        output(jid=0, parts="[]")
        return 0
    jid = got["job"]["id"]
    say(f"Job {jid}: planning the film")
    rep = Reporter(s, jid)
    try:
        ifc, survey = fetch(s, got)
        lat, lon = got["project"]["latitude"], got["project"]["longitude"]
        prep = run(ifc, WORK, lat, lon, prepare_only=True, on_stage=rep.stage, log=lambda *_: None,
                   **args_of(got, ifc, survey))
        from sitetwin_app.store import free_parts
        n = min(free_parts(prep["frames"], got["job"]["quality"]), MAX_PARTS)
        parts = chunks(prep["frames"], prep["fps"], n, min_seconds=1.0)
        (WORK / "parts.json").write_text(json.dumps({"jid": jid, "parts": parts, "frames": prep["frames"]}))
        rep.send(8, f"Rendering in {len(parts)} parts on free machines, 20 at a time", stage="frames",
                 frames_done=0, frames_total=prep["frames"], gpus=min(20, len(parts)))
        say(f"Job {jid}: {prep['frames']} frames in {len(parts)} parts")
        output(jid=jid, parts=json.dumps(list(range(len(parts)))))
    except Exception as exc:                                  # noqa: BLE001 - reported to the site
        fail(s, jid, exc)
        output(jid=0, parts="[]")
    return 0


def cmd_render(part: int) -> int:
    from sitetwin_worker.render import run
    plan = json.loads((WORK / "parts.json").read_text())
    jid = plan["jid"]
    first, last = plan["parts"][part]
    s = site()
    rep = Reporter(s, jid)
    t0 = time.time()

    def frame(done: int, total: int, path: Path) -> None:
        if time.time() - rep.last_post >= 20 or done == total:
            rep.send(0, f"Rendering in {len(plan['parts'])} parts on free machines", stage="frames",
                     frames_total=plan["frames"], gpus=min(20, len(plan["parts"])), chunk=first, chunk_done=done)
        if part == 0:
            rep.preview(path)

    try:
        rep.send(0, f"Rendering in {len(plan['parts'])} parts on free machines", stage="frames",
                 frames_total=plan["frames"], gpus=min(20, len(plan["parts"])), chunk=first, chunk_done=0)
        got = s.json("GET", f"/api/worker/jobs/{jid}")
        ifc, survey = fetch(s, got)
        lat, lon = got["project"]["latitude"], got["project"]["longitude"]
        res = run(ifc, WORK, lat, lon, chunk=(first, last), on_frame=frame, log=lambda *_: None,
                  **args_of(got, ifc, survey))
        s.upload(f"/api/worker/jobs/{jid}/segment/{first}", "segment", Path(res["segment"]))
        per = (time.time() - t0) / max(1, last - first + 1)
        say(f"Part {part}: frames {first}-{last} done, {per:.1f} s a frame in all")
    except Stopped:
        say("The film was stopped on the site.")
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            say("The film is no longer running on the site.")
        else:
            fail(s, jid, exc)
            return 1
    except Exception as exc:                                  # noqa: BLE001 - reported to the site
        fail(s, jid, exc)
        return 1
    return 0


def cmd_join() -> int:
    from sitetwin_worker.render import join
    plan = json.loads((WORK / "parts.json").read_text())
    jid = plan["jid"]
    s = site()
    rep = Reporter(s, jid)
    try:
        have = s.json("GET", f"/api/worker/jobs/{jid}/segments")["segments"]
        want = [a for a, _ in plan["parts"]]
        missing = [a for a in want if a not in have]
        if missing:
            raise RuntimeError(f"{len(missing)} of {len(want)} parts did not come back; ask for the film again")
        rep.stage("joining")
        folder = PRIVATE / "segments"
        folder.mkdir(parents=True, exist_ok=True)
        segs = []
        for a in want:
            p = folder / f"{a:06d}.mp4"
            s.download(f"/api/worker/jobs/{jid}/segment/{a}.mp4", p)
            segs.append(p)
        video = PRIVATE / "film.mp4"
        join(segs, video)
        rep.stage("uploading")
        s.upload(f"/api/worker/jobs/{jid}/video", "video", video,
                 {"message": f"Made free on GitHub's machines, in {len(want)} parts."})
        say("The film is on the site.")
    except Stopped:
        say("The film was stopped on the site.")
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            fail(s, jid, exc)
            return 1
    except Exception as exc:                                  # noqa: BLE001 - reported to the site
        fail(s, jid, exc)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("peek")
    sub.add_parser("claim")
    r = sub.add_parser("render")
    r.add_argument("part", type=int)
    sub.add_parser("join")
    a = ap.parse_args(argv)
    if a.cmd == "peek":
        return cmd_peek()
    if a.cmd == "claim":
        return cmd_claim()
    if a.cmd == "render":
        return cmd_render(a.part)
    return cmd_join()


if __name__ == "__main__":
    raise SystemExit(main())
