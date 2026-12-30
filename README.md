# SiteTwin

**The build, played back before it happens.** SiteTwin takes a project's IFC model
exported from Revit, sets it in the *real* surroundings of its site, and renders the
construction sequence as a film a few minutes long: the structure going up in the
order it is built, with the cranes, piling rigs, trucks, pumps and crews that build it.

Not a cartoon. The aim throughout is that a client, a planner or a site manager looks
at it and recognises a real site.

SiteTwin is the ninth application on Project Control (`ahisham92/Project_Management`),
mounted at `/sitetwin` behind the site's sign-in, the same way Iris and Triton are.

## How a project goes

| Stage | What happens | Status |
|---|---|---|
| **Model** | Upload the `.ifc` from Revit. It is read for its elements, storeys and containment. | Working |
| **Location** | Taken from the model's `IfcSite` (latitude, longitude, elevation), or typed in. | Working |
| **Environment** | The real surroundings are fetched around that point, automatically: terrain, aerial imagery, existing buildings, roads, railways and water. | Working (render worker) |
| **Sequence** | A first draft is read straight from the model (storey by storey, foundations → frame → floors → envelope → services). The planner edits it, or brings in a P6 / MS Project programme, and each step gets its plant and crews. | Draft working |
| **Video** | The sequence rendered as a film with the real sun for the site and date, plant and crews at work, captions and credits. Press **Make the video** on the project page. | Working (render worker) |

## Architecture

The web app here is deliberately light (Flask + SQLite, pure Python, nothing to compile)
so it runs inside Project Control on PythonAnywhere. The heavy lifting, which needs a GPU,
runs as a separate **render worker** that picks up jobs and posts the finished video back.

```
 Revit ──IFC──▶ SiteTwin web app ──job──▶ Render worker (GPU)
                 (projects, model,          ├─ IFC → meshes (IfcOpenShell)
                  location, sequence)       ├─ Environment at the site's coordinates
                       ▲                    ├─ Sequence → animated timeline
                       └──── video ─────────└─ Render (Unreal Engine 5 / Blender Cycles)
```

**The screens** use **CDT.Web** (`sitetwin_app/static/cdt/`): the look and controls of the
Dar [CDT.SDK](https://github.com/Dar-Structural-Computational-Design/CDT-SDK) (`CDT.Wpf`) carried
to the browser. `cdt.css` holds the SDK's design tokens in its four palettes (Dar / CDT brand ×
light / dark, values copied from `CDT.Wpf/Themes/Palette.*.xaml`) and its style catalogue under
the same names (primary / soft / muted / ghost / icon buttons, split and drop-down buttons,
segmented control, search and form fields, NumberBox, PathBox, filter chips, outcome labels,
status dots, progress and utilization bars, InfoBar, EmptyState, StepIndicator, DataGrid,
DialogHost, menus, tooltips, InfoTip, Kbd, app bar with the Dar logo and version label).
`cdt.js` adds their behaviour: theme and brand switching, toasts, in-page dialogs in place of
`window.confirm`, NumberBox arithmetic and spin keys, sortable grids, menus and FocusAssist.
The glyphs are an inline SVG sprite (`templates/_icons.html`). When the SDK palette changes,
copy the new values into `cdt.css`.

**Making it real** (the original plan; see "The render worker" for what is built):

- **Geometry:** IfcOpenShell converts IFC to glTF with Revit materials kept; `IfcMapConversion`
  or the site's lat/long places it exactly.
- **Environment:** Google Photorealistic 3D Tiles (or Cesium ion) for the real surroundings,
  with Copernicus / SRTM terrain and OpenStreetMap buildings and roads as the fallback where
  tiles are thin. The site itself is cut back to a construction site: hoarding, a cleared and
  graded plot, laydown areas, site cabins.
- **Equipment and people:** a library of real, rigged plant (tower and crawler cranes, piling
  rigs, excavators, concrete pumps and trucks, MEWPs) and crews in PPE, placed per sequence
  step and animated (crane lifts, pours, deliveries) rather than elements just appearing.
- **Rendering:** Unreal Engine 5 (Lumen, Nanite, Movie Render Queue) for photo-real output,
  with Blender Cycles as the scriptable headless alternative. Real sun position from the
  site's coordinates and the programme dates.

## Free films on your own PC, from Revit

