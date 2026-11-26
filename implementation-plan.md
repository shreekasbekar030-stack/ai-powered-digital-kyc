# Implementation plan — AI-Powered Digital KYC Verification System

**Status:** Working build plan  
**Follows:** [problemStatement.md](problemStatement.md), [architecture.md](architecture.md)  
**Last updated:** 25 November 2026

Build the prototype in the order below. Each phase ends with a running slice, tests for that slice, and a short demo. Later phases add behaviour. They leave earlier audit rows and status rules intact.

Product rules stay in the problem statement. Component boundaries, schemas, and routes stay in the architecture. This file says what to build, in what order, and how to know a phase is finished.

---

## 1. How to use this plan

1. Finish the exit criteria of the current phase before starting the next one.
2. Keep the API as the only writer of Postgres, files, and model calls. Streamlit calls the API.
3. Add an audit event in the same transaction as every new status change.
4. Prefer a fake adapter in tests. A missing `VISION_API_KEY` must leave the suite green and must never produce `approved`.
5. When a phase touches the applicant or reviewer screen, click through that phase’s demo before calling it done.

```mermaid
flowchart LR
    P0[Phase 0 Foundation] --> P1[Phase 1 Case shell]
    P1 --> P2[Phase 2 Extraction]
    P2 --> P3[Phase 3 Rules]
    P3 --> P4[Phase 4 Biometrics]
    P4 --> P5[Phase 5 Reviewer]
    P5 --> P6[Phase 6 Fixtures]
    P6 --> P7[Phase 7 Copilot]
    P7 --> P8[Phase 8 Demo hardening]
```

| Phase | Architecture slice | You can demo |
| --- | --- | --- |
| 0. Foundation | — | `GET /health` and an empty test run |
| 1. Case shell | Slice 1 | Create a case, accept consent, store a file, list it |
| 2. Extraction | Slice 2 | Read-back of PAN and OVD, with edits marked |
| 3. Rules | Slice 3 | Submit routes to review or recapture, never auto-approve |
| 4. Biometrics | Slice 4 | A strong fake face match can auto-approve |
| 5. Reviewer | Slice 5 | Queue, override note, timeline |
| 6. Fixtures | Slice 6 | `python -m eval.run` passes on six cases |
| 7. Copilot | Slice 7 | Cited answers from `policy/`, empty corpus handled |
| 8. Demo hardening | Deployment section | Local journey plus a repeatable runbook |

The reviewer copilot is last because it is off the approve path. Skip Phase 7 only if the cohort deadline arrives after Phase 6’s demo is solid. Record that skip in the runbook.

---

## 2. Working agreements

| Topic | Agreement |
| --- | --- |
| Language and runtime | Python 3.11+. FastAPI for the API. Streamlit for the UI. |
| Database | Postgres 15. Local development uses Docker Postgres. Supabase is the same schema when a project URL exists. |
| Files | `OBJECT_STORE=local` and `./.local-data/` until Supabase Storage credentials exist. |
| Config | `pydantic-settings` in `app/settings.py`. Secrets only in `.env`. Commit `.env.example` with empty values. |
| IDs | UUID primary keys. Human reference `KYC-` plus six uppercase hex characters. |
| Time | UTC everywhere. Expiry uses the `Clock` port. |
| Errors | The JSON shape in architecture section 10. Messages name the slot and the next action. |
| Logging | `request_id`, `application_id`, event name, latency. No document bytes, tokens, or full Aadhaar numbers. |
| UI copy | A persistent banner: this is sample KYC and opens no bank account. |
| Dependencies | Pin direct packages in `requirements.txt`. Add a library in the phase that first imports it. |

**Definition of done for every phase**

- New tests for that phase pass with `pytest`.
- Existing tests still pass.
- The phase demo has been exercised in the browser once the UI exists.
- No API key, service-role key, or reviewer key is committed.
- New status changes have a matching `audit_events` row.

---

## 3. Target layout

Create directories as the phase needs them. The end state matches architecture section 4:

```text
app/
  main.py
  settings.py
  api/  domain/  pipeline/  ports/  adapters/  audit/  db/  copilot/
ui/
  app.py
  applicant.py
  reviewer.py
  copy/consent_v1.md
policy/
fixtures/cases/
tests/
docker-compose.yml
.env.example
requirements.txt
```

