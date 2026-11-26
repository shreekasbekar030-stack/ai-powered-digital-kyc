"""Applicant page: collect documents, confirm fields, and submit for review."""

import time
from pathlib import Path
from typing import Any

import streamlit as st

from ui.api_client import ApiClient, ApiError

BANNER = "This is sample KYC. It does not open a bank account."
CONSENT_PATH = Path(__file__).resolve().parent / "copy" / "consent_v1.md"
OVD_LABELS = {
    "Passport": "passport",
    "Driving licence": "driving_licence",
    "Voter ID": "voter_id",
    "Aadhaar": "aadhaar",
}
OVD_BY_VALUE = {value: label for label, value in OVD_LABELS.items()}
REASON_TEXT = {
    "liveness_missing": "Liveness has not been captured.",
    "liveness_failed": "The head turn was not detected.",
    "identical_frames": "The two frames are the same image.",
    "face_missing": "A face was not found in one of the frames.",
    "pose_unchanged": "The face did not turn.",
    "face_match_missing": "The portrait has not been matched to a selfie.",
    "portrait_not_located": "The portrait on the identity document was not located.",
    "face_weak": "The selfie does not match the portrait closely enough.",
    "face_uncertain": "The face comparison is not strong enough to approve.",
    "face_inconclusive": "The face comparison could not be completed.",
    "too_small": "An image is too small. Upload a larger photo.",
    "blurry": "An image is blurry. Upload a sharper photo.",
    "unreadable": "An image could not be read. Upload it again.",
    "pan_mismatch": "The PAN does not match the sample registry.",
    "pan_format_invalid": "The PAN format is not valid.",
    "document_type_mismatch": "The document type does not match the image.",
    "document_expired": "The document is expired.",
    "name_below_floor": "The names on the documents do not agree.",
    "name_review": "The names need a person to compare them.",
    "name_not_read": "A name could not be read from the document.",
    "age_out_of_scope": "The date of birth is outside the age range for this account.",
    "dob_in_future": "The date of birth is in the future.",
    "low_confidence_unchanged": "A low-confidence field was left unchanged.",
    "address_incomplete": "The address is incomplete.",
    "quality_unavailable": "Image quality could not be scored.",
    "auto_approve_disabled": "This sample does not auto-approve.",
}


def render() -> None:
    st.title("Open a savings account")
    st.info(BANNER)
    client = ApiClient()

    if "access_token" not in st.session_state:
        st.write("Start a sample application. The access token stays in this browser session.")
        if st.button("Open a savings account", type="primary"):
            _create(client)
        return

    try:
        application = client.get_application(st.session_state.application_id, st.session_state.access_token)
    except ApiError as exc:
        st.error(exc.message)
        return

    st.subheader(application["reference_code"])
    _status_panel(application)

    if application["status"] == "draft":
        _consent(client)
        return

    if application["status"] in {"collecting", "recapture_required"}:
        _uploads(client)
        _biometrics(client)
    else:
        st.caption("Documents stay locked once the case has been submitted.")

    _file_list(application.get("current_documents", []))
    if application["status"] in {"collecting", "recapture_required"}:
        _confirmation(client, application)
    if application["status"] in {"collecting", "verification_unavailable"}:
        slots = {item["slot"] for item in application.get("current_documents") or []}
        ready = application.get("confirmed_profile") and {"pan", "ovd", "selfie", "liveness_secondary"} <= slots
        if st.button("Submit for verification", type="primary", disabled=not ready):
            _submit(client)


def _create(client: ApiClient) -> None:
    try:
        created = client.create_application()
    except ApiError as exc:
        st.error(exc.message)
        return
    st.session_state.application_id = created["id"]
    st.session_state.access_token = created["access_token"]
    st.session_state.reference_code = created["reference_code"]
    st.rerun()


def _consent(client: ApiClient) -> None:
    st.markdown(CONSENT_PATH.read_text(encoding="utf-8"))
    accepted = st.checkbox("I accept this consent notice")
    if st.button("Continue", disabled=not accepted):
        try:
            client.accept_consent(st.session_state.application_id, st.session_state.access_token)
        except ApiError as exc:
            st.error(exc.message)
            return
        st.rerun()


