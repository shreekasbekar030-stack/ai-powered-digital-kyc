"""State machine for the case shell."""

import pytest

from app.domain.errors import InvalidState
from app.domain.states import next_status


def test_draft_can_accept_consent() -> None:
    assert next_status("draft", "consent") == "collecting"


def test_submit_from_draft_is_illegal() -> None:
    with pytest.raises(InvalidState):
        next_status("draft", "submit")


def test_upload_onto_declined_is_illegal() -> None:
    with pytest.raises(InvalidState):
        next_status("declined", "upload")