Films asked for with **My PC (free)** on the Film tab are made by a Windows PC of your own (the
paid cloud GPUs take only the others), through the **SiteTwin films** button on the Sketch ProMax
tab in Revit. There is nothing to install:

1. On the Film tab, **Copy connect code** copies a one-time line
   `SITETWIN-CONNECT <site> <code>` (valid 30 minutes, `POST /pc/connect`).
2. In Revit, click **SiteTwin films**. Sketch ProMax reads the line from the clipboard, pairs with
   `POST /api/pair` and keeps the PC's own token (encrypted for that Windows user). The token only
   ever gets that account's free films.
3. The first time, it fetches uv, Python 3.13, bpy, IfcOpenShell, ffmpeg and this code into
   `%LOCALAPPDATA%\SketchProMax\SiteTwin` (about 1 GB, no admin rights), then runs
   `python -m sitetwin_worker serve --site <site> --engine free` as a separate low-priority process,
   so Revit is not slowed. It starts again whenever Revit opens.

The worker fetches the Sketchfab token and Google key from the site (`GET /api/worker/keys`); the
workflow **Give the website the keys** copies them there from this repository's secrets. While a
film renders the PC is kept awake. After each film the PC reports its speed a frame, so the
estimate on the page becomes the PC's own.

## The render worker

Nothing is done site by site. Press **Make the video** on a project and a render
machine does the rest:

1. **Model.** IfcOpenShell turns every element of the IFC into a mesh in metres.
2. **Surroundings**, from the location alone (`sitetwin_worker/environment.py`), each optional:
   - terrain: AWS Terrain Tiles (SRTM, Copernicus, national surveys), with the site graded flat,
     an excavation for the foundations, and the sea where the tiles say there is sea;
   - aerial imagery draped over the terrain: Esri World Imagery by default, or any XYZ service
     (`SITETWIN_IMAGERY_URL`, e.g. Mapbox, MapTiler or a national orthophoto);
   - OpenStreetMap through Overpass: the neighbouring buildings at their mapped heights or
     storeys (believable heights where they are not mapped), roads, rail, water, parks.
     Buildings on the site itself are cleared.
3. **Sequence** (`sequence.py`). Storey by storey, foundations → frame → floors → stairs →
   roof → envelope → finishes → services, each element placed in turn: concrete grows from its
   base, beams, precast and glazing are lowered in, finishes appear.
4. **Plant and crews** (`equipment.py`). A tower crane sized to the building (its jib swings to
   each lifted element, the hook pays out to it), a piling rig and an excavator in the dig,
   mixer and flatbed trucks coming and going through the gate, a boom pump at the pours, a
   scissor lift round the facade, and the crew for each step on the floor being built. Hoarding,
   a gate on the land side, site cabins and a laydown area. Each is modelled in code; drop a
   real glTF model (e.g. `tower_crane.glb`) into the folder `SITETWIN_ASSETS` names and it is used
   instead.
5. **Render** (`scene.py`). Blender Cycles, on the GPU when there is one. Physical sky and the sun at
   the site's real latitude/longitude and date, AgX colour, procedural concrete, steel, glass,
   soil and asphalt, a slow orbiting camera. Each frame is captioned with the step being built
   and the data credits; ffmpeg joins them into an MP4, sent back to the project.

| Quality | Size | A frame on a mid-range GPU | A frame on a 4-core CPU |
|---|---|---|---|
| preview | 640×360 | under 1 s | about 5 s |
| draft | 1280×720 | 1–2 s | about 25 s |
| final | 1920×1080 | 3–6 s | minutes |

A 90-second film at 30 fps is 2,700 frames, so a final film wants a GPU.

### Running a render machine on your own PC

```bash
pip install -r requirements-worker.txt        # Python 3.13; ffmpeg on PATH
export SITETWIN_WORKER_TOKEN=...              # the same token set on the site
python -m sitetwin_worker serve --site https://your.site/sitetwin
```

It only calls out to the site, so it works behind an office firewall, on a PC or on a cloud GPU.
To render one model directly, without the site:

```bash
python -m sitetwin_worker render model.ifc --out film/ --quality draft --seconds 90
python -m sitetwin_worker render model.ifc --frames 1,400,900 --quality preview   # a few stills to check
python tools/make_sample_ifc.py sample.ifc --lat 33.66 --lon 35.42                # a test building
```

