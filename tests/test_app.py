import io
from pathlib import Path

import pytest

from sitetwin_app.app import SITE_KEY, create_app, is_public
from sitetwin_app.store import Store

SMALL = (Path(__file__).parent / "fixtures" / "small.ifc").read_bytes()


@pytest.fixture()
def app(tmp_path):
    return create_app(Store(tmp_path))


def client(app, who="7"):
    c = app.test_client()
    c.environ_base[SITE_KEY] = {"id": who, "name": "Ahmed", "login": "ahmed"}
    return c


def test_nobody_signed_in_is_refused(app):
    assert app.test_client().get("/").status_code == 401
    assert app.test_client().get("/api/projects").status_code == 401
    assert is_public("/static/sitetwin.css") and not is_public("/")


def test_a_project_takes_a_model_and_its_location(app):
    c = client(app)
    made = c.post("/projects", data={"name": "Berth 3"})
    assert made.status_code == 302
    pid = int(made.headers["Location"].rstrip("/").split("/")[-1])

    up = c.post(f"/projects/{pid}/model", data={"model": (io.BytesIO(SMALL), "berth3.ifc")},
                content_type="multipart/form-data")
    assert up.status_code == 302
    p = c.get(f"/api/projects/{pid}").json
    assert p["project"]["location_from"] == "ifc"
    assert p["project"]["latitude"] == pytest.approx(33.6979167, abs=1e-6)
    assert p["stages"]["model"] == "done" and p["stages"]["sequence"] == "done"
    page = c.get(f"/projects/{pid}").get_data(as_text=True)
    assert "The build sequence" in page and "Foundations" in page
    steps = c.get(f"/projects/{pid}/steps.json").json
    assert steps["steps"] and all(steps["ids"][str(s["step"])] for s in steps["steps"])


def test_a_typed_location_is_not_overwritten_by_the_next_model(app):
    c = client(app)
    pid = int(c.post("/projects", data={"name": "X"}).headers["Location"].split("/")[-1])
    c.post(f"/projects/{pid}/location", data={"latitude": "25.2", "longitude": "55.27"})
    c.post(f"/projects/{pid}/model", data={"model": (io.BytesIO(SMALL), "x.ifc")},
           content_type="multipart/form-data")
    assert c.get(f"/api/projects/{pid}").json["project"]["latitude"] == 25.2


def test_only_ifc_files_are_taken(app):
    c = client(app)
    pid = int(c.post("/projects", data={"name": "X"}).headers["Location"].split("/")[-1])
    bad = c.post(f"/projects/{pid}/model", data={"model": (io.BytesIO(b"x"), "x.rvt")},
                 content_type="multipart/form-data")
    assert bad.status_code == 400


def test_one_account_never_sees_anothers_projects(app):
    mine = client(app, "7")
    pid = int(mine.post("/projects", data={"name": "Mine"}).headers["Location"].split("/")[-1])
    theirs = client(app, "8")
    assert theirs.get(f"/projects/{pid}").status_code == 404
    assert theirs.get("/api/projects").json["projects"] == []


# --- the render worker ------------------------------------------------------------------

def project_with_model(c):
    pid = int(c.post("/projects", data={"name": "Berth 3"}).headers["Location"].split("/")[-1])
    c.post(f"/projects/{pid}/model", data={"model": (io.BytesIO(SMALL), "berth3.ifc")},
           content_type="multipart/form-data")
    return pid


def test_a_video_is_queued_picked_up_and_delivered(app, monkeypatch):
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "s3cret")
    c = client(app)
    pid = project_with_model(c)
    assert c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "preview", "seconds": "30"}).status_code == 302
    assert c.get(f"/api/projects/{pid}").json["stages"]["video"] == "active"
    # a second request while one is waiting is refused
    assert c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "preview"}).status_code == 409

    w = app.test_client()
    auth = {"Authorization": "Bearer s3cret", "X-Worker-Name": "PC-01"}
    got = w.post("/api/worker/next", headers=auth).json
    jid = got["job"]["id"]
    assert got["project"]["latitude"] and got["job"]["quality"] == "preview"
    assert w.post("/api/worker/next", headers=auth).json["job"] is None      # nothing else waiting
    ifc = w.get(got["model_url"], headers=auth)
    assert ifc.status_code == 200 and ifc.data.startswith(b"ISO-10303-21")
    w.post(f"/api/worker/jobs/{jid}/progress", headers=auth, json={"percent": 40, "message": "frame 300",
                                                                       "stage": "frames", "frames_done": 300,
                                                                       "frames_total": 720, "gpus": 2})
    live = c.get(f"/projects/{pid}/state.json").json["job"]
    assert live["percent"] == 40 and live["stage"] == "frames" and live["frames_done"] == 300
    assert live["left"] is not None and live["estimate"]["frames"] == 720
    w.post(f"/api/worker/jobs/{jid}/preview", headers=auth,
           data={"frame": (io.BytesIO(b"\xff\xd8\xff"), "f.jpg")}, content_type="multipart/form-data")
    assert c.get(c.get(f"/projects/{pid}/state.json").json["job"]["preview_url"]).status_code == 200
    done = w.post(f"/api/worker/jobs/{jid}/video", headers=auth,
                  data={"video": (io.BytesIO(b"\x00\x00\x00\x18ftypmp42"), "film.mp4")},
                  content_type="multipart/form-data")
    assert done.status_code == 200 and done.json["job"]["status"] == "done"
    assert c.get(f"/api/projects/{pid}").json["stages"]["video"] == "done"
    page = c.get(f"/projects/{pid}").get_data(as_text=True)
    assert "<video" in page and f"/projects/{pid}/video/{jid}.mp4" in page
    assert c.get(f"/projects/{pid}/video/{jid}.mp4").status_code == 200
    # another account cannot fetch it
    assert client(app, "8").get(f"/projects/{pid}/video/{jid}.mp4").status_code == 404


