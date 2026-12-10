"""Local web UI: drop a clip in the browser, set options, get the breakdown.

Runs on the coach's own computer (inside Docker, or `pitch-analyzer-ui`).
Videos and results are stored under PITCH_ANALYZER_DATA (default ./data)
and never leave the machine.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .pipeline import Options, output_names, probe, run

DATA = Path(os.environ.get("PITCH_ANALYZER_DATA", "data")).resolve()
ANALYSES = DATA / "analyses"
WEB = Path(__file__).resolve().parent / "web"
STEM = "pitch"
VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".avi", ".mkv", ".webm"}
MAX_UPLOAD = 2 * 1024**3  # 2 GB

_lock = threading.Lock()
_worker = ThreadPoolExecutor(max_workers=1)  # one analysis at a time: it's CPU-heavy


# ------------------------------------------------------------------ storage

def _dir(aid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", aid):
        raise HTTPException(404, "No such analysis")
    d = ANALYSES / aid
    if not (d / "meta.json").exists():
        raise HTTPException(404, "No such analysis")
    return d


def _read(aid: str) -> dict:
    return json.loads((_dir(aid) / "meta.json").read_text())


def _write(d: Path, meta: dict) -> None:
    tmp = d / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=2))
    tmp.replace(d / "meta.json")


def _update(aid: str, **changes) -> dict:
    with _lock:
        d = ANALYSES / aid
        meta = json.loads((d / "meta.json").read_text())
        meta.update(changes)
        _write(d, meta)
        return meta


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True,
                   capture_output=True)


def _recover() -> None:
    """Jobs that were running when the app stopped can't resume; say so."""
    ANALYSES.mkdir(parents=True, exist_ok=True)
    for meta_path in ANALYSES.glob("*/meta.json"):
        meta = json.loads(meta_path.read_text())
        if meta.get("status") in ("queued", "running"):
            meta.update(status="error", error="The app was restarted during this analysis. Run it again.")
            _write(meta_path.parent, meta)


@asynccontextmanager
async def _lifespan(_app):
    _recover()
    yield


app = FastAPI(title="Pitch Analyzer", lifespan=_lifespan)


# ------------------------------------------------------------------ API

class RunOptions(BaseModel):
    player: str | None = Field(default=None, max_length=60)
    height_in: float = Field(ge=36, le=96)
    throws: Literal["auto", "R", "L"] = "auto"
    capture_fps: float | None = Field(default=None, ge=1, le=2000)
    speed: float | None = Field(default=None, gt=0, le=2)
    freeze_s: float = Field(default=1.0, ge=0, le=5)
    lift_start: int | None = Field(default=None, ge=0)
    peak_lift: int | None = Field(default=None, ge=0)
    foot_strike: int | None = Field(default=None, ge=0)
    release: int | None = Field(default=None, ge=0)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/analyses")
def list_analyses():
    items = []
    for meta_path in ANALYSES.glob("*/meta.json"):
        m = json.loads(meta_path.read_text())
        items.append({k: m.get(k) for k in ("id", "created", "player", "filename", "status")})
    items.sort(key=lambda m: m["created"], reverse=True)
    return items