def _uploads(client: ApiClient) -> None:
    pan = st.file_uploader("PAN card", type=["png", "jpg", "jpeg", "webp"], key="pan_file")
    if pan is not None and st.button("Store PAN"):
        _store(client, "pan", "pan", pan)

    label = st.selectbox("Identity document", list(OVD_LABELS))
    ovd = st.file_uploader("Identity document image", type=["png", "jpg", "jpeg", "webp"], key="ovd_file")
    if ovd is not None and st.button("Store identity document"):
        _store(client, "ovd", OVD_LABELS[label], ovd)


def _biometrics(client: ApiClient) -> None:
    st.subheader("Liveness")
    st.caption("This is a demo liveness check, not a certified biometric product.")
    straight = st.camera_input("Look straight at the camera")
    if straight is not None and st.button("Store straight selfie"):
        _store(client, "selfie", "selfie", straight)
    st.write("Turn slightly to your left.")
    turned = st.camera_input("Second frame after the turn")
    if turned is not None and st.button("Store the turn"):
        _store(client, "liveness_secondary", "liveness_secondary", turned)
    with st.expander("Or choose image files"):
        selfie_file = st.file_uploader("Straight selfie file", type=["png", "jpg", "jpeg", "webp"], key="selfie_file")
        if selfie_file is not None and st.button("Store selfie file"):
            _store(client, "selfie", "selfie", selfie_file)
        turn_file = st.file_uploader(
            "Turned frame file",
            type=["png", "jpg", "jpeg", "webp"],
            key="turn_file",
        )
        if turn_file is not None and st.button("Store turned frame file"):
            _store(client, "liveness_secondary", "liveness_secondary", turn_file)


def _store(client: ApiClient, slot: str, declared_type: str, upload: Any) -> None:
    try:
        client.upload_document(
            st.session_state.application_id,
            st.session_state.access_token,
            slot,
            declared_type,
            upload.name,
            upload.getvalue(),
            upload.type or "application/octet-stream",
        )
    except ApiError as exc:
        st.error(exc.message)
        return
    st.rerun()


def _file_list(documents: list[dict]) -> None:
    st.subheader("Stored documents")
    if not documents:
        st.write("No document is stored yet.")
        return
    st.dataframe(
        [
            {
                "slot": item["slot"],
                "type": item["declared_type"],
                "bytes": item["byte_size"],
                "quality": (item.get("quality") or {}).get("reason", ""),
            }
            for item in documents
        ],
        hide_index=True,
    )


def _confirmation(client: ApiClient, application: dict[str, Any]) -> None:
    documents = application.get("current_documents") or []
    slots = {item["slot"] for item in documents}
    if "pan" not in slots or "ovd" not in slots:
        st.caption("Store both a PAN and an identity document before confirming the fields.")
        return
    parsed = _load_parsed(client)
    st.subheader("Read fields")
    _parsed_table(parsed)
    saved = application.get("confirmed_profile") or {}
    ovd = next(item for item in documents if item["slot"] == "ovd")
    _prefill(saved, parsed, ovd["declared_type"])
    with st.form("confirm_fields"):
        st.text_input("Full name", key="confirm_full_name")
        st.text_input("Date of birth (YYYY-MM-DD)", key="confirm_dob")
        st.text_input("Gender", key="confirm_gender")
        st.text_input("PAN", key="confirm_pan")
        st.selectbox("Identity document type", list(OVD_LABELS), key="confirm_ovd_label")
        st.text_input("Identity document number", key="confirm_ovd_number")
        st.text_area("Address", key="confirm_address")
        save = st.form_submit_button("Save these fields")
    if save:
        _save_confirmation(client)


def _load_parsed(client: ApiClient) -> dict[str, dict]:
    try:
        payload = client.get_extractions(st.session_state.application_id, st.session_state.access_token)
    except ApiError as exc:
        st.caption(exc.message)
        return {}
    found = {}
    for item in payload.get("documents", []):
        if item.get("valid") and isinstance(item.get("parsed"), dict):
            found[item["slot"]] = item["parsed"]
    return found


def _parsed_table(parsed: dict[str, dict]) -> None:
    rows = []
    for slot, document in parsed.items():
        fields = document.get("fields") or {}
        for name, field in fields.items():
            value = (field or {}).get("value") or ""
            if not value:
                continue
            confidence = (field or {}).get("confidence") or "low"
            rows.append({"document": slot, "field": name, "value": value, "confidence": confidence})
            if confidence == "low":
                st.warning(f"{name.replace('_', ' ')} on the {slot} was read with low confidence. Check it.")
    if not rows:
        st.write("No fields were read. Type them below. Nothing is invented for you.")
        return
    st.dataframe(rows, hide_index=True)


