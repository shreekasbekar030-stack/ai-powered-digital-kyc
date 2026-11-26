"""Run the six synthetic cases.

`python -m eval.run` and `python -m eval.run --fake` use the scores in each
expected.json. `python -m eval.run --live` calls the vision model and is not
part of pytest. An empty vision key fails closed and cannot auto-approve.
"""

import argparse
import json
import logging
import sys
import uuid
import warnings
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings("ignore", message="Using `httpx` with `starlette.testclient`")

from fastapi.testclient import TestClient

from app.adapters.face_matcher import default_face_matcher
from app.adapters.fake_biometrics import FakeExtractor, FakeFaceMatcher, FakeLiveness
from app.adapters.groq_extractor import VisionExtractor
from app.adapters.two_frame_liveness import TwoFrameLiveness
from app.main import create_app
from app.settings import get_settings

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "fixtures" / "cases"
FROZEN = datetime(2026, 11, 25, tzinfo=timezone.utc)
TARGET_ACCURACY = 0.90
ROUTE_STATUS = {
    "auto_approve": "approved",
    "review": "in_review",
    "recapture": "recapture_required",
}
ROUTE_ACTION = {
    "auto_approve": "route_approve",
    "review": "route_review",
    "recapture": "route_recapture",
}
SLOTS = (
    ("pan.png", "pan", "pan"),
    ("ovd.png", "ovd", "passport"),
    ("selfie.png", "selfie", "selfie"),
    ("liveness_secondary.png", "liveness_secondary", "liveness_secondary"),
)


class FrozenClock:
    def now(self) -> datetime:
        return FROZEN


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the six synthetic KYC cases with their expected routes.")
    parser.add_argument("--fake", action="store_true", help="Use the fixture extractor and face scores. This is the default.")
    parser.add_argument("--live", action="store_true", help="Call the configured vision model. Excluded from pytest.")
    parser.add_argument("--case", help="Run one case folder, such as clear_passport.")
    args = parser.parse_args(argv)
    if args.fake and args.live:
        print("Choose either --fake or --live.", file=sys.stderr)
        return 2
    mode = "live" if args.live else "fake"
    try:
        folders = _folders(args.case)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    get_settings.cache_clear()
    settings = get_settings()
    if mode == "live" and not (settings.vision_api_key or "").strip():
        print("VISION_API_KEY is empty. Live extraction fails closed and cannot auto-approve.")
    failures = 0
    for folder in folders:
        try:
            outcome = _run_folder(folder, mode)
        except Exception as exc:
            print(f"{folder.name}  fail  {exc}")
            failures += 1
            continue
        if mode == "live":
            print(f"{folder.name}  live  status={outcome['actual']['status']} expected={outcome['route']}")
            if not outcome["ok"]:
                print("  auto-approved without a vision key")
                failures += 1
        elif outcome["ok"]:
            print(f"{folder.name}  pass  {outcome['route']}")
        else:
            print(f"{folder.name}  fail  expected {outcome['expected']} got {outcome['actual']}")
            failures += 1
        if mode == "live" and outcome["clear"]:
            correct, total = outcome["correct"], outcome["total"]
            ratio = 0.0 if total == 0 else correct / total
            print(
                f"  field accuracy {correct}/{total} ({ratio:.0%}); prototype target {TARGET_ACCURACY:.0%}"
            )
            if outcome["parsed"]:
                print(f"  parsed {json.dumps(outcome['parsed'], ensure_ascii=True)}")
    if mode == "fake":
        passed = len(folders) - failures
        print(f"{passed}/{len(folders)} fake cases passed")
    return 1 if failures else 0


def _folders(only: str | None) -> list[Path]:
    if not CASES.is_dir():
        raise FileNotFoundError(f"No fixture cases at {CASES}")
    folders = sorted(path for path in CASES.iterdir() if path.is_dir() and (path / "expected.json").is_file())
    if only:
        folders = [path for path in folders if path.name == only]
        if not folders:
            raise FileNotFoundError(f"No fixture case named {only}")
    if not folders:
        raise FileNotFoundError("No fixture cases were found.")
    return folders