`domain` and `pipeline` import ports. `main.py` constructs adapters. Tests substitute fakes.

---

## Phase 0 — Foundation

**Goal.** A bootable API, a Postgres instance, settings, and a test harness, with no KYC behaviour yet.

**Steps**

1. Add `requirements.txt` with `fastapi`, `uvicorn`, `pydantic-settings`, `httpx`, `pytest`, `pytest-asyncio`.
2. Add `.gitignore` for `.env`, `.local-data/`, `__pycache__/`, `.venv/`, and image caches.
3. Add `.env.example` listing every variable from architecture section 13, values empty. Set `OBJECT_STORE=local` in the example as the development default.
4. Add `docker-compose.yml` with Postgres 15, a database named `kyc`, and a port published on localhost. Document the matching `DATABASE_URL` in `.env.example`.
5. Implement `app/settings.py`. The process starts when `VISION_API_KEY` is empty.
6. Implement `app/main.py` with `GET /health` returning `{ "status": "ok" }` and a `request_id` response header on every response.
7. Add a JSON error handler that returns `{ "error": { "code", "message", "details" } }`.
8. Add `tests/test_health.py` using FastAPI’s `TestClient`.
9. Add a short `README.md` with: create a virtual environment, install requirements, copy `.env.example` to `.env`, start Postgres, start the API.

**Exit criteria**

- `pytest` passes.
- `GET /health` returns 200 while Postgres is up or down. Health does not require the database yet.
- `.env` is gitignored.

**Leave for later.** Tables, uploads, Streamlit, model clients.

---

## Phase 1 — Case shell

**Goal.** An applicant can create a savings-account case, accept consent, upload a PAN or OVD image, and see that the file was stored. This is architecture slice 1.

**Steps**

1. Write `app/db/schema.sql` from architecture section 9. Apply it to the Docker database. Include the partial unique index for one current document per slot.
2. Add a Postgres adapter using `psycopg` (add it in this phase) with a connection taken from `DATABASE_URL`.
3. Implement the `ObjectStore` port and `LocalObjectStore`. Keys look like `applications/{id}/{slot}/{uuid}`.
4. Implement the `Clock` port with a system UTC clock.
5. Implement applicant tokens: 32 URL-safe bytes, store a SHA-256 hash, compare in constant time. Return the raw token only from `POST /applications`.
6. Implement `domain/states.py` with the status set and the legal transitions from architecture section 8. Illegal transitions raise a domain error the API maps to 409.
7. Implement:
   - `POST /api/applications`
   - `POST /api/applications/{id}/consent`
   - `POST /api/applications/{id}/documents` for slots `pan` and `ovd` only
   - `GET /api/applications/{id}`
   - `GET /api/applications/{id}/documents/{document_id}/content`
8. On create, write `application_created`. On consent, require `accepted: true` and `consent_version: consent.v1`, set status to `collecting`, and write `consent_accepted`. On upload, enforce JPEG, PNG, or WebP and a maximum of 8 MB, hash the bytes, store the file, insert `documents`, write `file_stored`. If the object `put` fails, insert no document row.
9. Re-upload of the same slot while `collecting` marks the previous row `is_current = false` and the new row current.
10. Add `ui/copy/consent_v1.md` and a Streamlit applicant page with the demo banner, create, consent, PAN upload, OVD type plus upload, and a list of current files. Keep the access token in `st.session_state`.
11. Add `ui/app.py` as a multipage entry that currently exposes the applicant page. Point it at `API_BASE_URL`.

**Tests**

- State machine: `draft` to `collecting` is legal. Submit from `draft` is illegal. Upload onto `declined` is illegal.
- API: missing bearer token returns 401. A token for case A used on case B returns 403.
- API: a text file and a 9 MB file return 400.
- API: two PAN uploads leave one current row and two `file_stored` events.
- Consent cannot be skipped: upload from `draft` returns 409.

**Demo**

Create a case, accept consent, upload one PNG, refresh the page, and see the reference code and the stored slot.

**Exit criteria**

- Schema applied on a fresh database matches section 9.
- The applicant page completes the demo.
- Audit rows exist for create, consent, and file storage.

**Leave for later.** Vision calls, field confirmation, quality scores, reviewer routes, selfie slots.

---

## Phase 2 — Extraction and confirmation

**Goal.** PAN and OVD images become schema-valid fields. The applicant confirms or edits them. Original extraction is preserved. This is architecture slice 2.

