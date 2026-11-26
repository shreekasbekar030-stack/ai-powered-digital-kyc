"""Liveness movement and the vision face cap. These tests do not use Postgres."""

from app.adapters.two_frame_liveness import TwoFrameLiveness
from app.adapters.vision_face_fallback import VisionFaceFallback
from app.pipeline.biometrics import band_for_score
from app.ports.biometrics import FaceMatch, LivenessResult


def test_local_score_bands() -> None:
    assert band_for_score(0.90, 0.85, 0.60) == "strong"
    assert band_for_score(0.85, 0.85, 0.60) == "strong"
    assert band_for_score(0.70, 0.85, 0.60) == "uncertain"
    assert band_for_score(0.50, 0.85, 0.60) == "weak"


def test_vision_fallback_cannot_stay_strong() -> None:
    def faulty(_selfie: bytes, _portrait: bytes) -> FaceMatch:
        return FaceMatch(0.95, "strong", "faulty", "v1")

    capped = VisionFaceFallback(inner=faulty).match(b"selfie", b"portrait")
    assert capped.band == "uncertain"
    assert capped.matcher_id == "vision_fallback"


def test_identical_frames_are_inconclusive_and_a_left_turn_passes() -> None:
    same = TwoFrameLiveness(delta=0.04, detector=lambda _image: (0.5, 0.5))
    assert same.assess(b"frame", b"frame") == LivenessResult("inconclusive", "identical_frames")

    def centers(image: bytes) -> tuple[float, float]:
        return (0.20, 0.40) if image == b"turned" else (0.50, 0.40)

    moved = TwoFrameLiveness(delta=0.04, detector=centers)
    assert moved.assess(b"straight", b"turned").outcome == "pass"

    still = TwoFrameLiveness(delta=0.04, detector=lambda _image: (0.50, 0.40))
    assert still.assess(b"straight", b"turned").outcome == "fail"
