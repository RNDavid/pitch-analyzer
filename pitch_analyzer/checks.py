"""Checkpoints shown at foot strike and at release.

The guide ranges are rough starting points, not verdicts: they come from
adult motion-capture studies and vary with age, build and style, and these
measurements come from a single phone camera. A coach should edit them;
pass a JSON file with --guides to override any of them, e.g.

    {"stride_pct_height": {"low": 70, "high": 85}, "arm_slot": {"show": false}}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Guide:
    key: str
    moment: str          # "fs" (foot strike) or "release"
    label: str
    unit: str
    low: float | None = None
    high: float | None = None
    show: bool = True
    decimals: int = 0
    # Camera angle this measurement needs: "side" (it happens across the
    # picture when filmed from the side), "behind" (filmed from behind or in
    # front), or "any". From the wrong angle the movement is mostly toward or
    # away from the lens, which a single camera estimates poorly.
    best_view: str = "any"


DEFAULT_GUIDES: list[Guide] = [
    Guide("stride_pct_height", "fs", "Stride length", "% ht", 75, 90, best_view="side"),
    Guide("front_knee", "fs", "Front knee bend", "°", 35, 55, best_view="side"),
    Guide("separation", "fs", "Hip-shoulder separation", "°", 20, 50),
    Guide("shoulder_abd", "fs", "Elbow height (arm vs trunk)", "°", 80, 100, best_view="behind"),
    Guide("front_foot_off_line", "fs", "Front foot vs target line", "°", 0, 20, best_view="side"),
    Guide("pelvis_forward_in", "fs", "Pelvis moved toward plate", "in", decimals=1, best_view="side"),
    Guide("trunk_forward", "release", "Forward trunk tilt", "°", 25, 45, best_view="side"),
    Guide("trunk_side", "release", "Side tilt to glove side", "°", best_view="behind"),
    Guide("front_knee_firming", "release", "Front knee straightened", "°", 0, None, best_view="side"),
    Guide("arm_slot", "release", "Arm angle from vertical", "°", best_view="behind"),
    Guide("head_drop_in", "release", "Head drop since set", "in", decimals=1),
]


@dataclass(frozen=True)
class CheckResult:
    guide: Guide
    value: float | None
    low_confidence: bool = False  # filmed from an angle this measurement handles poorly

    @property
    def status(self) -> str:
        """'ok', 'outside', or 'info' (no range)."""
        g = self.guide
        if self.value is None or (g.low is None and g.high is None):
            return "info"
        if g.low is not None and self.value < g.low:
            return "outside"
        if g.high is not None and self.value > g.high:
            return "outside"
        return "ok"

    def value_text(self) -> str:
        if self.value is None:
            return "–"
        unit = self.guide.unit
        sep = "" if unit in ("°",) else " "
        return f"{self.value:.{self.guide.decimals}f}{sep}{unit}"

    def range_text(self) -> str:
        g = self.guide
        if g.low is None and g.high is None:
            return ""
        if g.high is None:
            return f"≥ {g.low:g}"
        if g.low is None:
            return f"≤ {g.high:g}"
        return f"{g.low:g}–{g.high:g}"


def load_guides(path: Path | None) -> list[Guide]:
    if path is None:
        return list(DEFAULT_GUIDES)
    overrides = json.loads(Path(path).read_text())
    guides = []
    for g in DEFAULT_GUIDES:
        o = overrides.get(g.key, {})
        unknown = set(o) - {"low", "high", "show", "label", "best_view"}
        if unknown:
            raise ValueError(f"Unknown setting(s) for {g.key}: {sorted(unknown)}")
        guides.append(replace(g, **o))
    extra = set(overrides) - {g.key for g in DEFAULT_GUIDES}
    if extra:
        raise ValueError(f"Unknown check(s) in {path}: {sorted(extra)}")
    return guides


def poor_angle(best_view: str, camera_view: str) -> bool:
    if best_view == "side":
        return camera_view in ("behind", "front")
    if best_view == "behind":
        return camera_view == "side"
    return False


def evaluate(at_fs: dict, at_release: dict, guides: list[Guide] | None = None,
             camera_view: str = "angled") -> list[CheckResult]:
    guides = guides if guides is not None else DEFAULT_GUIDES
    out = []
    for g in guides:
        if not g.show:
            continue
        values = at_fs if g.moment == "fs" else at_release
        out.append(CheckResult(g, values.get(g.key), poor_angle(g.best_view, camera_view)))
    return out