def _prefill(saved: dict, parsed: dict[str, dict], declared_ovd: str) -> None:
    pan = parsed.get("pan") or {}
    ovd = parsed.get("ovd") or {}

    def field(document: dict, name: str) -> str:
        return str(((document.get("fields") or {}).get(name) or {}).get("value") or "")

    defaults = {
        "confirm_full_name": saved.get("full_name") or field(pan, "full_name") or field(ovd, "full_name"),
        "confirm_dob": saved.get("date_of_birth") or field(pan, "date_of_birth") or field(ovd, "date_of_birth"),
        "confirm_gender": saved.get("gender") or field(pan, "gender") or field(ovd, "gender"),
        "confirm_pan": saved.get("pan") or field(pan, "document_number"),
        "confirm_ovd_number": saved.get("ovd_number") or field(ovd, "document_number"),
        "confirm_address": saved.get("address") or field(ovd, "address"),
        "confirm_ovd_label": OVD_BY_VALUE.get(saved.get("ovd_type") or declared_ovd, "Driving licence"),
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _save_confirmation(client: ApiClient) -> None:
    profile = {
        "full_name": st.session_state.get("confirm_full_name", ""),
        "date_of_birth": st.session_state.get("confirm_dob", ""),
        "gender": st.session_state.get("confirm_gender", ""),
        "pan": st.session_state.get("confirm_pan", ""),
        "ovd_type": OVD_LABELS.get(st.session_state.get("confirm_ovd_label", ""), ""),
        "ovd_number": st.session_state.get("confirm_ovd_number", ""),
        "address": st.session_state.get("confirm_address", ""),
    }
    try:
        client.confirm(st.session_state.application_id, st.session_state.access_token, profile)
    except ApiError as exc:
        st.error(exc.message)
        return
    st.rerun()


def _submit(client: ApiClient) -> None:
    try:
        client.submit(st.session_state.application_id, st.session_state.access_token)
    except ApiError as exc:
        st.error(exc.message)
        return
    for _ in range(30):
        try:
            application = client.get_application(st.session_state.application_id, st.session_state.access_token)
        except ApiError as exc:
            st.error(exc.message)
            return
        if application["status"] != "processing":
            break
        time.sleep(1)
    st.rerun()


def _status_panel(application: dict[str, Any]) -> None:
    status = application["status"]
    st.write(f"Status: {status}")
    if status == "recapture_required":
        requested = application.get("recapture_slots") or []
        quality_slots = [
            item["slot"]
            for item in application.get("current_documents") or []
            if (item.get("quality") or {}).get("outcome") == "recapture"
        ]
        named = ", ".join(requested or quality_slots) or "the image that failed"
        st.warning(f"Upload a new photo for {named}. The case was not approved.")
        if application.get("reviewer_note"):
            st.write(application["reviewer_note"])
    if status == "declined":
        st.error(
            "A reviewer declined this case. Further uploads are closed. It does not open a bank account."
        )
        if application.get("reviewer_note"):
            st.write(application["reviewer_note"])
    if status == "approved":
        flag = "true" if application.get("ready_for_account_opening") else "false"
        st.success(
            f"Approved. Reference {application['reference_code']}. "
            f"ready_for_account_opening is {flag}. "
            "This sample still does not open a bank account."
        )
    if status == "in_review":
        st.info("Submitted for review. A person still has to look at this case. It does not open a bank account.")
    if status == "verification_unavailable":
        st.error("Verification could not finish. You can submit again. The case was not approved.")
    for reason in application.get("reasons") or []:
        text = REASON_TEXT.get(reason["code"], reason["code"].replace("_", " "))
        st.write(f"{text} ({reason['severity']})")
    for item in application.get("checks") or []:
        if item["outcome"] == "skipped":
            if item["code"] == "ckyc_not_checked":
                st.caption("CKYC was not checked in this sample.")
            elif item["code"] == "pan_not_checked":
                st.caption("The PAN was not in the sample registry, so that lookup was skipped.")
