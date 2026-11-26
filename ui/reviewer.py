"""Reviewer page. Scores cannot be edited. Disagreement is an override decision."""

from typing import Any

import streamlit as st

from ui.api_client import ApiClient, ApiError
from ui.applicant import BANNER

SLOTS = ["pan", "ovd", "selfie", "liveness_secondary"]
SEVERITY_ORDER = {"high": 0, "normal": 1, "info": 2}


def render() -> None:
    st.title("Review sample cases")
    st.info(BANNER)
    st.caption("There is no control that changes a score.")
    client = ApiClient()
    key = st.text_input("Reviewer key", type="password", key="reviewer_key_input")
    if st.button("Use this key"):
        st.session_state.reviewer_key = key.strip()
        st.session_state.pop("review_case_id", None)
    reviewer_key = st.session_state.get("reviewer_key", "")
    if not reviewer_key:
        st.info("Enter the reviewer key from REVIEWER_API_KEY.")
        return

    try:
        _counts(client.review_counts(reviewer_key))
        queued = client.review_queue(reviewer_key)["cases"]
    except ApiError as exc:
        st.error(exc.message)
        return

    if not queued:
        st.write("The queue is empty.")
    else:
        st.subheader("Queue")
        st.dataframe(
            [
                {
                    "reference": item["reference_code"],
                    "waiting_since": item["waiting_since"],
                    "high_severity": ", ".join(item["high_severity_codes"]),
                }
                for item in queued
            ],
            hide_index=True,
        )
        labels = {item["reference_code"]: item["id"] for item in queued}
        selected = st.selectbox("Open a case", list(labels))
        if st.button("Open case"):
            st.session_state.review_case_id = labels[selected]

    case_id = st.session_state.get("review_case_id")
    if not case_id:
        return
    try:
        case = client.review_case(case_id, reviewer_key)
    except ApiError as exc:
        st.error(exc.message)
        return
    _case(client, reviewer_key, case)


def _counts(counts: dict[str, Any]) -> None:
    st.subheader("Counts")
    by_status = counts["by_status"]
    columns = st.columns(4)
    for column, status in zip(columns, ("in_review", "approved", "declined", "recapture_required")):
        column.metric(status, by_status.get(status, 0))
    share = counts["route_approve_share"]
    override = counts.get("override_share", 0.0)
    median = counts.get("median_run_seconds")
    median_text = "n/a" if median is None else f"{median:.1f}s"
    st.caption(
        f"Completed runs routed to approve: {share:.0%}. "
        f"Reviewer approvals that override a check: {override:.0%}. "
        f"Median completed run: {median_text}."
    )
    recapture = counts.get("recapture_by_slot") or {}
    if recapture:
        named = ", ".join(f"{slot} {count}" for slot, count in sorted(recapture.items()))
        st.caption(f"Recapture checks by slot: {named}.")


def _case(client: ApiClient, key: str, case: dict[str, Any]) -> None:
    st.subheader(f"{case['reference_code']} · {case['status']}")
    st.write("Images")
    images = st.columns(2)
    for index, document in enumerate(case["documents"]):
        with images[index % 2]:
            st.caption(f"{document['slot']} · {document['declared_type']}")
            try:
                images[index % 2].image(
                    client.review_document(case["id"], document["document_id"], key),
                    use_container_width=True,
                )
            except ApiError as exc:
                st.warning(exc.message)

    confirmed, extracted = st.columns(2)
    with confirmed:
        st.write("Confirmed fields")
        st.json(case.get("confirmed_profile") or {})
    with extracted:
        st.write("Original extraction")
        st.json(
            {
                document["slot"]: document["extraction"]
                for document in case["documents"]
                if document["extraction"]
            }
        )

    st.write("Reasons")
    reasons = [item for item in case["checks"] if item["outcome"] in {"fail", "unavailable", "recapture"}]
    reasons.sort(key=lambda item: SEVERITY_ORDER.get(item["severity"], 9))
    if not reasons:
        st.caption("No failing check on the latest run.")
    for reason in reasons:
        st.write(f"{reason['code']} ({reason['severity']})")

    _actions(client, key, case)
    st.write("Timeline")
    for event in case["timeline"]:
        st.write(f"{event['actor_type']} · {event['event_type']} · {event['created_at']}")
    _copilot(client, key, case)

    if st.button("Delete this sample case"):
        try:
            client.delete_application(case["id"], key)
        except ApiError as exc:
            st.error(exc.message)
            return
        st.session_state.pop("review_case_id", None)
        st.rerun()


def _actions(client: ApiClient, key: str, case: dict[str, Any]) -> None:
    status = case["status"]
    high = any(item["severity"] == "high" for item in case["checks"])
    note = st.text_area("Note", key=f"note-{case['id']}")
    slots = st.multiselect("Documents to replace", SLOTS, key=f"slots-{case['id']}")
    cleaned = note.strip()
    approve, recapture, decline = st.columns(3)
    with approve:
        if st.button(
            "Approve",
            disabled=status != "in_review" or (high and not cleaned),
            key=f"approve-{case['id']}",
        ):
            _act(client, key, case["id"], "approve", cleaned, [])
    with recapture:
        if st.button(
            "Request recapture",
            disabled=status != "in_review" or not cleaned or not slots,
            key=f"recapture-{case['id']}",
        ):
            _act(client, key, case["id"], "recapture", cleaned, slots)
    with decline:
        if st.button(
            "Decline",
            disabled=status not in {"in_review", "verification_unavailable"} or not cleaned,
            key=f"decline-{case['id']}",
        ):
            _act(client, key, case["id"], "decline", cleaned, [])


def _copilot(client: ApiClient, key: str, case: dict[str, Any]) -> None:
    st.divider()
    st.subheader("Policy copilot")
    st.caption("Answers come from the project notes. This box cannot approve, decline, or recapture.")
    question = st.text_input("Question", key=f"copilot-question-{case['id']}")
    if st.button("Ask", key=f"copilot-ask-{case['id']}"):
        try:
            st.session_state[f"copilot-result-{case['id']}"] = client.ask_copilot(case["id"], key, question)
        except ApiError as exc:
            st.error(exc.message)
            return
    result = st.session_state.get(f"copilot-result-{case['id']}")
    if not result:
        return
    st.write(result["answer"])
    for citation in result.get("citations") or []:
        st.caption(f"{citation['file']} — {citation['heading']}")


def _act(client: ApiClient, key: str, application_id: str, action: str, note: str, slots: list[str]) -> None:
    try:
        client.review_action(application_id, key, action, note, slots)
    except ApiError as exc:
        st.error(exc.message)
        return
    st.rerun()
