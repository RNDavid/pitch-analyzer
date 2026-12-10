"""Command line: pitch-analyzer VIDEO --height 5ft6 [options]"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

from .analysis import analyze
from .checks import load_guides
from .pose import PoseTrack, read_frames, track_pose


def parse_height(s: str) -> float:
    """Height in inches from '66', '66in', '5ft6', "5'6", '5-6' or '168cm'."""
    s = s.strip().lower().replace('"', "").replace(" ", "")
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)cm", s):
        return float(m.group(1)) / 2.54
    if m := re.fullmatch(r"(\d)(?:ft|'|-)(\d{1,2}(?:\.\d+)?)?(?:in)?", s):
        return int(m.group(1)) * 12 + float(m.group(2) or 0)
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)(?:in)?", s):
        return float(m.group(1))
    raise argparse.ArgumentTypeError(f"Can't read height '{s}'. Try 66, 5ft6, 5-6 or 168cm.")


def is_iphone_slow_motion(path: Path) -> bool:
    """iPhone slow-motion exports carry this QuickTime tag."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return False
    tags = json.loads(out).get("format", {}).get("tags", {})
    return str(tags.get("com.apple.quicktime.full-frame-rate-playback-intent")) == "0"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pitch-analyzer",
        description="Break down one pitching delivery from a phone video.",
    )
    p.add_argument("video", type=Path, help="video file with one pitch")
    p.add_argument("--height", type=parse_height, required=True,
                   help="pitcher's height, e.g. 66, 5ft6, 5-6 or 168cm")
    p.add_argument("--throws", choices=["R", "L", "auto"], default="auto",
                   help="throwing hand (default: detect from which leg lifts)")
    p.add_argument("--capture-fps", type=float, default=None,
                   help="for slow-motion clips: the capture rate (e.g. 120 or 240) so tempo is in seconds")
    p.add_argument("--out", type=Path, default=Path("out"), help="output folder (default: out)")
    p.add_argument("--speed", type=float, default=None,
                   help="playback speed of the output video (default 0.5, or 1.0 for slow-motion clips)")
    p.add_argument("--freeze", type=float, default=1.0,
                   help="seconds to hold on foot strike and release (0 to turn off)")
    p.add_argument("--guides", type=Path, default=None, help="JSON file overriding the check ranges")
    for name in ("lift-start", "peak-lift", "foot-strike", "release"):
        p.add_argument(f"--{name}", type=int, default=None, metavar="FRAME",
                       help=f"set the {name.replace('-', ' ')} frame by hand (see the key frames image)")
    p.add_argument("--no-video", action="store_true", help="skip the video; write numbers and key frames only")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.video.exists():
        print(f"No such file: {args.video}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.video.stem
    cache = args.out / f"{stem}_pose.npz"

    print(f"Reading {args.video} ...")
    frames, fps = read_frames(args.video)
    if cache.exists():
        track = PoseTrack.load(cache)
        if track.n_frames != len(frames):
            track = None
    else:
        track = None
    if track is None:
        print(f"Tracking the body in {len(frames)} frames (this takes a little while) ...")
        track = track_pose(frames, fps)
        track.save(cache)

    slow_mo = is_iphone_slow_motion(args.video)
    speed = args.speed if args.speed is not None else (1.0 if slow_mo else 0.5)
    overrides = {
        "lift_start": args.lift_start, "peak_lift": args.peak_lift,
        "foot_strike": args.foot_strike, "release": args.release,
    }
    a = analyze(track, args.height, args.throws, args.capture_fps, slow_mo, overrides,
                load_guides(args.guides))

    ev = a.events.as_dict()
    print(f"Throws: {a.sides.throws}{' (detected)' if a.handedness_auto else ''}   "
          f"Camera: {a.camera_view}   Slow motion: {'yes' if slow_mo else 'no'}")
    print("Key frames: " + ", ".join(
        f"{k.replace('_', ' ')} {v}{'' if a.events.auto[k] else ' (set by hand)'}" for k, v in ev.items()))
    for w in a.warnings:
        print(f"Note: {w}")

    summary = {
        "video": str(args.video),
        "height_in": round(args.height, 1),
        "throws": a.sides.throws,
        "camera_view": a.camera_view,
        "slow_motion": slow_mo,
        "capture_fps": args.capture_fps,
        "events": ev,
        "at_foot_strike": {k: round(v, 1) for k, v in a.at_fs.items()},
        "at_release": {k: round(v, 1) for k, v in a.at_release.items()},
        "tempo": a.tempo,
        "checks": [
            {"key": r.guide.key, "label": r.guide.label, "moment": r.guide.moment,
             "value": None if r.value is None else round(r.value, 1), "unit": r.guide.unit,
             "guide": r.range_text(), "status": r.status, "low_confidence_for_angle": r.low_confidence}
            for r in a.checks
        ],
        "notes": a.warnings,
    }
    (args.out / f"{stem}_metrics.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))

    with open(args.out / f"{stem}_frames.csv", "w", newline="") as f:
        cols = list(a.series)
        wr = csv.writer(f)
        wr.writerow(["frame", "phase"] + cols)
        for t in range(track.n_frames):
            wr.writerow([t, a.events.phase(t)] + [f"{a.series[c][t]:.2f}" for c in cols])

    from .render import render_key_frames, render_video

    render_key_frames(frames, a, args.out / f"{stem}_key_frames.jpg")
    if not args.no_video:
        print("Rendering the breakdown video ...")
        render_video(frames, a, args.out / f"{stem}_breakdown.mp4", speed=speed, freeze_s=args.freeze)
    print(f"Done. Files are in {args.out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
