"""PAN formatting. Letters and digits are not substituted for each other."""

import re

_PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def normalize_pan(value: str) -> str:
    """Uppercase and remove spaces or hyphens. An O in the number is left as O."""
    return re.sub(r"[\s-]", "", value).upper()


def pan_is_valid(value: str) -> bool:
    return _PAN.fullmatch(normalize_pan(value)) is not None
