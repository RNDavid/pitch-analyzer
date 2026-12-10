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


def read_frames(video_path: Path) -> tuple[list[np.ndarray], float]:
    """Read all frames (BGR), with the phone's rotation already applied."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    if not frames:
        raise RuntimeError(f"No frames in video: {video_path}")
    return frames, fps


def track_pose(frames: list[np.ndarray], fps: float, model_path: Path = DEFAULT_MODEL) -> PoseTrack:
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
    h, w = frames[0].shape[:2]
    T = len(frames)
    image = np.full((T, 33, 3), np.nan)
    world = np.full((T, 33, 3), np.nan)
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for i, frame in enumerate(frames):
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = landmarker.detect_for_video(
                Image(image_format=ImageFormat.SRGB, data=rgb),
                int(round(i * 1000.0 / fps)),
            )
            if not result.pose_landmarks:
                continue
            for j, lm in enumerate(result.pose_landmarks[0]):
                image[i, j] = (lm.x * w, lm.y * h, lm.visibility or 0.0)
            for j, lm in enumerate(result.pose_world_landmarks[0]):
                world[i, j] = (lm.x, lm.y, lm.z)
    return PoseTrack(image, world, fps, w, h)
