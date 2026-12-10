"""Run MediaPipe Pose Landmarker over every frame of a video.

Produces two landmark sets per frame:
  image  (T, 33, 3): x, y in pixels, plus visibility 0..1
  world  (T, 33, 3): x, y, z in meters, centred on the hips (MediaPipe's
                     3D estimate; y points down, z away from the camera)
Frames where no body is found are NaN.
"""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task"
)
DEFAULT_MODEL = Path(
    os.environ.get(
        "PITCH_ANALYZER_MODEL",
        Path(__file__).resolve().parent.parent / "models" / "pose_landmarker_heavy.task",
    )
)


@dataclass
class PoseTrack:
    image: np.ndarray  # (T, 33, 3) px x, px y, visibility
    world: np.ndarray  # (T, 33, 3) meters
    fps: float
    width: int
    height: int

    @property
    def n_frames(self) -> int:
        return self.image.shape[0]

    def save(self, path: Path) -> None:
        np.savez_compressed(
            path, image=self.image, world=self.world,
            meta=np.array([self.fps, self.width, self.height]),
        )

    @classmethod
    def load(cls, path: Path) -> "PoseTrack":
        d = np.load(path)
        fps, w, h = d["meta"]
        return cls(d["image"], d["world"], float(fps), int(w), int(h))


def ensure_model(path: Path = DEFAULT_MODEL) -> Path:
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading pose model to {path} ...")
        urllib.request.urlretrieve(MODEL_URL, path)
    return path


@dataclass
class VideoInfo:
    fps: float
    frames: int      # as reported by the file; may be off by a few
    width: int       # after the phone's rotation is applied
    height: int

    @property
    def duration(self) -> float:
        return self.frames / self.fps if self.fps else 0.0


def _open(video_path: Path) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    return cap


def video_info(video_path: Path) -> VideoInfo:
    cap = _open(video_path)
    try:
        ok, frame = cap.read()
        if not ok:
            raise RuntimeError(f"No frames in video: {video_path}")
        h, w = frame.shape[:2]
        return VideoInfo(cap.get(cv2.CAP_PROP_FPS) or 30.0,
                         int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), w, h)
    finally:
        cap.release()


def iter_frames(video_path: Path):
    """Yield frames (BGR) one at a time, with the phone's rotation applied,
    so long or high-resolution clips don't have to fit in memory."""
    cap = _open(video_path)
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield frame
    finally:
        cap.release()


def track_pose(frames, fps: float, total: int | None = None, progress=None,
               model_path: Path = DEFAULT_MODEL) -> PoseTrack:
    """Track the body in every frame. `frames` can be any iterable of BGR
    frames; `progress(done, total)` is called as frames are processed."""
    from mediapipe import Image, ImageFormat
    from mediapipe.tasks.python import BaseOptions, vision

    model_path = ensure_model(model_path)
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    image_rows, world_rows = [], []
    h = w = 0
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for i, frame in enumerate(frames):
            h, w = frame.shape[:2]
            img_row = np.full((33, 3), np.nan)
            world_row = np.full((33, 3), np.nan)
            image_rows.append(img_row)
            world_rows.append(world_row)
            if progress and i % 5 == 0:
                progress(i, total)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = landmarker.detect_for_video(
                Image(image_format=ImageFormat.SRGB, data=rgb),
                int(round(i * 1000.0 / fps)),
            )
            if not result.pose_landmarks:
                continue
            for j, lm in enumerate(result.pose_landmarks[0]):
                img_row[j] = (lm.x * w, lm.y * h, lm.visibility or 0.0)
            for j, lm in enumerate(result.pose_world_landmarks[0]):
                world_row[j] = (lm.x, lm.y, lm.z)
    if not image_rows:
        raise RuntimeError("The video has no frames")
    image, world = np.stack(image_rows), np.stack(world_rows)
    if np.isnan(image[:, 0, 0]).mean() > 0.5:
        raise RuntimeError("No pitcher found in most of the video. Is the whole body in frame?")
    return PoseTrack(image, world, fps, w, h)
