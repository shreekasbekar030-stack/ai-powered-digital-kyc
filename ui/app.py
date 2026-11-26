"""Multipage entry for the applicant and the reviewer."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.applicant import render as render_applicant  # noqa: E402
from ui.reviewer import render as render_reviewer  # noqa: E402

st.set_page_config(page_title="Sample KYC", layout="centered")
navigation = st.navigation(
    [
        st.Page(render_applicant, title="Applicant", url_path="applicant", default=True),
        st.Page(render_reviewer, title="Reviewer", url_path="reviewer"),
    ]
)
navigation.run()