def test_the_worker_api_wants_the_token(app, monkeypatch):
    w = app.test_client()
    assert w.post("/api/worker/next").status_code == 401                    # no token set on the site
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "s3cret")
    assert w.post("/api/worker/next", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert is_public("/api/worker/next")


def test_a_failed_render_says_why_and_can_be_tried_again(app, monkeypatch):
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "t")
    c = client(app)
    pid = project_with_model(c)
    c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "draft"})
    w = app.test_client()
    auth = {"Authorization": "Bearer t"}
    jid = w.post("/api/worker/next", headers=auth).json["job"]["id"]
    w.post(f"/api/worker/jobs/{jid}/failed", headers=auth, json={"message": "out of GPU memory"})
    assert "out of GPU memory" in c.get(f"/projects/{pid}").get_data(as_text=True)
    assert c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "draft"}).status_code == 302


def test_no_video_without_a_model(app):
    c = client(app)
    pid = int(c.post("/projects", data={"name": "X"}).headers["Location"].split("/")[-1])
    assert c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "draft"}).status_code == 400


def test_pages_answer_as_json_for_the_live_page(app):
    c = client(app)
    pid = project_with_model(c)
    h = {"Accept": "application/json"}
    moved = c.post(f"/projects/{pid}/location", json={"latitude": 33.9, "longitude": 35.5}, headers=h)
    assert moved.status_code == 200 and moved.json["project"]["location_from"] == "typed"
    bad = c.post(f"/projects/{pid}/location", json={"latitude": "x"}, headers=h)
    assert bad.status_code == 400 and "numbers" in bad.json["error"]
    asked = c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "draft", "seconds": "60"}, headers=h)
    assert asked.status_code == 200 and asked.json["job"]["status"] == "queued"
    jid = asked.json["job"]["id"]
    stopped = c.post(f"/projects/{pid}/jobs/{jid}/cancel", headers=h)
    assert stopped.json["job"]["status"] == "failed" and stopped.json["stages"]["video"] == "failed"


def test_the_estimate_grows_with_length_and_quality(app):
    from sitetwin_app.app import estimate
    short, long_ = estimate("draft", 30), estimate("draft", 300)
    assert long_["frames"] == 9000 and long_["cost"] > short["cost"] and long_["gpus"] >= short["gpus"]
    assert estimate("4k", 90)["cost"] > estimate("preview", 90)["cost"]


def test_the_render_machine_checking_in_is_shown(app, monkeypatch):
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "s3cret")
    c = client(app)
    assert "Waiting" in c.get("/").get_data(as_text=True)
    app.test_client().post("/api/worker/next", headers={"Authorization": "Bearer s3cret"})
    assert "Checked in" in c.get("/").get_data(as_text=True)


def test_a_zipped_model_is_taken_and_unzipped(app):
    import gzip
    c = client(app)
    pid = int(c.post("/projects", data={"name": "X"}).headers["Location"].split("/")[-1])
    up = c.post(f"/projects/{pid}/model", data={"model": (io.BytesIO(gzip.compress(SMALL)), "berth3.ifc.gz")},
                content_type="multipart/form-data")
    assert up.status_code == 302
    p = c.get(f"/api/projects/{pid}").json
    assert p["stages"]["model"] == "done"
    assert c.get(f"/projects/{pid}/model.ifc").data == SMALL


