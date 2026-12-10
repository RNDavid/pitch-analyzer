"""Turn a pose track into delivery events, per-frame measurements and checks.

Coordinates used:
  * image landmarks (pixels) for timing signals that the eye can verify
    (knee lift, foot landing, arm extension);
  * MediaPipe's 3D "world" landmarks (meters, hip-centred) for joint angles,
    stride and body movement, so the numbers depend less on where the
    camera stood. They are still estimates from a single camera.

Assumes the camera is roughly level (world "up" = -y).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import landmarks as L
from .checks import Guide, evaluate
from .pose import PoseTrack
from .smoothing import clean

UP = np.array([0.0, -1.0, 0.0])
NOSE_TO_ANKLE_FRACTION = 0.87  # nose-to-ankle distance ~ 87% of standing height
IN_PER_M = 39.3701

PHASES = ["Set", "Leg lift", "Stride", "Arm action", "Follow-through"]


@dataclass
class Events:
    lift_start: int
    peak_lift: int
    foot_strike: int
    release: int
    auto: dict = field(default_factory=dict)  # which events were auto-detected

    def as_dict(self):
        return {
            "lift_start": self.lift_start, "peak_lift": self.peak_lift,
            "foot_strike": self.foot_strike, "release": self.release,
        }

    def phase(self, t: int) -> str:
        if t < self.lift_start:
            return PHASES[0]
        if t < self.peak_lift:
            return PHASES[1]
        if t < self.foot_strike:
            return PHASES[2]
        if t < self.release:
            return PHASES[3]
        return PHASES[4]


@dataclass
class Analysis:
    track: PoseTrack
    sides: L.Sides
    events: Events
    img: np.ndarray            # (T,33,2) smoothed pixels
    world: np.ndarray          # (T,33,3) smoothed meters
    series: dict               # name -> (T,) per-frame values
    at_fs: dict                # values at foot strike
    at_release: dict           # values at release
    tempo: dict                # name -> {"frames": n, "seconds": s or None}
    checks: list               # list[CheckResult]
    camera_view: str           # "side", "behind", "front" or "angled"
    height_in: float
    seconds_per_frame: float | None
    timing_note: str
    handedness_auto: bool
    warnings: list


# ---------------------------------------------------------------- geometry

def _unit(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n == 0, 1, n)


def joint_angle(a, b, c):
    """Angle at b (degrees) between b->a and b->c. Works on (...,D) arrays."""
    u, v = a - b, c - b
    cos = (u * v).sum(-1) / (np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1) + 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def horizontal(v):
    return v - (v @ UP)[..., None] * UP


def line_angle_between(u, v):
    """Unsigned angle (0..90) between two undirected lines."""
    a = joint_angle(u, np.zeros_like(u), v)
    return np.minimum(a, 180 - a)


def classify_view(plate_dir: np.ndarray) -> str:
    """Where the camera stood, from the throwing direction in camera axes
    (x = across the picture, z = away from the lens)."""
    if abs(plate_dir[0]) >= 0.7:
        return "side"
    if plate_dir[2] >= 0.7:
        return "behind"
    if plate_dir[2] <= -0.7:
        return "front"
    return "angled"


# ---------------------------------------------------------------- events

def detect_handedness(img: np.ndarray) -> str:
    """The leg that lifts higher is the front leg; front leg left => right-hander."""
    base = img[: max(5, len(img) // 10)]
    rise = {}
    for side, (hip, knee) in {"L": (L.L_HIP, L.L_KNEE), "R": (L.R_HIP, L.R_KNEE)}.items():
        h = img[:, hip, 1] - img[:, knee, 1]  # knee closer to hip => bigger
        rise[side] = np.max(h) - np.median(base[:, hip, 1] - base[:, knee, 1])
    return "R" if rise["L"] > rise["R"] else "L"


def detect_events(img, world, sides: L.Sides, stature_px: float,
                  overrides: dict | None = None) -> Events:
    overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
    T = img.shape[0]
    s = sides

    # Leg lift: front knee rises toward the hip.
    knee_h = img[:, s.f_hip, 1] - img[:, s.f_knee, 1]
    base = np.median(knee_h[: max(5, T // 10)])
    peak = overrides.get("peak_lift", int(np.argmax(knee_h)))
    thresh = base + 0.15 * (knee_h[peak] - base)
    start = 0
    for t in range(peak, -1, -1):
        if knee_h[t] < thresh:
            start = t
            break
    start = overrides.get("lift_start", start)

    # Release: after the leg-lift peak, the throwing arm reaches near-full
    # extension with the hand above the shoulder; release is the last frame
    # of that first stretch, just before the arm whips down.
    elbow = joint_angle(world[:, s.t_shoulder], world[:, s.t_elbow], world[:, s.t_wrist])
    hand_above = img[:, s.t_shoulder, 1] - img[:, s.t_wrist, 1]
    extended = (elbow >= 115) & (hand_above > 0.02 * stature_px)
    release = None
    t = peak + 1
    while t < T:
        if extended[t]:
            end = t
            while end + 1 < T and (extended[end + 1] or (end + 2 < T and extended[end + 2])):
                end += 1
            if end - t >= 1:
                release = end
                break
            t = end + 1
        else:
            t += 1
    if release is None:  # fallback: fastest hand movement after the peak
        speed = np.r_[0, np.linalg.norm(np.diff(img[:, s.t_wrist], axis=0), axis=1)]
        release = peak + 1 + int(np.argmax(speed[peak + 1:]))
    release = overrides.get("release", release)

    # Foot strike: the front ankle comes down to its landing spot (its lowest
    # point in the picture between the leg-lift peak and release).
    ankle_y = img[:, s.f_ankle, 1]
    lo, hi = peak, max(peak + 1, release)
    land_y = np.max(ankle_y[lo:hi + 1])
    fs = hi
    for t in range(lo, hi + 1):
        if ankle_y[t] >= land_y - 0.02 * stature_px:
            fs = t
            break
    fs = overrides.get("foot_strike", fs)

    auto = {k: k not in overrides for k in ("lift_start", "peak_lift", "foot_strike", "release")}
    return Events(start, peak, fs, release, auto)


# ---------------------------------------------------------------- analysis

def analyze(track: PoseTrack, height_in: float, throws: str = "auto",
            capture_fps: float | None = None, slow_motion: bool = False,
            overrides: dict | None = None, guides: list[Guide] | None = None) -> Analysis:
    warnings = []
    img = clean(track.image[:, :, :2], sigma=1.0)
    world = clean(track.world, sigma=1.5)
    T = track.n_frames

    handedness_auto = throws not in ("R", "L")
    if handedness_auto:
        throws = detect_handedness(img)
    s = L.Sides(throws)

    # Body size, from the first frames (pitcher standing in the set).
    n_set = max(5, T // 15)
    ankle_mid_img = (img[:, L.L_ANKLE] + img[:, L.R_ANKLE]) / 2
    stature_px = np.median(np.linalg.norm(img[:n_set, L.NOSE] - ankle_mid_img[:n_set], axis=1)) / NOSE_TO_ANKLE_FRACTION
    ankle_mid_w = (world[:, L.L_ANKLE] + world[:, L.R_ANKLE]) / 2
    stature_w = np.median(np.linalg.norm(world[:n_set, L.NOSE] - ankle_mid_w[:n_set], axis=1)) / NOSE_TO_ANKLE_FRACTION
    to_in = (height_in / IN_PER_M) / stature_w * IN_PER_M  # model meters -> real inches

    ev = detect_events(img, world, s, stature_px, overrides)
    fs, rel = ev.foot_strike, ev.release
    if not (ev.lift_start <= ev.peak_lift < ev.foot_strike <= ev.release):
        warnings.append(
            f"Events out of order (lift {ev.lift_start}, peak {ev.peak_lift}, "
            f"foot strike {fs}, release {rel}); check the key frames and override."
        )

    # Direction to the plate: back ankle -> front ankle at foot strike, flattened.
    d = _unit(horizontal(world[fs, s.f_ankle] - world[fs, s.b_ankle]))
    glove_dir = _unit(np.cross(UP, d)) * (1 if throws == "R" else -1)
    camera_view = classify_view(d)
    if camera_view in ("behind", "front"):
        warnings.append(
            f"Filmed from {camera_view}: stride, knee and forward-tilt numbers are "
            "low-confidence from this angle. Film from the side for those."
        )

    hip_mid = (world[:, L.L_HIP] + world[:, L.R_HIP]) / 2
    sh_mid = (world[:, L.L_SHOULDER] + world[:, L.R_SHOULDER]) / 2
    trunk = sh_mid - hip_mid

    series = {}
    series["front_knee"] = 180 - joint_angle(world[:, s.f_hip], world[:, s.f_knee], world[:, s.f_ankle])
    series["back_knee"] = 180 - joint_angle(world[:, s.b_hip], world[:, s.b_knee], world[:, s.b_ankle])
    series["trunk_forward"] = np.degrees(np.arctan2(trunk @ d, trunk @ UP))
    series["trunk_side"] = np.degrees(np.arctan2(trunk @ glove_dir, trunk @ UP))
    hips_line = horizontal(world[:, s.t_hip] - world[:, s.g_hip])
    sh_line = horizontal(world[:, s.t_shoulder] - world[:, s.g_shoulder])
    series["separation"] = line_angle_between(hips_line, sh_line)
    series["shoulder_abd"] = joint_angle(world[:, s.t_elbow], world[:, s.t_shoulder], world[:, s.t_hip])
    series["elbow"] = joint_angle(world[:, s.t_shoulder], world[:, s.t_elbow], world[:, s.t_wrist])

    # Pelvis and head movement, measured against whichever foot is planted:
    # the back foot until foot strike, then the front foot (joined smoothly).
    def anchored(point):
        rel_back = point - world[:, s.b_ankle]
        rel_front = point - world[:, s.f_ankle]
        fwd = np.where(np.arange(T) < fs, rel_back @ d, rel_front @ d + (rel_back[fs] @ d - rel_front[fs] @ d))
        up = np.where(np.arange(T) < fs, rel_back @ UP, rel_front @ UP + (rel_back[fs] @ UP - rel_front[fs] @ UP))
        return fwd, up

    pelvis_fwd, _ = anchored(hip_mid)
    _, head_up = anchored(world[:, L.NOSE])
    ref = slice(0, max(1, min(ev.lift_start, n_set)))
    series["pelvis_forward_in"] = (pelvis_fwd - np.median(pelvis_fwd[ref])) * to_in
    series["head_height_in"] = (head_up - np.median(head_up[ref])) * to_in

    at_fs = {
        "stride_pct_height": float(np.linalg.norm(horizontal(world[fs, s.f_ankle] - world[fs, s.b_ankle])) / stature_w * 100),
        "front_knee": float(series["front_knee"][fs]),
        "separation": float(series["separation"][fs]),
        "shoulder_abd": float(series["shoulder_abd"][fs]),
        "front_foot_off_line": float(line_angle_between(
            horizontal(world[fs, s.f_toe] - world[fs, s.f_heel]), d)),
        "pelvis_forward_in": float(series["pelvis_forward_in"][fs]),
    }
    arm = world[rel, s.t_wrist] - world[rel, s.t_shoulder]
    arm_perp = arm - (arm @ d) * d
    at_release = {
        "trunk_forward": float(series["trunk_forward"][rel]),
        "trunk_side": float(series["trunk_side"][rel]),
        "front_knee": float(series["front_knee"][rel]),
        "front_knee_firming": float(series["front_knee"][fs] - series["front_knee"][rel]),
        "arm_slot": float(np.degrees(np.arctan2(abs(arm_perp @ glove_dir), arm_perp @ UP))),
        "head_drop_in": float(-series["head_height_in"][rel]),
    }

    # Timing. Slow-motion phone clips are saved at 30 fps but captured faster.
    if capture_fps:
        spf = 1.0 / capture_fps
        timing_note = f"Times assume {capture_fps:g} fps capture"
    elif slow_motion:
        spf = None
        timing_note = "Slow-motion clip: set --capture-fps for times in seconds"
        warnings.append(timing_note)
    else:
        spf = 1.0 / track.fps
        timing_note = f"Times at {track.fps:.0f} fps"

    def span(a, b):
        n = b - a
        return {"frames": int(n), "seconds": None if spf is None else round(n * spf, 3)}

    tempo = {
        "lift_to_peak": span(ev.lift_start, ev.peak_lift),
        "peak_to_foot_strike": span(ev.peak_lift, fs),
        "foot_strike_to_release": span(fs, rel),
        "lift_to_release": span(ev.lift_start, rel),
    }

    checks = evaluate(at_fs, at_release, guides, camera_view)

    return Analysis(track, s, ev, img, world, series, at_fs, at_release, tempo, checks,
                    camera_view, height_in, spf, timing_note, handedness_auto, warnings)
