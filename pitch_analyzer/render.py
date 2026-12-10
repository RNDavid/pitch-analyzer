"""Draw the annotated video: the delivery with a skeleton and angle tags, and
a live panel beside it (phase, charts, checkpoints, tempo)."""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import landmarks as L
from .analysis import PHASES, Analysis
from .pose import iter_frames

VIDEO_H = 1280
PANEL_W = 640
M = 28  # panel margin

BG = (17, 20, 24)
CARD = (27, 31, 37)
GRID = (52, 58, 66)
TEXT = (232, 234, 237)
MUTED = (154, 160, 166)
FAINT = (95, 101, 110)
THROW = (242, 169, 0)      # throwing side
GLOVE = (79, 195, 247)     # glove side
SPINE = (240, 240, 240)
OK = (52, 199, 89)
OUTSIDE = (255, 159, 10)
PELVIS_C = (79, 195, 247)
HEAD_C = (199, 146, 234)
PHASE_COLORS = [(70, 76, 84), (88, 101, 242), (0, 168, 150), (242, 169, 0), (190, 90, 120)]

FONT_PATHS = {
    "regular": [
        "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    "bold": [
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
}


@lru_cache(maxsize=None)
def font(size: int, weight: str = "regular") -> ImageFont.ImageFont:
    for p in FONT_PATHS[weight]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _text(draw, xy, s, size=18, weight="regular", fill=TEXT, anchor="la"):
    draw.text(xy, s, font=font(size, weight), fill=fill, anchor=anchor)


def _pill(draw, xy, s, color, size=17, anchor_center=True):
    f = font(size, "bold")
    l, t, r, b = draw.textbbox((0, 0), s, font=f)
    w, h = r - l + 14, b - t + 10
    x, y = xy
    if anchor_center:
        x, y = x - w / 2, y - h / 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=7, fill=(15, 15, 15), outline=color, width=2)
    draw.text((x + 7 - l, y + 5 - t), s, font=f, fill=color)


# ------------------------------------------------------------------ body

def draw_body(img: Image.Image, a: Analysis, t: int, scale: float) -> None:
    d = ImageDraw.Draw(img)
    p = a.img[t] * scale
    s = a.sides

    for i, j in L.BONES:
        if a.sides.is_throwing_side(i) and a.sides.is_throwing_side(j):
            c = THROW
        elif i in (L.L_SHOULDER, L.L_HIP) and j in (L.R_SHOULDER, L.R_HIP):
            c = SPINE
        else:
            c = GLOVE
        d.line([tuple(p[i]), tuple(p[j])], fill=c, width=5)
    hip_mid = (p[L.L_HIP] + p[L.R_HIP]) / 2
    sh_mid = (p[L.L_SHOULDER] + p[L.R_SHOULDER]) / 2
    d.line([tuple(hip_mid), tuple(sh_mid)], fill=SPINE, width=4)
    for idx in range(11, 33):
        if idx in (17, 18, 19, 20, 21, 22):  # skip finger points
            continue
        x, y = p[idx]
        c = THROW if a.sides.is_throwing_side(idx) else GLOVE
        d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=c, outline=(0, 0, 0), width=1)
    x, y = p[L.NOSE]
    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=SPINE, outline=(0, 0, 0))

    ser = a.series
    side = 1 if p[s.f_knee][0] < p[s.b_knee][0] else -1  # put tags on the outside
    _pill(d, (p[s.f_knee][0] - side * 58, p[s.f_knee][1]), f"{ser['front_knee'][t]:.0f}°", GLOVE)
    _pill(d, (p[s.b_knee][0] + side * 58, p[s.b_knee][1]), f"{ser['back_knee'][t]:.0f}°", THROW)
    mid = (hip_mid + sh_mid) / 2
    _pill(d, (mid[0] + side * 95, mid[1]), f"tilt {ser['trunk_forward'][t]:.0f}°", SPINE)
    e = p[s.t_elbow]
    _pill(d, (e[0], e[1] - 34), f"elbow {ser['elbow'][t]:.0f}°", THROW, size=15)


# ------------------------------------------------------------------ panel

def _chart(d, box, series, t, events, color, title, unit, n):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=12, fill=CARD)
    _text(d, (x0 + 16, y0 + 12), title, 17, "bold", TEXT)
    val = series[t]
    _text(d, (x1 - 16, y0 + 12), f"{val:+.1f} {unit}", 17, "bold", color, anchor="ra")
    px0, py0, px1, py1 = x0 + 46, y0 + 44, x1 - 16, y1 - 14
    lo, hi = float(np.nanmin(series)), float(np.nanmax(series))
    lo, hi = min(lo, 0), max(hi, 0)
    pad = max(1.0, (hi - lo) * 0.12)
    lo, hi = lo - pad, hi + pad

    def X(i):
        return px0 + (px1 - px0) * i / max(1, n - 1)

    def Y(v):
        return py1 - (py1 - py0) * (v - lo) / (hi - lo)

    d.line([(px0, Y(0)), (px1, Y(0))], fill=GRID, width=1)
    for v in (lo + pad, hi - pad):
        _text(d, (px0 - 8, Y(v)), f"{v:.0f}", 13, fill=FAINT, anchor="rm")
    for name, fi in events:
        xi = X(fi)
        for yy in range(int(py0), int(py1), 8):
            d.line([(xi, yy), (xi, yy + 4)], fill=GRID, width=1)
        _text(d, (xi, py0 - 2), name, 12, fill=FAINT, anchor="mb")
    pts = [(X(i), Y(series[i])) for i in range(0, t + 1)]
    if len(pts) > 1:
        d.line(pts, fill=color, width=3, joint="curve")
    cx, cy = X(t), Y(val)
    d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=color, outline=BG, width=2)