def test_film_options_are_kept_with_the_job_and_checked(app, monkeypatch):
    from sitetwin_app.store import clean_film_options
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "t")
    c = client(app)
    pid = project_with_model(c)
    page = c.get(f"/projects/{pid}").get_data(as_text=True)
    assert 'name="surroundings"' in page and "Quick look in the browser" in page
    c.post(f"/projects/{pid}/render", data={"engine": "gpu", "quality": "draft", "seconds": "150", "surroundings": "model",
                                             "fly_in": "no", "bays": "40", "hour": "99", "closeups": "no"})
    job = app.test_client().post("/api/worker/next", headers={"Authorization": "Bearer t"}).json["job"]
    assert clean_film_options(job["options"]) == {"surroundings": "model", "fly_in": False, "bays": 40.0, "closeups": False}
    assert "modelled surroundings" in c.get(f"/api/projects/{pid}").json["job"]["options_word"]
    assert clean_film_options("not json") == {} and clean_film_options({"surroundings": "lava"}) == {}


def test_a_free_film_goes_to_the_persons_own_pc(app, monkeypatch):
    import io as _io
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "t")
    c = client(app)
    pid = project_with_model(c)
    c.post(f"/projects/{pid}/render", data={"quality": "draft", "seconds": "60", "crews": "0.5",
                                             "start": "2027-03-01", "title": "  Berth   works ", "camera": "30"})
    w = app.test_client()
    auth = {"Authorization": "Bearer t"}
    assert w.post("/api/worker/next", headers=auth).json["job"] is None          # not for the paid GPUs
    assert not c.get(f"/api/projects/{pid}").json["machine"].get("pc_connected")

    # Sketch ProMax in Revit pairs with the code the Film tab copies
    con = c.post("/pc/connect", headers={"X-Requested-With": "fetch"}).json
    assert con["connect"].startswith("SITETWIN-CONNECT http") and con["connect"].endswith(con["code"])
    paired = w.post("/api/pair", json={"code": con["code"], "name": "DC-PC"}).json
    assert paired["token"].startswith("pc_")
    assert w.post("/api/pair", json={"code": con["code"], "name": "again"}).status_code in (400, 404)   # once only
    pc = {"Authorization": "Bearer " + paired["token"]}
    assert w.get("/api/worker/keys", headers=pc).status_code == 200
    assert w.post("/api/worker/keys", headers=pc, json={"google": "x"}).status_code == 403  # only the site's own token

    assert w.get("/api/worker/waiting?engine=free", headers=pc).json["waiting"] == 1
    held = w.post("/api/worker/next?engine=free", headers=pc).json         # no keys yet: it would look plain, so it waits
    assert held["job"] is None and held["held"] == "keys"
    assert c.get(f"/api/projects/{pid}").json["machine"]["keys_ready"] is False
    w.post("/api/worker/keys", headers=auth, json={"sketchfab": "s1", "google": "g1"})
    assert w.get("/api/worker/keys", headers=pc).json == {"sketchfab": "s1", "google": "g1"}
    got = w.post("/api/worker/next?engine=gpu", headers=pc).json            # a PC only ever gets free films
    jid = got["job"]["id"]
    from sitetwin_app.store import clean_film_options
    assert clean_film_options(got["job"]["options"]) == {"crews": 0.5, "start": "2027-03-01",
                                                         "title": "Berth works", "camera": 30.0}
    state = c.get(f"/api/projects/{pid}").json
    assert state["job"]["engine"] == "free" and state["machine"]["free_awake"] and state["machine"]["pc_name"] == "DC-PC"
    before = c.get(f"/projects/{pid}/estimate.json?quality=draft&seconds=150&engine=free").json
    assert before["cost"] == 0 and before["free"] and not before["measured"]
    w.post(f"/api/worker/jobs/{jid}/video", headers=pc,
           data={"video": (_io.BytesIO(b"\x00\x00\x00\x18ftypmp42"), "f.mp4"), "per_frame": "9.5"},
           content_type="multipart/form-data")
    after = c.get(f"/projects/{pid}/estimate.json?quality=draft&seconds=150&engine=free").json
    assert after["measured"] and after["minutes"] > before["minutes"]
    assert w.get("/api/worker/keys", headers={"Authorization": "Bearer pc_wrong"}).status_code == 401


def test_the_site_hands_its_keys_to_connected_pcs(app, monkeypatch):
    monkeypatch.setenv("SITETWIN_WORKER_TOKEN", "t")
    w = app.test_client()
    auth = {"Authorization": "Bearer t"}
    assert w.post("/api/worker/keys", headers=auth, json={"sketchfab": "s1", "google": "g1", "x": "no"}).status_code == 200
    assert w.get("/api/worker/keys", headers=auth).json == {"sketchfab": "s1", "google": "g1"}
    assert w.get("/api/worker/keys").status_code == 401