def _run_folder(folder: Path, mode: str) -> dict:
    expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    route = expected["route"]
    if route not in ROUTE_STATUS:
        raise ValueError(f"Unknown route {route}")
    settings = get_settings()
    if mode == "fake":
        biometrics = expected["biometrics"]
        application = create_app(
            clock=FrozenClock(),
            extractor=FakeExtractor(expected["extractions"]),
            face_matcher=FakeFaceMatcher(float(biometrics["face_score"])),
            liveness=FakeLiveness(biometrics.get("liveness", "pass"), biometrics.get("liveness_reason", "pose_moved")),
        )
    else:
        application = create_app(
            clock=FrozenClock(),
            extractor=VisionExtractor(settings),
            face_matcher=default_face_matcher(settings),
            liveness=TwoFrameLiveness(settings.liveness_delta),
        )
    logging.getLogger("kyc").setLevel(logging.WARNING)
    application_id = ""
    with TestClient(application) as client:
        try:
            created = client.post("/api/applications", json={"product": "savings"})
            if created.status_code != 201:
                raise RuntimeError(created.text)
            body = created.json()
            application_id = body["id"]
            headers = {"Authorization": f"Bearer {body['access_token']}"}
            consent = client.post(
                f"/api/applications/{application_id}/consent",
                headers=headers,
                json={"consent_version": "consent.v1", "accepted": True},
            )
            if consent.status_code != 200:
                raise RuntimeError(consent.text)
            declared = {"ovd": expected["confirmed"]["ovd_type"]}
            for filename, slot, default_type in SLOTS:
                image = folder / filename
                if not image.is_file():
                    raise FileNotFoundError(image)
                uploaded = client.post(
                    f"/api/applications/{application_id}/documents",
                    headers=headers,
                    data={"slot": slot, "declared_type": declared.get(slot, default_type)},
                    files={"file": (filename, image.read_bytes(), "image/png")},
                )
                if uploaded.status_code != 201:
                    raise RuntimeError(uploaded.text)
            current = client.get(f"/api/applications/{application_id}", headers=headers)
            if current.status_code != 200:
                raise RuntimeError(current.text)
            view = current.json()
            parsed = _parsed_fields(client, application_id, headers) if mode == "live" else {}
            if view["status"] != "recapture_required":
                confirmed = client.put(
                    f"/api/applications/{application_id}/confirmation",
                    headers=headers,
                    json=expected["confirmed"],
                )
                if confirmed.status_code != 200:
                    raise RuntimeError(confirmed.text)
                submitted = client.post(f"/api/applications/{application_id}/submit", headers=headers)
                if submitted.status_code != 200:
                    raise RuntimeError(submitted.text)
                view = client.get(f"/api/applications/{application_id}", headers=headers).json()
                submitted_body = submitted.json()
                view["latest_route"] = submitted_body["latest_route"]
                view["reasons"] = submitted_body["reasons"]
        finally:
            if application_id:
                application.state.cases.delete_application(uuid.UUID(application_id))
    actual_codes = _reason_codes(view)
    expected_codes = sorted(expected.get("reason_codes") or [])
    status_ok = view["status"] == ROUTE_STATUS[route]
    action_ok = True
    if view.get("latest_run_id") or view.get("latest_route"):
        action_ok = view.get("latest_route") == ROUTE_ACTION[route]
    key_present = bool((settings.vision_api_key or "").strip())
    live_blocked = mode != "live" or key_present or view["status"] != "approved"
    codes_ok = actual_codes == expected_codes
    fake_ok = status_ok and action_ok and codes_ok
    return {
        "ok": fake_ok if mode == "fake" else live_blocked,
        "route": route,
        "expected": {"status": ROUTE_STATUS[route], "reasons": expected_codes},
        "actual": {"status": view["status"], "route": view.get("latest_route"), "reasons": actual_codes},
        "clear": route == "auto_approve",
        "correct": _matches(expected, parsed) if mode == "live" else 0,
        "total": _expected_field_count(expected) if mode == "live" else 0,
        "parsed": parsed,
    }


def _reason_codes(view: dict) -> list[str]:
    if view["status"] == "recapture_required" and not view.get("latest_run_id"):
        return sorted(
            (item.get("quality") or {}).get("reason", "")
            for item in view.get("current_documents") or []
            if (item.get("quality") or {}).get("outcome") == "recapture"
        )
    return sorted(item["code"] for item in view.get("reasons") or [])


def _parsed_fields(client: TestClient, application_id: str, headers: dict[str, str]) -> dict:
    response = client.get(f"/api/applications/{application_id}/extractions", headers=headers)
    if response.status_code != 200:
        return {}
    found = {}
    for item in response.json().get("documents") or []:
        found[item["declared_type"]] = item.get("parsed") or {}
    return found


def _expected_field_count(expected: dict) -> int:
    return len(_expected_values(expected))


def _matches(expected: dict, parsed: dict) -> int:
    correct = 0
    for declared_type, name, value in _expected_values(expected):
        document = parsed.get(declared_type) or {}
        fields = document.get("fields") if isinstance(document.get("fields"), dict) else {}
        raw = fields.get(name) if isinstance(fields.get(name), dict) else {}
        got = "" if raw.get("value") is None else str(raw.get("value"))
        if got.strip() == value.strip():
            correct += 1
    return correct


def _expected_values(expected: dict) -> list[tuple[str, str, str]]:
    values = []
    for declared_type, document in (expected.get("extractions") or {}).items():
        fields = document.get("fields") if isinstance(document.get("fields"), dict) else {}
        for name, field in fields.items():
            if not isinstance(field, dict):
                continue
            value = "" if field.get("value") is None else str(field.get("value")).strip()
            if value:
                values.append((declared_type, name, value))
    return values


if __name__ == "__main__":
    raise SystemExit(main())