**Steps**

1. Add `domain/schemas.py` with `ExtractionV1` and `ConfirmedProfile` as specified in architecture sections 5.4 and 9.
2. Add `domain/masking.py`. Any 12-digit Aadhaar-like value becomes the last four digits before JSON is stored or logged.
3. Add the `DocumentExtractor` port: `extract(image: bytes, declared_type: str) -> ExtractionResult` including `model_name`, `prompt_version`, raw text, and parsed model.
4. Add `app/pipeline/prompts/extraction_v1.py` with version constant `extraction.v1.0`. The prompt tells the model to return only `ExtractionV1` JSON and to leave unreadable fields empty.
5. Add `VisionExtractor` using an OpenAI-compatible chat-completions call (`VISION_API_BASE`, `VISION_API_KEY`, `VISION_MODEL`). Timeout 20 seconds. Parse a JSON object. If the body is prose, accept one fenced JSON block. A second failure stores `valid = false` and empty fields.
6. Add `FakeExtractor` for tests, returning a canned `ExtractionV1` from a dict the test supplies.
7. On document upload, after the file is stored, call the extractor. Persist `extractions` with masked `raw_response` and `parsed`. Write `extraction_completed`. A timeout returns 503, keeps the file, stores a failed extraction, and does not approve anything.
8. Add `GET /api/applications/{id}/extraction` returning parsed PAN and OVD fields for read-back.
9. Add `PUT /api/applications/{id}/confirmation`. Store `confirmed_profile`. Compute a diff of `unchanged`, `edited`, and `filled` against the parsed extraction. Write `fields_confirmed` with that diff. Do not overwrite `extractions.parsed`.
10. Extend the applicant page: after each upload, show the parsed fields. Then show an editable confirmation form. Highlight empty fields and fields whose model confidence is `low`.

**Tests**

- Masking: a 12-digit value in raw JSON is stored as four digits. A PAN of pattern `AAAAA9999A` is left intact.
- Parser: valid JSON becomes `ExtractionV1`. Prose with one fenced block parses. Prose without JSON yields `valid = false`.
- Confirmation: changing the name records `edited`. Filling an empty address records `filled`. A second GET of extraction still shows the model’s original name.
- Aadhaar declared type: a full number in `document_number` is persisted as last four only.

**Demo**

Upload a readable PAN image and a passport image with a fake extractor or a live key. Change one letter of the name. Show that read-back still has the original extraction and the profile shows the edit.

**Exit criteria**

- Confirmation is stored beside the original parse.
- Failed model calls do not write a guessed document number.
- The applicant cannot submit yet. Submit arrives in Phase 3.

**Leave for later.** Routing, face match, reviewer queue.

---

## Phase 3 — Quality, consistency, and routing

**Goal.** Submit produces `in_review`, `recapture_required`, or `verification_unavailable`. It does not produce `approved`, because face match and liveness do not exist yet. This is architecture slice 3.

**Steps**

1. Add `app/pipeline/quality.py`. Use Pillow for dimensions and OpenCV (add `opencv-python-headless`) for Laplacian variance. Defaults: long edge 800 px, blur variance 80. If OpenCV cannot load, outcome is `unavailable` and severity is normal, which routes to review.
2. Run quality during upload. A hard failure (`recapture`) sets status `recapture_required`, names the slot, skips a useless re-interpretation when `unreadable` is already known, and still stores the file. Write `quality_assessed`.
3. Add `app/pipeline/consistency.py` and `rapidfuzz` for token-sort name similarity.
   - PAN format `^[A-Z]{5}[0-9]{4}[A-Z]$`
   - Name bands using `NAME_AGREE` 0.92 and `NAME_REVIEW_FLOOR` 0.80
   - Date of birth equality across PAN parse, OVD parse, and confirmed profile
   - Expiry before today is a review reason, using `Clock`
   - Declared document type versus predicted type
   - Empty confirmed address is a normal-severity review reason