### Rendering in the cloud with Modal (recommended)

[Modal](https://modal.com) runs the renderer on a cloud GPU only while a film is being made, so
nothing runs on anyone's PC and nothing is paid while idle. A film is split into parts rendered on
several GPUs at once (10 by default), so a 5-minute film takes about as long as a 30-second one.

Rough cost on an L4 GPU (about $0.80 an hour): a 90-second 1080p film $1.50–3, a 5-minute one
$4–10; 720p drafts about a third of that. Each finished video shows its real GPU time and cost.

**Set up once:**

1. Make a Modal account at modal.com, then **Settings → API tokens → New token**.
2. In this repository on GitHub, **Settings → Secrets and variables → Actions**, add:
   `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` (from step 1), `SITETWIN_SITE_URL`
   (e.g. `https://yoursite.com/sitetwin`) and `SITETWIN_WORKER_TOKEN` (any long random string).
3. On the website's host, set the environment variable `SITETWIN_WORKER_TOKEN` to the same string.
4. Run **Actions → Deploy renderer to Modal → Run workflow** (it also runs on every push to main).
5. Optional, so renders start at once instead of within 2 minutes: set `SITETWIN_WAKE_URL` on the
   website to the `wake` address the deploy prints (`https://<workspace>--sitetwin-wake.modal.run`).

To deploy from a PC instead: `pip install modal`, `modal setup`, the `modal secret create` line from
the workflow, then `modal deploy modal_app.py`.

### A drone survey of the site

On the project's **Location** tab, drop a drone video of the site (with its DJI `.SRT` file if the
drone wrote one: it holds the GPS), drone photos, or a finished photogrammetry model (a `.zip` of
an OBJ from OpenDroneMap, Pix4D, DJI Terra, Metashape..., or a `.glb`).

1. A video or photos go through [OpenDroneMap](https://opendronemap.org) on a 16-core Modal machine
   (`modal_survey.py`, its own Modal app, deployed with the renderer): sharp frames are picked out,
   matched, and made into a textured 3D mesh. A few minutes of video take 20 to 60 minutes and about
   a dollar, once.
2. The model is levelled (with no GPS, from where the drone flew), centred, cut down to ~450k faces,
   saved as one `.glb` with JPEG textures, and drawn from above (`plan.png`) - `survey.normalise`.
3. With GPS it is placed by itself (UTM, with the grid's turn from true north). Without, its plan is
   laid on the satellite map on the Location tab and moved, turned and sized by hand (east, north,
   turn, width), saved with the project.
4. In every film after that, near the works the survey replaces the modelled or Google surroundings
   (they are cut away wherever the survey covers them), its heights matched to the ground round the
   works, the works area itself cut out of it (and at sea, its water). See `sitetwin_worker/survey.py`.

To check the drone step alone: **Actions -> Try the drone step** with a video's URL, or
`modal run modal_survey.py::try_video --video flight.mp4`; locally, `python -m sitetwin_worker survey
odm-result.zip --out ready/` and `python -m sitetwin_worker render model.ifc --survey ready/
--survey-place '{"width": 250}'`.

### Making it more real, next

- Google Photorealistic 3D Tiles for cities that have them (needs a Google Maps Platform key).
- Real plant and crew models (manufacturer or photogrammetry glTFs) in `SITETWIN_ASSETS`.
- Formwork, rebar cages and props shown before each pour; scaffolding on the facade.
- Dust, vehicle tracks and weather; the programme's real dates for the sun and the seasons.
- Bringing in the planner's own programme (P6 / MS Project XML, or IFC 4D tasks) instead of the draft.

## Running it

```bash
pip install -r requirements-dev.txt
SITETWIN_DEV_ACCOUNT=me python -m sitetwin_app      # http://localhost:5055
python -m pytest
```

Data (database, models, videos) goes to `SITETWIN_DATA_DIR`, or `./data` when that is not set.

## Mounted in Project Control

Project Control imports `sitetwin_app.wsgi` and uses `application`, `get_app()`,
`is_public(path)` and `SITE_KEY`: it signs the person in, checks their account has been
given SiteTwin, and puts `{"id", "name", "login"}` into the request under `SITE_KEY`.
SiteTwin has no sign-in of its own. To update the site, copy the `sitetwin_app` folder
into the site's repository beside `app` and note the commit in its `SOURCE.txt`.