@app.post("/api/analyses")
def upload(file: UploadFile = File(...)):
    """Store a clip, read its details, and make a small preview for the browser."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in VIDEO_EXTS:
        raise HTTPException(400, f"That doesn't look like a video ({ext or 'no extension'}). "
                                 "Use .mov or .mp4.")
    aid = uuid.uuid4().hex[:12]
    d = ANALYSES / aid
    d.mkdir(parents=True)
    src = d / f"input{ext}"
    size = 0
    try:
        with open(src, "wb") as f:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "That video is over 2 GB. Trim it to one pitch first.")
                f.write(chunk)
        try:
            info = probe(src)
        except Exception:
            raise HTTPException(400, "Couldn't read that video. Try exporting it again as .mov or .mp4.")
        if info["duration_s"] > 60:
            raise HTTPException(400, "That clip is over a minute. Trim it to one pitch and try again.")
        # Browser-friendly copy (iPhone HEVC .mov files don't play everywhere),
        # with the same frames so frame numbers match the analysis.
        _ffmpeg("-i", str(src), "-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "26", "-pix_fmt", "yuv420p", "-g", "10", "-an", "-fps_mode", "passthrough",
                "-movflags", "+faststart", str(d / "preview.mp4"))
        _ffmpeg("-ss", str(info["duration_s"] / 2), "-i", str(src), "-frames:v", "1",
                "-vf", "scale=-2:240", str(d / "poster.jpg"))
    except HTTPException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(500, f"Couldn't process that video: {e}")
    meta = {
        "id": aid,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "filename": file.filename,
        "input": src.name,
        "probe": info,
        "player": None,
        "status": "uploaded",
        "stage": None,
        "progress": 0.0,
        "error": None,
        "options": None,
        "summary": None,
    }
    _write(d, meta)
    return meta


@app.get("/api/analyses/{aid}")
def get_analysis(aid: str):
    return _read(aid)


@app.post("/api/analyses/{aid}/run")
def start(aid: str, opts: RunOptions):
    meta = _read(aid)
    if meta["status"] in ("queued", "running"):
        raise HTTPException(409, "This clip is already being analysed.")
    n = (meta["summary"] or {}).get("n_frames") or meta["probe"]["frames"]
    for key in ("lift_start", "peak_lift", "foot_strike", "release"):
        v = getattr(opts, key)
        if v is not None and v >= n:
            raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} frame {v} is past the end of the clip ({n} frames).")
    meta = _update(aid, status="queued", stage="Waiting", progress=0.0, error=None,
                   options=opts.model_dump(), player=(opts.player or "").strip() or None)
    _worker.submit(_job, aid, opts)
    return meta


@app.delete("/api/analyses/{aid}")
def delete(aid: str):
    d = _dir(aid)
    if _read(aid)["status"] == "running":
        raise HTTPException(409, "Wait for the analysis to finish before deleting it.")
    shutil.rmtree(d)
    return {"deleted": aid}


@app.get("/api/analyses/{aid}/files/{name}")
def get_file(aid: str, name: str, download: bool = False):
    d = _dir(aid)
    meta = _read(aid)
    allowed = {"preview.mp4", "poster.jpg", meta["input"]} | {
        v for k, v in output_names(STEM).items() if k != "pose_cache"}
    if name not in allowed or not (d / name).exists():
        raise HTTPException(404, "No such file")
    filename = None
    if download:
        who = re.sub(r"[^A-Za-z0-9_-]+", "_", meta.get("player") or "pitch").strip("_") or "pitch"
        filename = f"{who}_{meta['created'][:10]}_{name.removeprefix(STEM + '_')}"
    return FileResponse(d / name, filename=filename)


# ------------------------------------------------------------------ worker

def _job(aid: str, opts: RunOptions) -> None:
    d = ANALYSES / aid
    meta = json.loads((d / "meta.json").read_text())
    last = [0.0]

    def progress(stage: str, frac: float) -> None:
        now = time.monotonic()
        if now - last[0] > 0.5 or frac >= 1.0:
            last[0] = now
            _update(aid, stage=stage, progress=round(frac, 3))

    _update(aid, status="running", stage="Starting", progress=0.0)
    try:
        summary = run(
            d / meta["input"], d,
            Options(height_in=opts.height_in, throws=opts.throws, capture_fps=opts.capture_fps,
                    speed=opts.speed, freeze_s=opts.freeze_s, lift_start=opts.lift_start,
                    peak_lift=opts.peak_lift, foot_strike=opts.foot_strike, release=opts.release),
            stem=STEM, progress=progress,
        )
        _update(aid, status="done", stage="Done", progress=1.0, summary=summary,
                finished=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    except Exception as e:  # show the reason in the UI
        _update(aid, status="error", error=str(e) or e.__class__.__name__)


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


def main() -> None:
    import uvicorn

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    print(f"Pitch Analyzer is running: open http://localhost:{port} in your browser")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