4. Add `ports` and stub adapters for PAN, CKYC, and account opening, matching architecture section 11. `stub_pan` reads `fixtures/pan_verified.txt` and `fixtures/pan_mismatch.txt`. `stub_ckyc` returns `not_checked`. The account stub is callable in this phase and stays idle until a future approval.
5. Add `domain/routing.py` as a pure function. Order of outcomes: any `recapture` wins, else every required gate must pass for `auto_approve`, else `review`. In this phase the router also requires liveness `pass` and face band `strong`. Those checks are absent, so the function returns `review` with reason codes `liveness_missing` and `face_match_missing`.
6. Add `pipeline/orchestrator.py` submit path:
   - Legal only from `collecting`, or from `collecting` again after a recapture replacement
   - Requires current PAN, current OVD, and a confirmed profile
   - Creates `verification_runs` with a threshold snapshot
   - Writes `checks` for quality, document type, required fields, PAN format, name, date of birth, expiry, address, PAN bureau, and CKYC
   - Writes a system `decisions` row and `routed`
   - Sets status to `in_review`, `recapture_required`, or `verification_unavailable`
   - Idempotent submit: a second call in `in_review` returns the current status and does not open another run
7. Add `POST /api/applications/{id}/submit` and the applicant status panel. Poll `GET /applications/{id}` about once a second for up to 30 seconds.
8. Map high severity as specified: name below the review floor, document-type mismatch, expired document, PAN format failure. Face and liveness severities are added in Phase 4.

**Tests**

- Router truth table: missing face and liveness yields `review` even when every document check passes.
- Blurry or tiny image yields `recapture` and skips approval.
- PAN `ABCDE1234F` passes format. `ABCDE12345` routes to review at high severity.
- Name similarity 0.95 agrees. 0.85 reviews at normal severity. 0.50 reviews at high severity.
- Expired expiry reviews. A frozen clock makes the test independent of the calendar day.
- Identical submit twice yields one verification run.
- PAN listed in `pan_mismatch.txt` is high severity. Unknown PAN is `skipped` and is not, by itself, a reason to review.
- CKYC outcome is `skipped` and informational.

**Demo**

Confirm fields on a clear pair of images and submit. The screen shows `in_review` and at least the missing-biometric reasons. Upload a very small image and show `recapture_required` naming the slot.

**Exit criteria**

- No code path in this phase writes status `approved`.
- A completed run stores checks, one system decision, and the threshold snapshot.
- Document-only “happy path” is visibly in review, which is the intended half-built behaviour.

**Leave for later.** Selfie capture, real auto-approve, reviewer actions.

---

## Phase 4 — Biometrics and auto-approve

**Goal.** Selfie and liveness captures join the run. Auto-approve happens only when every gate passes, including face band `strong` and liveness `pass`. This is architecture slice 4.

**Steps**

1. Accept slots `selfie` and `liveness_secondary` on `POST /documents` or on `POST /api/applications/{id}/biometrics` as specified. Store both as documents. Run quality on each. Identical SHA-256 for the two frames records liveness `inconclusive`.
2. Add the `Liveness` port and `TwoFrameLiveness`. Use an OpenCV face detector. `pass` when a face is present in both frames and the face center moves horizontally by at least the configured delta in the prompted direction. `fail` when both faces are found and the pose does not move. `inconclusive` when a face is missing, hashes match, or the images cannot be read. Keep this result independent of the face-match score.
3. Add the `FaceMatcher` port. Crop the OVD with `portrait_bbox` (normalised, origin top-left). A missing or out-of-range box records `inconclusive` with reason `portrait_not_located` and does not call the matcher.
4. Implement `VisionFaceFallback`. It may return `uncertain` or `weak`. Cap any stronger label at `uncertain` before the router sees it.
5. Implement `LocalFaceMatcher` behind `FACE_MATCHER=local`, using cosine similarity and the thresholds `FACE_STRONG` 0.85 and `FACE_WEAK` 0.60. If the library does not import, log once and use the fallback. Bands: `strong` at or above 0.85, `weak` below 0.60, `uncertain` in between, on the local matcher only.
6. Extend submit to require both biometric slots. Append `liveness` and `face_match` checks. Remove the Phase 3 placeholder reasons `liveness_missing` and `face_match_missing` once real checks are always written.
7. Call the account-opening stub only after the router returns `auto_approve`. Set `ready_for_account_opening`. Write `account_opening_marked`.
8. High severity gains face band `weak` or `inconclusive`, and liveness `fail`.
9. Extend the applicant page with two camera captures: a straight selfie, then a second capture after the on-screen line “Turn slightly to your left.” State on the page that this is a demo liveness check, not a certified biometric product.
10. Submit budget stays inside the request. Face and liveness target under 5 seconds locally. The vision face fallback, when used, has a 10-second timeout and then becomes `inconclusive`.

