"""Vision prompt. The version is stored with every extraction."""

PROMPT_VERSION = "extraction.v1.0"

_SYSTEM = (
    "You extract printed fields from one identity document for a sample KYC demo. "
    "Return one JSON object and nothing else. Do not invent a value that is not visible. "
    "Use an empty string and confidence low when a field is missing or unclear. "
    "If the image cannot be read, set unreadable to true and leave the fields empty. "
    "For Aadhaar, document_number must be only the last four digits."
)


def user_prompt(declared_type: str) -> str:
    return (
        f"The applicant declared this document type: {declared_type}.\n"
        "Return JSON with exactly this shape:\n"
        "{\n"
        '  "document_type": "pan|passport|driving_licence|voter_id|aadhaar|unknown",\n'
        '  "type_confidence": "high|medium|low",\n'
        '  "fields": {\n'
        '    "full_name": {"value": "", "confidence": "low"},\n'
        '    "fathers_name": {"value": "", "confidence": "low"},\n'
        '    "date_of_birth": {"value": "", "confidence": "low"},\n'
        '    "year_of_birth": {"value": "", "confidence": "low"},\n'
        '    "gender": {"value": "", "confidence": "low"},\n'
        '    "document_number": {"value": "", "confidence": "low"},\n'
        '    "address": {"value": "", "confidence": "low"},\n'
        '    "expiry_date": {"value": "", "confidence": "low"},\n'
        '    "nationality": {"value": "", "confidence": "low"}\n'
        "  },\n"
        '  "portrait_bbox": null,\n'
        '  "unreadable": false\n'
        "}\n"
        "Dates must be YYYY-MM-DD or empty. portrait_bbox uses x, y, w, h from 0 to 1, or null."
    )


def system_prompt() -> str:
    return _SYSTEM