def _check_rows(d, x0, y, w, title, results, reached):
    _text(d, (x0, y), title, 17, "bold", TEXT)
    _text(d, (x0 + w, y + 2), "guide", 13, fill=FAINT, anchor="ra")
    y += 30
    for r in results:
        g = r.guide
        if not reached:
            dot, vcol, val = GRID, FAINT, "—"
        elif r.low_confidence:
            dot, vcol, val = FAINT, FAINT, r.value_text() + " ?"
        else:
            dot = {"ok": OK, "outside": OUTSIDE, "info": MUTED}[r.status]
            vcol, val = TEXT, r.value_text()
        d.ellipse([x0, y + 5, x0 + 10, y + 15], fill=dot)
        _text(d, (x0 + 20, y), g.label, 16, fill=TEXT if reached and not r.low_confidence else MUTED)
        _text(d, (x0 + w - 92, y), val, 16, "bold", vcol, anchor="ra")
        _text(d, (x0 + w, y + 1), r.range_text(), 14, fill=FAINT, anchor="ra")
        y += 27
    return y


def draw_panel(a: Analysis, t: int, height: int) -> Image.Image:
    img = Image.new("RGB", (PANEL_W, height), BG)
    d = ImageDraw.Draw(img)
    ev = a.events
    n = a.track.n_frames
    w = PANEL_W - 2 * M

    # Header: phase + timeline
    hand = {"R": "Right-handed", "L": "Left-handed"}[a.sides.throws]
    _text(d, (M, 24), f"PITCH BREAKDOWN  ·  {hand}", 15, "bold", MUTED)
    phase = ev.phase(t)
    _text(d, (M, 48), phase, 40, "bold", PHASE_COLORS[PHASES.index(phase)])
    bounds = [0, ev.lift_start, ev.peak_lift, ev.foot_strike, ev.release, n - 1]
    by = 112
    for k in range(5):
        xa = M + w * bounds[k] / (n - 1)
        xb = M + w * bounds[k + 1] / (n - 1)
        col = PHASE_COLORS[k] if bounds[k] <= t else tuple(int(c * 0.45) for c in PHASE_COLORS[k])
        d.rectangle([xa, by, xb, by + 12], fill=col)
    for name, fi in (("lift", ev.peak_lift), ("foot strike", ev.foot_strike), ("release", ev.release)):
        xi = M + w * fi / (n - 1)
        d.line([(xi, by - 4), (xi, by + 16)], fill=TEXT, width=2)
        _text(d, (xi, by + 20), name, 13, fill=MUTED, anchor="ma")
    xc = M + w * t / (n - 1)
    d.polygon([(xc - 7, by - 10), (xc + 7, by - 10), (xc, by - 1)], fill=TEXT)

    # Live angles
    ty = 160
    tiles = [
        ("Front knee", a.series["front_knee"][t], GLOVE),
        ("Back knee", a.series["back_knee"][t], THROW),
        ("Trunk tilt", a.series["trunk_forward"][t], SPINE),
        ("Separation", a.series["separation"][t], TEXT),
    ]
    tw = (w - 3 * 10) / 4
    for k, (label, v, col) in enumerate(tiles):
        x = M + k * (tw + 10)
        d.rounded_rectangle([x, ty, x + tw, ty + 78], radius=12, fill=CARD)
        _text(d, (x + 12, ty + 10), label, 13, fill=MUTED)
        _text(d, (x + 12, ty + 30), f"{v:.0f}°", 30, "bold", col)

    # Charts
    marks = [("FS", ev.foot_strike), ("REL", ev.release)]
    _chart(d, (M, 252, M + w, 432), a.series["pelvis_forward_in"], t, marks, PELVIS_C,
           "Pelvis toward plate", "in", n)
    _chart(d, (M, 444, M + w, 624), a.series["head_height_in"], t, marks, HEAD_C,
           "Head height vs set", "in", n)

    # Checks
    fs_checks = [r for r in a.checks if r.guide.moment == "fs"]
    rel_checks = [r for r in a.checks if r.guide.moment == "release"]
    y = _check_rows(d, M, 644, w, "At foot strike", fs_checks, t >= ev.foot_strike)
    y = _check_rows(d, M, y + 14, w, "At release", rel_checks, t >= ev.release)

    # Tempo
    y += 14
    _text(d, (M, y), "Tempo", 17, "bold", TEXT)
    y += 30
    for label, key, fi in (
        ("Lift to peak", "lift_to_peak", ev.peak_lift),
        ("Peak to foot strike", "peak_to_foot_strike", ev.foot_strike),
        ("Foot strike to release", "foot_strike_to_release", ev.release),
    ):
        span = a.tempo[key]
        if t < fi:
            val, col = "—", FAINT
        elif span["seconds"] is not None:
            val, col = f"{span['seconds']:.2f} s", TEXT
        else:
            val, col = f"{span['frames']} frames", TEXT
        _text(d, (M + 20, y), label, 16, fill=TEXT if t >= fi else MUTED)
        _text(d, (M + w - 92, y), val, 16, "bold", col, anchor="ra")
        y += 27

    # Footer
    fy = height - 64
    d.line([(M, fy - 10), (M + w, fy - 10)], fill=GRID)
    view = {"side": "side view", "behind": "filmed from behind", "front": "filmed from the front",
            "angled": "angled view"}[a.camera_view]
    _text(d, (M, fy), f"{view.capitalize()}  ·  {a.timing_note}", 13, fill=MUTED)
    _text(d, (M, fy + 20), "Estimates from one phone camera: guides, not verdicts.  ? = weak for this angle", 13, fill=FAINT)
    return img