**Tests**

- Fake matcher returning 0.90 plus passing document checks and liveness `pass` yields `approved` and `ready_for_account_opening`.
- The same bundle with liveness `fail` yields `in_review` even when the face score is 0.90.
- Vision fallback result labelled `strong` by a faulty adapter is stored as `uncertain` and yields `in_review`.
- Missing portrait box yields `portrait_not_located` and `in_review`.
- Identical frame hashes yield liveness `inconclusive` and `in_review`.
- A case that was `approved` rejects a second submit with the current status and no new run.

**Demo**

With `FakeFaceMatcher` wired through a developer settings flag used only in the demo seed, or with `FACE_MATCHER=local` on a pair of photos of the same synthetic face, submit a clean case and show `approved` plus the reference code. Then repeat with the second frame identical to the first and show `in_review`.

**Exit criteria**

- Auto-approve requires the full gate list from the problem statement.
- `VisionFaceFallback` cannot auto-approve.
- Model output and the system route are separate `decisions` / `audit_events` rows.

**Leave for later.** Human override, decline, and the reviewer screen. Until Phase 5, an `in_review` case can be inspected through the API and has no human action yet.

---

## Phase 5 — Reviewer workstation

**Goal.** An analyst can clear the queue, see evidence, and record approve, recapture, or decline. High-severity approval requires a note. This is architecture slice 5.

**Steps**

1. Add reviewer authentication in `api/deps.py`. Header `X-Reviewer-Key` must match `REVIEWER_API_KEY`.
2. Implement:
   - `GET /api/review/queue` — status `in_review`, oldest `updated_at` first, include high-severity reason codes
   - `GET /api/review/applications/{id}` — current images as links, both extractions, confirmed profile, checks, decisions, timeline
   - `POST /api/review/applications/{id}/actions`
   - Reviewer streaming of document bytes through the existing content route
3. Enforce action rules from architecture section 10:

   | Action | From | Note | Result |
   | --- | --- | --- | --- |
   | `approve` | `in_review` | Required when any latest-run check is high severity | `approved`, `override` true when any check did not pass, account flag set |
   | `decline` | `in_review`, `verification_unavailable` | Required | `declined` |
   | `recapture` | `in_review` | Required, `slots` non-empty | `recapture_required` |

   Approve from `verification_unavailable` returns 409. Decline is the human end state. The router still cannot decline.
4. Write `reviewer_action` and `status_changed` in the same transaction as the status update.
5. After reviewer recapture, the applicant replaces the named slots, confirms again if fields changed, and submits. The new run appends checks. Old runs remain.
6. Build `ui/reviewer.py`:
   - Key entry in session state
   - Queue table
   - Case layout: images, then confirmed fields beside original extraction, then reasons with high severity first
   - Approve, Request recapture, Decline
   - Note box enforced in the UI and again in the API
   - Timeline with `actor_type` so system routes and human actions read as different events
7. There is no control that edits a score. Disagreement is an override decision.
8. Add a small counts section on the reviewer page: cases by status, and the share of completed runs whose system action was `route_approve`. SQL only, no extra service.
9. Add reviewer `DELETE /api/applications/{id}` that removes the row graph and stored objects, so demo data can be cleared.

**Tests**

- Reviewer route without the key returns 401. Applicant bearer token on a reviewer route returns 403.
- High-severity case: approve with an empty note returns 422. Approve with a note returns `approved` and `override = true`.
- Decline without a note returns 422.
- Recapture with an empty slot list returns 422. With `slots: ["pan"]` the applicant upload of a new PAN is accepted and a new submit creates a second run.
- Approve from `verification_unavailable` returns 409. Decline from that status returns 200.
- Timeline order contains the system `routed` event before the human `reviewer_action`.

**Demo**

Open the reviewer page in a second browser session. Pick the oldest queued case. Show images and flags before the commentary. Approve a high-severity case with a note. Decline a second case. Send a third back for a new PAN and finish it from the applicant page.

**Exit criteria**

- A reviewer can finish a case without leaving the reviewer screen.
- Override, decline, and recapture each leave a note and an audit event.
- Applicant status updates after the human action.

**Leave for later.** Policy copilot, hosted deployment, fixture pack as a formal eval command. Unit tests from earlier phases stay as they are.

