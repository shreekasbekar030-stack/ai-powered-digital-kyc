"""Two-frame demo liveness. This is not certified presentation-attack detection."""

import io

from app.pipeline.biometrics import same_frame
from app.ports.biometrics import LivenessResult


class TwoFrameLiveness:
    """Pass when the face center moves left by at least the configured fraction of the width."""

    def __init__(self, delta: float = 0.04, detector=None) -> None:
        self.delta = delta
        self.detector = detector or detect_face_center

    def assess(self, straight: bytes, turned: bytes) -> LivenessResult:
        if same_frame(straight, turned):
            return LivenessResult("inconclusive", "identical_frames")
        try:
            first = self.detector(straight)
            second = self.detector(turned)
        except Exception:
            return LivenessResult("inconclusive", "unreadable")
        if first is None or second is None:
            return LivenessResult("inconclusive", "face_missing")
        if first[0] - second[0] >= self.delta:
            return LivenessResult("pass", "pose_moved")
        return LivenessResult("fail", "pose_unchanged")


def detect_face_center(image: bytes) -> tuple[float, float] | None:
    """Return the largest face center as fractions of width and height."""
    import cv2
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(image)) as opened:
        rgb = opened.convert("RGB")
    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if cascade.empty():
        return None
    found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4)
    if len(found) == 0:
        return None
    x_pos, y_pos, width, height = max(found, key=lambda item: int(item[2]) * int(item[3]))
    image_height, image_width = gray.shape[:2]
    return ((float(x_pos) + float(width) / 2) / image_width, (float(y_pos) + float(height) / 2) / image_height)