# ------------------------------------------------------------------ frames & video

def compose(frame_bgr: np.ndarray, a: Analysis, t: int, banner: str | None = None) -> Image.Image:
    h, w = frame_bgr.shape[:2]
    scale = VIDEO_H / h
    vw = int(round(w * scale / 2) * 2)
    video = Image.fromarray(frame_bgr[:, :, ::-1]).resize((vw, VIDEO_H), Image.BILINEAR)
    draw_body(video, a, t, scale)
    vd = ImageDraw.Draw(video)
    secs = "" if a.seconds_per_frame is None else f"  ·  {t * a.seconds_per_frame:.2f} s"
    _text(vd, (16, VIDEO_H - 16), f"frame {t}{secs}", 16, "bold", TEXT, anchor="lb")
    if banner:
        _pill(vd, (vw / 2, 50), banner, TEXT, size=30)
    canvas = Image.new("RGB", (vw + PANEL_W, VIDEO_H), BG)
    canvas.paste(video, (0, 0))
    canvas.paste(draw_panel(a, t, VIDEO_H), (vw, 0))
    return canvas


def render_video(video_path: Path, a: Analysis, out_path: Path,
                 speed: float = 0.5, freeze_s: float = 1.0, progress=None) -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is required to write the video")
    fps_out = a.track.fps * speed
    n = a.track.n_frames
    holds = {a.events.foot_strike: "FOOT STRIKE", a.events.release: "RELEASE"}
    n_hold = int(round(freeze_s * fps_out))
    proc = None
    try:
        for t, frame in enumerate(iter_frames(video_path)):
            if t >= n:
                break
            img = compose(frame, a, t)
            if proc is None:
                W, H = img.size
                proc = subprocess.Popen([
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                    "-r", f"{fps_out:.4f}", "-i", "-",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
                    "-movflags", "+faststart", str(out_path),
                ], stdin=subprocess.PIPE)
            proc.stdin.write(img.tobytes())
            if t in holds and n_hold > 0:
                held = compose(frame, a, t, banner=holds[t]).tobytes()
                for _ in range(n_hold):
                    proc.stdin.write(held)
            if progress and t % 5 == 0:
                progress(t, n)
    finally:
        if proc is not None:
            proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError("ffmpeg failed while writing the video")


def key_frame_picks(a: Analysis) -> list[tuple[str, int]]:
    ev = a.events
    n = a.track.n_frames
    return [
        ("Set", max(0, ev.lift_start - 5)),
        (f"Leg lift peak · {ev.peak_lift}", ev.peak_lift),
        (f"Foot strike · {ev.foot_strike}", ev.foot_strike),
        (f"Release · {ev.release}", ev.release),
        ("Finish", min(n - 1, ev.release + (n - 1 - ev.release) // 2)),
    ]


def render_key_frames(video_path: Path, a: Analysis, out_path: Path) -> None:
    """One image with the detected moments side by side, to check detection quickly."""
    picks = key_frame_picks(a)
    wanted = {t for _, t in picks}
    grabbed = {}
    for t, frame in enumerate(iter_frames(video_path)):
        if t in wanted:
            grabbed[t] = frame
        if t >= max(wanted):
            break
    tiles = []
    for label, t in picks:
        frame = grabbed[t]
        h, w = frame.shape[:2]
        scale = VIDEO_H / h
        img = Image.fromarray(frame[:, :, ::-1]).resize((int(w * scale), VIDEO_H), Image.BILINEAR)
        draw_body(img, a, t, scale)
        img = img.resize((img.width * 640 // VIDEO_H, 640), Image.BILINEAR)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, img.width, 40], fill=BG)
        _text(d, (12, 10), label, 18, "bold", TEXT)
        tiles.append(img)
    sheet = Image.new("RGB", (sum(t.width for t in tiles) + 8 * (len(tiles) - 1), 640), BG)
    x = 0
    for tile in tiles:
        sheet.paste(tile, (x, 0))
        x += tile.width + 8
    sheet.save(out_path, quality=90)