---

## Phase 6 — Fixtures and evaluation

**Goal.** Six synthetic cases lock routing behaviour, and a live extraction check can be run on purpose. This is architecture slice 6.

**Steps**

1. Create synthetic or masked images. Do not commit real customer documents. Minimum folders:

   | Folder | Expected route | Why |
   | --- | --- | --- |
   | `fixtures/cases/clear_passport` | `auto_approve` | Clean fields, strong face, liveness pass |
   | `fixtures/cases/blurry_pan` | `recapture` | PAN quality fails |
   | `fixtures/cases/name_conflict` | `review` | Name similarity below 0.80 |
   | `fixtures/cases/expired_passport` | `review` | Expiry before the frozen clock date |
   | `fixtures/cases/weak_face` | `review` | Face band `weak` |
   | `fixtures/cases/missing_portrait` | `review` | No usable `portrait_bbox` |

2. Each folder contains `pan.png`, `ovd.png`, `selfie.png`, `liveness_secondary.png`, and `expected.json`. `expected.json` lists required confirmed fields, the expected route, and reason codes. For routing runs, expected extraction and biometric scores are provided to the fakes so the test does not call the network.
3. Add `python -m eval.run`. Default mode `--fake` wires `FakeExtractor` and `FakeFaceMatcher` from each case’s `expected.json`, runs the orchestrator, and compares route plus reason codes.
4. Add `--live` which uses `VisionExtractor` and the configured face matcher. It is manual. It prints per-field accuracy on the clear cases and does not run in the default `pytest` session.
5. Keep CI and `pytest` on `--fake`. A machine without `VISION_API_KEY` still passes.
6. If a fake-mode case flakes, fix the fixture or the router. Do not loosen an assertion to force a pass.
7. Record the live clear-image field accuracy next to the prototype target of 90% when `--live` is run. A miss is a prompt or schema issue to fix in `extraction_v1.py` with a version bump, not a silent edit of old audit expectations.

**Tests**

- `pytest` invokes the fake eval, or `eval.run --fake` is what `pytest` calls.
- All six cases match their expected route.
- `--live` is excluded from the default test run.

**Demo**

Run `python -m eval.run --fake` and show six passes. If a vision key is available, run `--live` on `clear_passport` and show the parsed fields beside `expected.json`.

**Exit criteria**

- Fake eval passes locally from a clean virtual environment.
- Live eval is opt-in and cannot auto-approve when the key is absent.
- Fixture images are safe to commit.

**Leave for later.** A trained custom OCR model. The plan uses the existing vision API and measures it.

---

## Phase 7 — Reviewer copilot

**Goal.** A reviewer can ask a question and receive an answer cited from project policy notes. The copilot cannot approve, decline, or recapture. This is architecture slice 7.

**Steps**

1. Add `policy/kyc-checklist.md`, distilled from the problem statement: documents required, auto-approve gates, what must stay a human decision, and the demo limits (no live UIDAI, no real account).
2. Add one or two shorter notes, for example `policy/recapture.md` and `policy/override.md`, so retrieval has more than one heading to cite.
3. Chunk by heading. Embed with the configured embeddings API when a key exists. Store vectors in `pgvector` if the extension is available. Otherwise store a local JSON index under `.local-data/policy-index/` and gitignore it.
4. Add `app/copilot/` with a retrieve-then-answer function. LangGraph fits if a second pass retries when the draft cites a chunk that was not retrieved. The verification pipeline stays plain Python.
5. The answer prompt allows only the retrieved chunks. The response includes the answer plus filename and heading for each chunk used.
6. Empty retrieval returns a fixed sentence that the notes do not cover the question, and still writes an audit event.
7. Add `POST /api/review/copilot` with the reviewer key, a question, and an application id. The application id is stored on the audit event. Document images are not sent to the model.
8. The copilot module has no import of the actions route. Add a test that the copilot service object exposes no approve method.
9. Add a question box on the reviewer case page that shows the answer and the citations under the timeline, visually separate from the decision buttons.

**Tests**

- A question whose terms exist only in `policy/override.md` cites that file and heading.
- A question about an unrelated topic returns the empty-corpus sentence and an audit row.
- Calling the copilot with an applicant token returns 403.
- After a copilot call, application status is unchanged.

**Demo**

