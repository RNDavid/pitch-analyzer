# pitch-analyzer

Break down one pitching delivery from a phone video, frame by frame, with numbers.

## Using the app (for coaches)

The app runs on your own computer and opens in your web browser. Videos never leave your computer.

**One-time setup**
1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Mac or Windows) and open it. Wait until it says it's running.
2. Download this project: the green **Code** button on GitHub → **Download ZIP**, then unzip it somewhere you'll find it again (e.g. Documents).

**Every time**
1. Make sure Docker Desktop is open.
2. Double-click **`start-mac.command`** (Mac) or **`start-windows.bat`** (Windows) in the project folder. The first start takes about 5 minutes while it builds; after that it's a few seconds. Your browser opens to **http://localhost:8080**.
   - Mac may say the file "can't be opened because it is from an unidentified developer". Right-click it → **Open** → **Open** (only needed once).
   - If double-clicking opens a text editor or does nothing: open Terminal, type `chmod +x ` (with the space), drag `start-mac.command` and `stop-mac.command` into the window, press Enter, then double-click again.
3. Drop in a video, enter the player's height, choose whether it was filmed in slow motion (120 or 240 fps), and press **Analyze pitch**. A 10-second clip takes about a minute.
4. When you're done, double-click **`stop-mac.command`** / **`stop-windows.bat`**, or leave it running. It's only reachable from your own computer.

**In the app**
- **Past analyses** are listed on the left. Each player's height and throwing hand are remembered.
- **Fix key moments**: if foot strike or release is off by a few frames, step through the clip, press *Use this frame*, and re-run. It takes about 20 seconds.
- **Change options** re-runs with a different height or frame rate.
- **Download** the breakdown video, or the numbers as a spreadsheet (CSV).
- Everything is stored in the `data` folder inside the project folder. Delete an analysis in the app, or delete that folder to remove all of them.

## What you get

Give it a clip of one pitch and the pitcher's height. You get back:

- **`*_breakdown.mp4`**: the delivery with a skeleton and angle tags drawn on the body, next to a live panel showing:
  - the current phase (set, leg lift, stride, arm action, follow-through) on a timeline;
  - live front knee, back knee, trunk tilt and hip-shoulder separation;
  - charts of **pelvis movement toward the plate** and **head height compared with the set**;
  - **checks that fill in at foot strike and at release**, each with a guide range;
  - **tempo**: lift to peak, peak to foot strike, foot strike to release.
  It holds for a moment on foot strike and release.
- **`*_key_frames.jpg`**: set, leg-lift peak, foot strike, release and finish side by side, to check that the moments were found correctly.
- **`*_metrics.json`**: every number in the panel.
- **`*_frames.csv`**: per-frame angles and positions, for a spreadsheet.

## How it works

1. **Body tracking**: [MediaPipe Pose Landmarker (Heavy)](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) finds 33 points on the body in every frame. It gives pixel positions and a 3D estimate in meters.
2. **Cleanup**: a running median removes one-frame glitches, then light smoothing.
3. **Key moments** (`pitch_analyzer/analysis.py`):
   - *Handedness*: the leg that lifts is the front leg.
   - *Leg-lift peak*: the front knee is at its highest.
   - *Release*: the throwing arm reaches near-full extension with the hand above the shoulder. Release is the last frame before it whips down.
   - *Foot strike*: the front ankle reaches its landing spot.
   - Any of these can be set by hand (see below).
4. **Measurements**: joint angles come from the 3D estimate. Pelvis and head movement are measured against whichever foot is planted, then scaled to the pitcher's height.
5. **Rendering**: Pillow draws the overlay and panel, and FFmpeg encodes the video.

## Filming tips (these matter more than anything else)

- **Film from the side**, at hip height, with the whole body in frame from set to finish. Stand on the side the pitcher faces during the leg lift (third-base side for a right-hander). Stride, knee bend, forward tilt and pelvis movement all need this angle.
- From **behind**, arm angle, side tilt and elbow height read well, but stride and knee numbers don't. The panel marks a number with **?** when the camera angle is poor for it.
- **Use slow motion** (120 or 240 fps). The arm moves too fast for 30 fps to catch release cleanly. Then pass `--capture-fps` so tempo is in real seconds (see below).
- Keep the phone still (a tripod or a fence clip) and don't zoom.
- One pitch per clip. Trim off long pauses before and after.

## Running from source (developers)

The Docker image is the easy way: `docker compose up -d --build`, then open http://localhost:8080.

Without Docker you need Python 3.10+, FFmpeg, and on Linux the OpenGL/EGL libraries MediaPipe loads (`apt-get install ffmpeg libegl1 libgles2 libgl1`).

```bash
pip install -e ".[ui,dev]"
pitch-analyzer-ui                      # the browser app, on http://localhost:8080
pitch-analyzer my_pitch.mov --height 6ft1 --capture-fps 120   # or the command line
pytest
```

Layout: `pitch_analyzer/pose.py` (body tracking), `analysis.py` (key moments and measurements), `checks.py` (guide ranges), `render.py` (video and panel), `pipeline.py` (one run, shared by the command line and the app), `server.py` and `web/` (the browser app).

### Command line

The pose model (~30 MB) downloads into `models/` on first run. Results go to `out/`.

Options:

| Option | What it does |
|---|---|
| `--height` | Pitcher's height: `66`, `5ft6`, `5-6` or `168cm`. Used to scale inches. |
| `--throws R\|L` | Throwing hand. Detected automatically by default. |
| `--capture-fps 240` | For slow-motion clips: the rate it was filmed at. iPhones save slow-motion at 30 fps, so without this tempo is shown in frames. |
| `--foot-strike N`, `--release N`, `--peak-lift N`, `--lift-start N` | Set a moment by hand if detection got it wrong. Frame numbers are shown on the video and key-frames image. Re-runs are quick because body tracking is cached in `out/`. |
| `--speed 0.5` | Playback speed of the output. Default: half speed, or normal speed for clips already in slow motion. |
| `--freeze 1.0` | Seconds to hold on foot strike and release (0 turns it off). |
| `--guides my_guides.json` | Change the guide ranges or hide checks (see `pitch_analyzer/checks.py`). |
| `--no-video` | Only write the numbers and key frames. |

### Coach's guide ranges

The default ranges are rough starting points from adult studies. They are not verdicts: youth pitchers, body types and styles vary, and these are estimates from one camera. Edit them for the pitchers you coach:

```json
{
  "stride_pct_height": {"low": 70, "high": 85},
  "separation": {"show": false}
}
```

## Known limits

- One phone camera can't see depth well. Treat the numbers as a way to **compare the same pitcher across clips filmed the same way**, not as lab measurements.
- iPhone slow-motion clips play the first and last moments at normal speed. Tempo is accurate as long as the delivery falls in the slow part.
- Key-moment detection is tuned on very little footage so far. Check the key-frames image, and override with the frame options when it's off.
- Assumes the camera is roughly level.

## Privacy

Player videos, especially of kids, stay on your machine: the app only listens on `127.0.0.1` and stores everything in `data/`. `.gitignore` blocks videos, `data/` and outputs from being committed; keep it that way.

## Roadmap

1. ~~Core script: clip in, annotated video and numbers out~~
2. Tune key-moment detection on 5–10 side-view clips
3. ~~Local browser app plus Docker image, so a coach can drag and drop a clip~~
4. Publish a ready-built image so the first start doesn't need to build
5. Side-by-side comparisons, per-player history, PDF report, written coaching notes
