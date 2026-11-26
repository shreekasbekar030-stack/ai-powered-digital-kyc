"""Image upload checks. Quality scoring uses the stored bytes after this sniff."""

import hashlib

from app.domain.errors import BadRequest, Unprocessable

MAX_BYTES = 8 * 1024 * 1024
OVD_TYPES = frozenset({"passport", "driving_licence", "voter_id", "aadhaar"})

_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"
_RIFF = b"RIFF"
_WEBP = b"WEBP"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sniff_image(data: bytes) -> str:
    """Return the media type, or raise. Magic bytes decide, not the filename."""
    if not data:
        raise BadRequest("The file is empty.")
    if len(data) > MAX_BYTES:
        raise BadRequest("The file is larger than 8 MB.")
    if data.startswith(_PNG):
        return "image/png"
    if data.startswith(_JPEG):
        return "image/jpeg"
    if len(data) >= 12 and data.startswith(_RIFF) and data[8:12] == _WEBP:
        return "image/webp"
    raise BadRequest("Upload a JPEG, PNG, or WebP image.")


def assert_slot_and_type(slot: str, declared_type: str) -> None:
    if slot not in {"pan", "ovd", "selfie", "liveness_secondary"}:
        raise BadRequest("The document slot is not valid.")
    if slot == "pan" and declared_type != "pan":
        raise Unprocessable("The document type does not match the slot.")
    if slot == "ovd" and declared_type not in OVD_TYPES:
        raise Unprocessable("The document type does not match the slot.")
    if slot in {"selfie", "liveness_secondary"} and declared_type != slot:
        raise Unprocessable("The document type does not match the slot.")