On a queued case, ask “When is a reviewer note required?” and show the override note citation. Ask “What is the current USD rate?” and show the empty-corpus response. Approve the case with the decision button, not from the chat box.

**Exit criteria**

- Citations point at files in `policy/`.
- The copilot has no path that sets `approved` or `declined`.
- Verification tests from Phases 3 through 6 still pass.

---

## Phase 8 — Demo hardening

**Goal.** A stranger to the repo can run the local journey, and the screens match the trust boundaries in the problem statement.

**Steps**

1. Update `README.md` with the exact local sequence: Docker Postgres, apply `schema.sql`, `.env`, API on port 8000, Streamlit with `API_BASE_URL`, applicant session, reviewer session.
2. Add the reviewer status counts if they were deferred, using the queries in architecture section 20.
3. Confirm the banner is on both pages. Confirm liveness copy says the check is a demo.
4. Walk the full manual script once and fix anything that breaks it:

   1. Create a case and accept consent.
   2. Upload PAN and passport.
   3. Edit one field and confirm.
   4. Capture two selfie frames.
   5. Submit.
   6. If the result is `approved`, show the reference and `ready_for_account_opening`.
   7. If the result is `in_review`, open the reviewer page, approve with a note when required, and show the timeline order.
   8. Force a recapture from the reviewer and complete it from the applicant page.
   9. Decline a separate case and show that the applicant cannot upload further.

5. Add `DELETE` of demo data to the runbook.
6. Hosting, only after the script above works on localhost: one process for the API, one for Streamlit, model keys only on the API host. Supabase Storage replaces the local object store by setting `OBJECT_STORE=supabase`. The schema does not change.
7. Leave submit synchronous. Add a background worker only if a later change moves document vision calls onto the submit request and the 30-second budget no longer holds.

**Exit criteria**

- The nine-step script works on a clean database.
- `pytest` and `python -m eval.run --fake` pass.
- README steps are sufficient for a second machine without oral instructions.
- No live bureau, CKYC registry, or core-banking system is required.

---

## 4. Suggested file order inside a phase

When a phase feels large, build in this inner order:

1. Port and pydantic schema.
2. Pure function and its unit tests.
3. Adapter or fake.
4. Orchestrator write path and audit event.
5. HTTP route and API test.
6. Streamlit controls.
7. Manual demo.

That order keeps a broken prompt or a broken rule from being discovered first in the browser.

---

## 5. Test command

From the repository root, after the virtual environment is active:

```text
pytest
python -m eval.run --fake
```

Phase 6 adds the second command. Until then, `pytest` is the bar. Run both before calling Phase 6, 7, or 8 complete.

Live extraction, when credentials exist:

```text
python -m eval.run --live
```

---

## 6. Risks during implementation

| Risk | What to do in the phase |
| --- | --- |
| Vision latency makes upload feel stuck | Keep the 20-second timeout and a visible “Reading the document” state on the applicant page in Phase 2. |
| OpenCV install fails on Windows | Quality and liveness return `inconclusive` or `unavailable` and the case goes to review. Document the wheel install in the README in Phase 8. |
| Local face library is impractical to install | Ship Phase 4 on `VisionFaceFallback` plus `FakeFaceMatcher` in tests. Auto-approve stays covered by the fake. The live fallback path stays in review. |
| Streamlit camera input is awkward | Keep the two uploads as files as well as camera captures, so the fixture demo and the browser demo share one API. |
| Scope drifts into core banking | The account adapter only flips `ready_for_account_opening`. No account-number generator. |
| A half-built main starts approving | Phase 3’s router requires biometric passes that are written only in Phase 4. Add the regression test in Phase 3 and keep it. |

---

## 7. Phase checklist

Copy this into the PR or session note for the phase you just finished.

| Phase | Exit check | Date |
| --- | --- | --- |
| 0 | Health check and pytest on an empty app | |
| 1 | Create, consent, upload, audit, applicant page | |
| 2 | Masked extraction, confirmation diff, original parse kept | |
| 3 | Submit reviews or recaptures, and does not approve | |
| 4 | Fake strong face match can approve; vision fallback cannot | |
| 5 | Queue, note rules, timeline, recapture loop | |
| 6 | Six fake fixtures pass; live eval is opt-in | |
| 7 | Cited policy answer; status unchanged by the copilot | |
| 8 | Nine-step local demo and README | |
