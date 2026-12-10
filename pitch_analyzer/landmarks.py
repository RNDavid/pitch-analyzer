"""MediaPipe Pose landmark indices, and the pitcher's throwing/glove sides."""

from __future__ import annotations

from dataclasses import dataclass

NOSE = 0
L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28
L_HEEL, R_HEEL = 29, 30
L_TOE, R_TOE = 31, 32

# Lines drawn for the skeleton overlay.
BONES = [
    (L_SHOULDER, R_SHOULDER), (L_HIP, R_HIP),
    (L_SHOULDER, L_HIP), (R_SHOULDER, R_HIP),
    (L_SHOULDER, L_ELBOW), (L_ELBOW, L_WRIST),
    (R_SHOULDER, R_ELBOW), (R_ELBOW, R_WRIST),
    (L_HIP, L_KNEE), (L_KNEE, L_ANKLE), (L_ANKLE, L_HEEL), (L_HEEL, L_TOE), (L_ANKLE, L_TOE),
    (R_HIP, R_KNEE), (R_KNEE, R_ANKLE), (R_ANKLE, R_HEEL), (R_HEEL, R_TOE), (R_ANKLE, R_TOE),
]


@dataclass(frozen=True)
class Sides:
    """Landmark indices by role. A right-hander throws with the right arm and
    strides with the left (front) leg; a left-hander is the mirror image."""

    throws: str  # "R" or "L"

    def _pick(self, right: int, left: int, throwing_side: bool) -> int:
        if (self.throws == "R") == throwing_side:
            return right
        return left

    # Throwing arm
    @property
    def t_shoulder(self): return self._pick(R_SHOULDER, L_SHOULDER, True)
    @property
    def t_elbow(self): return self._pick(R_ELBOW, L_ELBOW, True)
    @property
    def t_wrist(self): return self._pick(R_WRIST, L_WRIST, True)
    @property
    def t_hip(self): return self._pick(R_HIP, L_HIP, True)

    # Glove arm
    @property
    def g_shoulder(self): return self._pick(R_SHOULDER, L_SHOULDER, False)
    @property
    def g_hip(self): return self._pick(R_HIP, L_HIP, False)

    # Front (stride) leg = glove side; back (drive) leg = throwing side
    @property
    def f_hip(self): return self.g_hip
    @property
    def f_knee(self): return self._pick(R_KNEE, L_KNEE, False)
    @property
    def f_ankle(self): return self._pick(R_ANKLE, L_ANKLE, False)
    @property
    def f_heel(self): return self._pick(R_HEEL, L_HEEL, False)
    @property
    def f_toe(self): return self._pick(R_TOE, L_TOE, False)
    @property
    def b_hip(self): return self.t_hip
    @property
    def b_knee(self): return self._pick(R_KNEE, L_KNEE, True)
    @property
    def b_ankle(self): return self._pick(R_ANKLE, L_ANKLE, True)

    def is_throwing_side(self, idx: int) -> bool:
        right = idx in (R_SHOULDER, R_ELBOW, R_WRIST, R_HIP, R_KNEE, R_ANKLE, R_HEEL, R_TOE)
        left = idx in (L_SHOULDER, L_ELBOW, L_WRIST, L_HIP, L_KNEE, L_ANKLE, L_HEEL, L_TOE)
        return (right and self.throws == "R") or (left and self.throws == "L")
