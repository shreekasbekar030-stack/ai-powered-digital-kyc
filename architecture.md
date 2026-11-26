# Architecture — AI-Powered Digital KYC Verification System

**Status:** Working architecture  
**Depends on:** [problemStatement.md](problemStatement.md)  
**Last updated:** 25 November 2026

This document is the technical source of truth for the prototype. Product behaviour, scope, and success targets live in the problem statement. If the two disagree, the problem statement wins on behaviour and this file wins on structure, until both are updated together.

The prototype verifies one resident individual for a savings-account application. It reads a PAN image and one Officially Valid Document (OVD), confirms the fields with the applicant, compares a live selfie with the document portrait, and either auto-approves or queues the case for a reviewer. Every step is stored. External bureaus and core banking sit behind adapters that return simulated results.

---

## 1. Architecture decisions

These lock the choices the problem statement left open, so implementation can start.

| Topic | Decision |
| --- | --- |
| UI | A Streamlit multipage app: Applicant and Reviewer. Selfie capture uses Streamlit’s camera input. Two frames (straight, then a prompted turn) are the liveness challenge. |
| API | FastAPI is the only component that writes data, calls models, and applies routing rules. The UI never holds the database password or the model key. |
| Workflow | A synchronous Python pipeline. The path is a fixed sequence with rule branches, so LangGraph is reserved for the later reviewer copilot. |
| Document reading | One vision-capable chat API behind a `DocumentExtractor` port. The model name and prompt version come from configuration. |
| Face match | A `FaceMatcher` port. A calibrated local matcher may return the band `strong`. A vision-model fallback may return only `uncertain` or `weak`, so an uncalibrated model cannot auto-approve. |
| Files | An `ObjectStore` port. Supabase Storage when credentials exist. Local disk is a development fallback and is never the documented deployed path. |
| Database | Postgres, normally Supabase. JSON columns hold extraction, flags, and confirmed fields. |
| Auth | An application access token scoped to one case, and a reviewer key. Roles are checked on every API call. |
| Submit path | Document extraction runs at upload time. Submit runs biometrics, cross-checks, and routing, with a 30-second budget. |
| Failure | If the vision API is unavailable, the case becomes `verification_unavailable` and is not approved. |
| Decline | Only a reviewer, or the applicant abandoning the case, can set `declined`. Rules can withhold approval. They cannot decline. |

---

## 2. System context

```mermaid
flowchart LR
    Applicant[Applicant]
    Reviewer[KYC analyst]
    System[KYC verification prototype]
    Vision[Vision model API]
    Face[Face matcher]
    Store[(Postgres and object storage)]
    PAN[PAN bureau adapter]
    CKYC[CKYC adapter]
    CBS[Account-opening adapter]

    Applicant -->|consent, documents, selfie, confirmation| System
    Reviewer -->|queue, decision, note| System
    System --> Store
    System --> Vision
    System --> Face
    System --> PAN
    System --> CKYC
    System --> CBS
```

The three adapters on the right are in-process stubs in this prototype. Their interfaces are the ones a later NSDL/Protean client, CKYCR client, or core-banking client would implement.

What each external actor is allowed to do:

| Actor | Allowed | Withheld in this prototype |
| --- | --- | --- |
| Applicant | Create and continue a single own case | Other people’s cases, raw model prompts, reviewer notes until a decision changes their status |
| Reviewer | Read every queued case, record approve / recapture / decline | Change extraction JSON in place, auto-approve by editing scores |
| Vision model | Receive document images and return schema-shaped JSON | Persist data of its own inside this system; the API stores the reply |
| Face matcher | Receive the selfie crop and the document portrait crop | See confirmed form fields |
| Bureau stubs | Receive a document number and return a fixed fixture result | Live network calls |

---

## 3. Containers

```mermaid
flowchart TB
    subgraph client [Browser]
        UI[Streamlit UI]
    end

    subgraph server [API process]
        API[FastAPI]
        Pipe[Verification pipeline]
        Rules[Rules router]
        Audit[Audit writer]
        Ports[Ports]
    end

    subgraph adapters [Adapters in the same process]
        VisionAd[Vision extractor]
        FaceAd[Face matcher]
        LiveAd[Two-frame liveness]
        StoreAd[Object store]
        Stubs[PAN, CKYC, account stubs]
    end

    subgraph data [Data plane]
        DB[(Postgres)]
        Blob[(Object storage)]
    end

    UI -->|HTTPS JSON and multipart| API
    API --> Pipe
    Pipe --> Rules
    Pipe --> Ports
    API --> Audit
    Ports --> VisionAd
    Ports --> FaceAd
    Ports --> LiveAd
    Ports --> StoreAd
    Ports --> Stubs
    Audit --> DB
    API --> DB
    StoreAd --> Blob
    VisionAd --> ModelAPI[Vision model API]
```

| Container | Runtime | Responsibility |
| --- | --- | --- |
| Streamlit UI | `streamlit run ui/app.py` | Demo banner, consent, uploads, field confirmation, status, reviewer queue |
| FastAPI | `uvicorn app.main:app` | Auth, validation, orchestration, file streaming |
| Postgres | Supabase or any Postgres 15+ | Cases, documents metadata, extractions, checks, decisions, audit |
| Object storage | Supabase Storage, or `./.local-data/` in development | Original images, addressed by storage key |
| Vision model API | Vendor HTTPS endpoint | Document classification and field extraction |
| Face matcher | Library in-process, or the same vision API as a non-strong fallback | Similarity score and band |

The UI and the API are separate processes so a reviewer session cannot call the model with the service key, and so the pipeline can be tested without Streamlit.

---

## 4. Components

```text
app/
  main.py                      # FastAPI app, routers, exception handlers
  settings.py                  # pydantic-settings, thresholds, model ids
  api/
    applications.py            # applicant routes
    review.py                  # reviewer routes
    deps.py                    # auth dependencies
  domain/
    states.py                  # status enum and legal transitions
    schemas.py                 # pydantic models for extraction, confirmation, checks
    routing.py                 # pure function: flags -> route
    masking.py                 # Aadhaar and log redaction
  pipeline/
    orchestrator.py            # upload path and submit path
    quality.py                 # blur, size, crop
    consistency.py             # name, date, PAN format, expiry
  ports/
    object_store.py
    document_extractor.py
    face_matcher.py
    liveness.py
    pan_verifier.py
    ckyc_client.py
    account_opening.py
    clock.py
  adapters/
    vision_extractor.py
    local_face_matcher.py
    vision_face_fallback.py
    two_frame_liveness.py
    supabase_store.py
    local_store.py
    postgres.py
    stub_pan.py
    stub_ckyc.py
    stub_account.py
  audit/
    writer.py
  db/
    schema.sql
ui/
  app.py
  applicant.py
  reviewer.py
policy/                        # later copilot corpus; not on the approve path
fixtures/
  cases/                       # images plus expected JSON
tests/
```

Dependency direction is inward. `domain` and `pipeline` import ports, never adapters. `main.py` wires adapters from settings. Tests replace any port with a fake.

| Component | Owns | Must not |
| --- | --- | --- |
| API routers | HTTP, auth, status codes, calling the orchestrator | Encode routing thresholds or prompt text |
| Orchestrator | Stage order, verification runs, status transitions | Call a vendor SDK directly |
| Quality | A quality result from image bytes | Approve a case |
| Vision extractor | Prompt, schema parse, model metadata | Write to the database |
| Consistency | Deterministic field comparisons | Call a model |
| Face matcher and liveness | Scores and bands | Read the reviewer queue |
| Rules router | Approve versus review, plus the reason list | Perform input/output or decline |
| Audit writer | Append-only events in the same transaction as the status change | Update a previous event |
| Adapters | Vendor and database details | Decide business outcomes |

---

## 5. Verification pipeline

Extraction happens when a document is uploaded, so the applicant can correct fields before the decision. Submit is the only moment a route is chosen, because face match and liveness do not exist before then.

```mermaid
sequenceDiagram
    actor A as Applicant
    participant API as API
    participant Q as Quality
    participant V as Vision extractor
    participant DB as Postgres
    participant B as Biometrics
    participant R as Rules

    A->>API: Create application and accept consent
    API->>DB: status = collecting, consent event
    A->>API: Upload PAN
    API->>Q: Assess image
    Q-->>API: quality pass or recapture
    API->>V: Extract PAN
    V-->>API: schema JSON
    API->>DB: document, extraction, audit
    A->>API: Upload OVD
    API->>Q: Assess image
    API->>V: Extract OVD
    API->>DB: document, extraction, audit
    A->>API: Confirm fields
    API->>DB: confirmed profile, diff event
    A->>API: Upload selfie and second frame
    A->>API: Submit
    API->>DB: verification run, status = processing
    API->>B: Liveness and face match
    API->>R: Flags from quality, fields, biometrics, stubs
    R-->>API: approve or review, with reasons
    API->>DB: checks, decision, status, audit
    API-->>A: Reference and status
```

### 5.1 Upload stage

For each file the API:

1. Rejects anything that is not JPEG, PNG, or WebP, or is over 8 MB.
2. Computes SHA-256 and stores the bytes under `applications/{id}/{slot}/{uuid}`.
3. Runs the quality assessor.
4. On a hard quality failure, stores the file, sets `recapture_required`, records the slot, and skips the model.
5. On acceptable or inconclusive quality, calls the extractor once.
6. Validates the reply against `ExtractionV1`. Invalid JSON is stored as a failed extraction with empty fields.
7. Runs `mask_sensitive` before any JSON is written. A 12-digit Aadhaar-like value in the raw reply is replaced with the last four digits.
8. Writes document metadata, extraction, and an audit event in one transaction.

Re-uploading a slot is allowed while status is `collecting` or `recapture_required`. The new file becomes current. The previous storage key remains in the audit payload so the earlier image is still reachable by id. Submit always uses the current file for each slot.

### 5.2 Confirmation

The read-back screen shows parsed fields, never the raw model text. Empty and low-confidence required fields are highlighted. The applicant submits a `ConfirmedProfile`:

- `full_name`, `date_of_birth`, `gender`
- `pan`, `ovd_type`, `ovd_number`, `address`

The API stores that profile and a field-level diff against the parsed extraction (`unchanged`, `edited`, `filled`). Confirmation does not route the case. A consistency preview may be returned so the UI can warn about a PAN format error or a date conflict before the selfie step. The preview is advisory. The submit path recomputes every flag.

### 5.3 Submit stage

Submit creates a `verification_run` and moves the case to `processing`. Stages inside the run:

| Order | Stage | Produces |
| --- | --- | --- |
| 1 | Load current PAN, OVD, selfie, second frame, extractions, confirmed profile | A case bundle or a recapture if a slot is missing |
| 2 | Quality already stored; fresh quality on the selfie pair | `quality` flags |
| 3 | Liveness on the two frames | `pass`, `fail`, or `inconclusive` |
| 4 | Portrait crop from the OVD using `portrait_bbox`, then face match against the straight selfie | score and band, or `inconclusive` when the bbox is missing |
| 5 | Deterministic consistency | PAN format, name agreement, date agreement, expiry, document-type agreement, address presence |
| 6 | PAN stub and CKYC stub | Adapter results, marked as stub |
| 7 | Rules router | `approved` or `in_review`, plus reasons |
| 8 | Account-opening stub | `ready_for_account_opening = true` only when the route is `approved` |

If the vision call already failed at upload, submit still runs. Missing required extraction is a review reason. If face match cannot run because its dependency is down, the band is `inconclusive` and the route is review. The case is `verification_unavailable` only when the system cannot finish the run at all (database write failure after processing started, or a required model timeout on a document that has no stored extraction and cannot be retried inside the budget). A `verification_unavailable` case is not approved. The applicant may retry submit. A reviewer may decline it. A reviewer may not approve it until a completed run exists.

The HTTP request that calls submit waits for the run. Budget:

| Work | Budget |
| --- | --- |
| Selfie quality, liveness, local face match | 5 seconds |
| Vision face fallback, only if the local matcher is not configured | 10 seconds |
| Rules, stubs, database commit | 2 seconds |
| End-to-end submit target | under 30 seconds |

Document vision calls are outside this budget because they already happened at upload. Each of those calls has its own 20-second timeout. On timeout the extraction is stored as failed and the slot can be retried.

### 5.4 What the model is asked to return

`ExtractionV1` is the only accepted document schema. `schema_version` is `extraction.v1`.

```json
{
  "document_type": "pan",
  "type_confidence": "high",
  "fields": {
    "full_name": { "value": "Asha R. Iyer", "confidence": "high" },
    "fathers_name": { "value": "", "confidence": "low" },
    "date_of_birth": { "value": "1994-03-12", "confidence": "high" },
    "year_of_birth": { "value": "", "confidence": "low" },
    "gender": { "value": "", "confidence": "low" },
    "document_number": { "value": "ABCDE1234F", "confidence": "high" },
    "address": { "value": "", "confidence": "low" },
    "expiry_date": { "value": "", "confidence": "low" },
    "nationality": { "value": "", "confidence": "low" }
  },
  "portrait_bbox": { "x": 0.62, "y": 0.18, "w": 0.28, "h": 0.55 },
  "unreadable": false
}
```

`document_type` is one of `pan`, `passport`, `driving_licence`, `voter_id`, `aadhaar`, `unknown`. Confidence is `high`, `medium`, or `low`. The portrait box is normalised to the image width and height, origin at the top left. Dates are `YYYY-MM-DD` or empty. The prompt instructs the model to leave a field empty when the glyph is not readable, and to copy only text it can see.

Pydantic validation after the call:

- Unknown keys are dropped.
- A value that is not a string becomes empty with confidence `low`.
- A date that does not parse becomes empty.
- `unreadable: true` forces quality outcome `recapture` for that slot.
- More than one schema repair attempt is not made. A second failure is a failed extraction.

Prompt text lives in `app/pipeline/prompts/extraction_v1.py`. The audit row stores `prompt_version` (a constant such as `extraction.v1.0`) and the model id. Changing the prompt means bumping the version constant. Old runs keep the version they used.

The consistency narrative for the reviewer is rendered from flags by a template in code. A model is not asked to decide the route. A short model paragraph may be stored later as display copy, and it is labelled as commentary. The reason list the router produces is the record.

---

## 6. Checks and routing

Each check writes one row.

| Check | Pass | Sends to review | Sends to recapture |
| --- | --- | --- | --- |
| `image_quality` | Sharp enough, long edge at least the configured minimum | Inconclusive (assessor unavailable) | Blur, too small, or `unreadable` |
| `document_type` | Predicted type equals the declared slot type | Mismatch, `unknown`, or confidence below `high` | — |
| `required_fields` | Name, date of birth, and document number present after confirmation | Any of those empty, or model confidence `low` and the applicant left the extracted value unchanged | — |
| `pan_format` | Confirmed PAN matches `^[A-Z]{5}[0-9]{4}[A-Z]$` | Any other pattern | — |
| `name_agreement` | Normalised similarity at or above the agree threshold | Between the review floor and the agree threshold, or below the floor | — |
| `dob_agreement` | PAN date, OVD date, and confirmed date are the same calendar day | Any difference, including year-only Aadhaar that does not contain the confirmed year | — |
| `expiry` | No expiry, or expiry on or after today | Expiry before today | — |
| `address` | Non-empty confirmed address | OVD extracted no address and the applicant left it empty | — |
| `liveness` | `pass` | `fail` or `inconclusive` | — |
| `face_match` | Band `strong` | `uncertain`, `weak`, or `inconclusive` | — |
| `pan_bureau` | Stub returns `verified` or `skipped` | Stub returns `mismatch` | — |
| `ckyc` | Always informational in the prototype | Never, by itself | — |

Name comparison normalises case, punctuation, and repeated spaces, then uses a token-sort similarity in the range 0 to 1. Defaults until the fixture set tunes them:

| Threshold | Default |
| --- | --- |
| `name_agree` | 0.92 |
| `name_review_floor` | 0.80 |
| Minimum long edge | 800 px |
| Blur (Laplacian variance) | 80 |
| Face band `strong` | 0.85 on the calibrated matcher |
| Face band `weak` | below 0.60 |
| Face band `uncertain` | 0.60 up to but not including 0.85 |

`routing.decide(checks) -> Route` is a pure function:

1. Any check with outcome `recapture` makes the application status `recapture_required`. The response lists the slots to repeat. No approval is possible on that run.
2. Otherwise, if every gate in the problem statement passes, status is `approved`, `route` is `auto_approve`, and one reason summarises the passing gates.
3. Otherwise status is `in_review`, `route` is `review`, and every non-passing check is a reason with its severity.

High severity, which forces a reviewer note on later human approval: name below the review floor, face band `weak` or `inconclusive`, liveness `fail`, document type mismatch, expired document, PAN format failure.

Address incompleteness is normal severity. It still prevents auto-approval. Expiry prevents auto-approval and stays in review. The reviewer can decline. The system does not flip an expired document to `declined` by itself.

Thresholds are environment settings, read once at startup. A verification run stores the threshold snapshot it used.

---

## 7. Biometrics

### Face match

```text
OVD image + portrait_bbox --> crop --> FaceMatcher
Straight selfie ------------^
        |
        v
FaceMatch(score, band, matcher_id, matcher_version)
```

`LocalFaceMatcher` is the default when the configured library imports. It returns a cosine similarity mapped through the thresholds above. `VisionFaceFallback` is used only when the local matcher is disabled. Its band is capped at `uncertain`, so submit cannot auto-approve on that run. Both implementations share the `FaceMatcher` protocol:

```text
match(selfie: bytes, portrait: bytes) -> FaceMatch
```

A missing or out-of-range portrait box skips the matcher and records `inconclusive` with reason `portrait_not_located`.

### Liveness

`TwoFrameLiveness` receives the straight frame and the prompted-turn frame.

- It fails closed to `inconclusive` when either frame is missing, the two hashes are identical, or the assessor cannot load the images.
- It returns `pass` when a face is found in both frames and the pose estimate moves in the prompted direction by at least the configured delta.
- It returns `fail` when both frames contain a face and the pose does not change.
- It returns `inconclusive` when a face is not found.

This is a session challenge for the demo. It is not certified presentation-attack detection, and the UI says so. Liveness outcome and face-match outcome are stored as separate checks. A strong face match does not overwrite a failed liveness result.

The second frame is stored like any other document slot (`liveness_secondary`). The straight selfie is slot `selfie`.

---

## 8. Application state

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> collecting: consent accepted
    collecting --> collecting: upload or confirm
    collecting --> recapture_required: quality failure
    collecting --> processing: submit
    recapture_required --> collecting: required slot replaced
    processing --> approved: rules pass
    processing --> in_review: a gate misses
    processing --> recapture_required: image unusable
    processing --> verification_unavailable: run cannot finish
    verification_unavailable --> processing: retry submit
    in_review --> approved: reviewer approves
    in_review --> declined: reviewer declines
    in_review --> recapture_required: reviewer requests recapture
    approved --> [*]
    declined --> [*]
```

| Status | Meaning | Applicant can | Reviewer can |
| --- | --- | --- | --- |
| `draft` | Row exists, consent missing | Accept consent | See it |
| `collecting` | Consent stored, captures in progress | Upload, confirm, submit when slots are present | See it |
| `processing` | A run is in flight | Read status | Read status |
| `approved` | Rules or a reviewer approved | Read the reference | Read the timeline |
| `in_review` | Waiting for a person | Read status | Approve, recapture, decline |
| `recapture_required` | A named slot must be replaced | Replace that slot and submit again | Read the reason |
| `verification_unavailable` | The run did not finish | Retry submit | Decline |
| `declined` | A reviewer ended the case | Read the status | Read the note |

Illegal transitions return HTTP 409. Examples: submit from `draft`, approve from `collecting`, a second approve after `approved`, upload onto a `declined` case.

`processing` is held for the length of the submit request. If the process dies mid-run, a case left in `processing` for more than five minutes may be retried by the same applicant token. The retry opens a new verification run. The previous run is closed with outcome `interrupted`.

Applicant abandonment is a later job. The prototype has no sweeper that auto-declines a draft.

---

## 9. Data model

Postgres is the system of record. Object storage holds bytes. The database holds keys, hashes, and JSON.

```text
applications
  id                      uuid pk
  reference_code          text unique          -- e.g. KYC-7F3A2C
  access_token_hash       text                 -- hash of the applicant bearer token
  product                 text                 -- 'savings'
  status                  text
  consent_text_version    text
  consent_accepted_at     timestamptz
  confirmed_profile       jsonb
  ready_for_account_opening boolean
  created_at              timestamptz
  updated_at              timestamptz

documents
  id                      uuid pk
  application_id          uuid fk
  slot                    text                 -- pan | ovd | selfie | liveness_secondary
  declared_type           text
  storage_key             text
  sha256                  text
  mime                    text
  byte_size               int
  quality                 jsonb
  is_current              boolean
  created_at              timestamptz

extractions
  id                      uuid pk
  application_id          uuid fk
  document_id             uuid fk
  schema_version          text
  prompt_version          text
  model_name              text
  raw_response            jsonb                -- masked
  parsed                  jsonb
  valid                   boolean
  created_at              timestamptz

verification_runs
  id                      uuid pk
  application_id          uuid fk
  status                  text                 -- running | completed | interrupted | failed
  threshold_snapshot      jsonb
  started_at              timestamptz
  finished_at             timestamptz

checks
  id                      uuid pk
  run_id                  uuid fk
  application_id          uuid fk
  name                    text
  outcome                 text                 -- pass | fail | recapture | skipped | unavailable
  severity                text                 -- info | normal | high
  payload                 jsonb
  created_at              timestamptz

decisions
  id                      uuid pk
  application_id          uuid fk
  run_id                  uuid null fk
  actor_type              text                 -- system | reviewer
  action                  text                 -- route_approve | route_review | route_recapture | approve | decline | request_recapture
  note                    text
  override                boolean
  created_at              timestamptz

audit_events
  id                      uuid pk
  application_id          uuid fk
  run_id                  uuid null
  event_type              text
  payload                 jsonb
  created_at              timestamptz
```

Indexes: `applications(status, updated_at)`, `documents(application_id, slot, is_current)`, `checks(run_id)`, `audit_events(application_id, created_at)`, `decisions(application_id, created_at)`.

One current document per slot is enforced by a partial unique index on `(application_id, slot) where is_current`.

### Audit event types

| Event | Written when | Payload contains |
| --- | --- | --- |
| `application_created` | Row inserted | product, reference |
| `consent_accepted` | Consent posted | consent version, timestamp |
| `file_stored` | Bytes saved | slot, document id, sha256, mime, byte size |
| `quality_assessed` | Assessor returns | slot, outcome |
| `extraction_completed` | Extractor returns | document id, valid, model, prompt version, schema version |
| `fields_confirmed` | Profile saved | list of fields marked edited or filled, no need to repeat the full image |
| `run_started` / `run_finished` | Submit | run id, final status |
| `check_recorded` | Each check | name, outcome, severity |
| `routed` | Router returns | route, reason codes |
| `reviewer_action` | Human decision | action, override, whether a note was present |
| `status_changed` | Any transition | from, to |
| `account_opening_marked` | Stub runs | ready flag |

Payloads carry identifiers, flags, and versions. They do not carry image bytes, the applicant token, or a full Aadhaar number. PAN and other document numbers exist in `confirmed_profile` and masked extraction JSON because the reviewer must see them. Logs outside the database record the application id and event type only.

Writing a `decisions` row and its `reviewer_action` or `routed` audit event happens in the same database transaction as the `applications.status` update.

### Confirmed profile

```json
{
  "full_name": "Asha R. Iyer",
  "date_of_birth": "1994-03-12",
  "gender": "",
  "pan": "ABCDE1234F",
  "ovd_type": "passport",
  "ovd_number": "Z1234567",
  "address": "12 Residency Road, Bengaluru",
  "confirmed_at": "2026-11-25T17:30:00Z"
}
```

The original `parsed` extraction is never overwritten by confirmation. Reviewers see both.

---

## 10. HTTP API

Base path `/api`. JSON unless noted. Errors use:

```json
{ "error": { "code": "invalid_state", "message": "Consent is required before upload.", "details": {} } }
```

| Status | When |
| --- | --- |
| 400 | Malformed body, bad file type, file too large |
| 401 | Missing or unknown credential |
| 403 | Credential is valid for a different role or a different application |
| 404 | Unknown id for this caller |
| 409 | Illegal state transition |
| 422 | Schema-valid JSON that fails a field rule the client can fix, such as an empty confirmed name |
| 503 | Model or database unavailable on a path that did not persist a terminal decision |

### Applicant

The create response is the only time the raw access token is returned. The database stores a hash.

| Method and path | Body | Result |
| --- | --- | --- |
| `POST /applications` | `{ "product": "savings" }` | `201` id, reference, access token, status `draft` |
| `POST /applications/{id}/consent` | `{ "consent_version": "consent.v1", "accepted": true }` | status `collecting` |
| `POST /applications/{id}/documents` | multipart: `slot`, `declared_type`, `file` | document id, quality, parsed fields or recapture reason |
| `GET /applications/{id}` | — | status, reference, which slots are current, confirmed profile, latest route, reasons |
| `GET /applications/{id}/extraction` | — | parsed PAN and OVD fields for read-back |
| `PUT /applications/{id}/confirmation` | `ConfirmedProfile` | stored profile and advisory consistency warnings |
| `POST /applications/{id}/biometrics` | multipart: `selfie`, `liveness_secondary` | quality of both frames |
| `POST /applications/{id}/submit` | — | status, reference, reasons, run id |
| `GET /applications/{id}/timeline` | — | applicant-visible events: status changes, recapture reasons, final decision. Reviewer note text is included for decline and recapture. |

Applicant authorization header: `Authorization: Bearer <access token>`.

Submit requires current `pan`, `ovd`, `selfie`, and `liveness_secondary`, a confirmed profile, and status `collecting` or a fresh set of replacements after `recapture_required`.

### Reviewer

Header: `X-Reviewer-Key: <REVIEWER_API_KEY>`.

| Method and path | Result |
| --- | --- |
| `GET /review/queue` | Cases in `in_review`, oldest `updated_at` first. Each row: reference, waiting since, high-severity reason codes |
| `GET /review/applications/{id}` | Images via short-lived links, both extractions, confirmed profile, checks, decisions, audit timeline |
| `POST /review/applications/{id}/actions` | Body `{ "action": "approve" \| "decline" \| "recapture", "note": "...", "slots": ["pan"] }` |

Action rules:

| Action | From status | Note | Effect |
| --- | --- | --- | --- |
| `approve` | `in_review` | Required when any check on the latest run is high severity | status `approved`, `override` true when any check did not pass, account-opening flag set |
| `decline` | `in_review` or `verification_unavailable` | Required | status `declined` |
| `recapture` | `in_review` | Required, and `slots` non-empty | status `recapture_required` |

Approve from `verification_unavailable` returns 409.

File bytes are not embedded in queue JSON. `GET /review/applications/{id}/documents/{document_id}/content` streams the object after the reviewer check. Applicant tokens may stream only their current own documents, which the UI needs for a preview.

### Idempotency

`POST /submit` on a case already `processing`, `approved`, `in_review`, or `declined` returns the current status with 200 and does not start a second run. A retry is accepted from `verification_unavailable` and from `collecting` after a completed recapture.

---

## 11. External ports

```text
class PanVerifier:
    verify(pan: str) -> PanResult          # verified | mismatch | skipped | unavailable

class CkycClient:
    search(pan: str, name: str, dob: date) -> CkycResult   # not_checked | hit | miss | unavailable

class AccountOpening:
    mark_ready(application_id) -> None
```

| Adapter | Prototype behaviour |
| --- | --- |
| `stub_pan` | Returns `verified` when the PAN is in `fixtures/pan_verified.txt`. Returns `mismatch` when it is in `fixtures/pan_mismatch.txt`. Otherwise `skipped`. Never opens a network connection. |
| `stub_ckyc` | Always `not_checked`. The check outcome is `skipped` and severity `info`. |
| `stub_account` | Sets `ready_for_account_opening`. Creates no account number. |

A `mismatch` from the PAN stub is a high-severity review reason. `skipped` does not block auto-approval, and the decision payload records that the bureau was not called. That keeps the demo honest: an auto-approval in this prototype is an evidence decision, not a bureau attestation.

Adding a live bureau later means a new adapter and a settings switch. The router already understands `unavailable`. A live adapter that times out must return `unavailable`, which routes to review and does not approve.

---

## 12. Security and privacy

| Boundary | Control |
| --- | --- |
| Service credentials | `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `VISION_API_KEY`, and `REVIEWER_API_KEY` are environment variables. They are absent from the UI process and from git. |
| Applicant token | 32 bytes, URL-safe, stored as a hash. Presented as a bearer token. Compared in constant time. |
| Reviewer key | One demo key. Rotation is an environment change. |
| Database access | The API uses a server-side connection. The browser never receives a Supabase service role. |
| Buckets | Private. Reads go through the API after an auth check. |
| Upload | Type and size allow-list. Content is not executed. SVG is rejected. |
| Aadhaar | Persisted form is last four digits. Masking runs before the extraction insert and before logs. |
| EXIF | The quality stage reads pixel data. The stored audit record does not copy GPS fields into JSON. |
| Logs | Application id, event name, status code, latency. No document bodies and no tokens. |
| Demo misuse | A persistent UI banner states that this is sample KYC and opens no bank account. |
| CORS | The API allows the local Streamlit origin. |

Row-level security in Supabase is optional defence in depth for a future direct client. This design does not depend on it, because the service connection is the writer. The trust boundary is the API’s role check.

Retention for the prototype is “until someone deletes the project data.” There is no claim of a PMLA retention schedule. A `DELETE /applications/{id}` for the reviewer exists so demo data can be removed: it deletes the row graph and the stored objects.

---

## 13. Configuration

`app/settings.py` loads the environment. Missing `VISION_API_KEY` still boots the API. Extraction then fails closed, the case can be created and uploaded, and submit ends in `verification_unavailable` or review with a failed extraction. It does not approve.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Postgres connection string |
| `SUPABASE_URL` | Storage API, when the Supabase adapter is selected |
| `SUPABASE_SERVICE_ROLE_KEY` | Storage writes |
| `OBJECT_STORE` | `supabase` or `local` |
| `LOCAL_STORE_DIR` | Default `./.local-data` |
| `VISION_API_BASE` | OpenAI-compatible base URL |
| `VISION_API_KEY` | Model credential |
| `VISION_MODEL` | Model id stored on each extraction |
| `FACE_MATCHER` | `local` or `vision_fallback` |
| `REVIEWER_API_KEY` | Reviewer header |
| `NAME_AGREE` | Default `0.92` |
| `NAME_REVIEW_FLOOR` | Default `0.80` |
| `FACE_STRONG` | Default `0.85` |
| `FACE_WEAK` | Default `0.60` |
| `MIN_IMAGE_EDGE` | Default `800` |
| `BLUR_MIN_VARIANCE` | Default `80` |

`.env` is gitignored. `.env.example` lists the keys with empty values.

---

## 14. UI architecture

Two Streamlit pages share a thin `api_client` that attaches the right credential.

**Applicant page**

1. Banner and “Open a savings account”.
2. Consent checkbox bound to `consent.v1` text kept in `ui/copy/consent_v1.md`. The button stays disabled until the box is checked.
3. PAN upload, then OVD type and upload. Each step shows extracted fields or a recapture instruction.
4. Editable confirmation form.
5. Camera capture for the straight selfie, then a second capture after the on-screen prompt to turn slightly.
6. Submit, then a status panel that polls `GET /applications/{id}` about once a second for up to 30 seconds.
7. The reference code is shown for `approved`, `in_review`, `recapture_required`, and `declined`.

The access token is kept in `st.session_state` for the browser session. It is not written to a file by the UI.

**Reviewer page**

1. Key entry, stored in session state.
2. Queue table.
3. Case view: images on the left, confirmed fields and original extraction in the centre, checks and reasons on the right. High-severity reasons are listed before the others.
4. Actions: Approve, Request recapture, Decline. The note box is required for decline, recapture, and override approval. The client enforces that so the reviewer gets immediate feedback. The API enforces it again.
5. Timeline under the case, model events and human events in order, labelled by `actor_type`.

The reviewer page does not offer an edit box for scores. A disagreement is recorded as an override decision, not as a mutated check.

A one-line status summary for the product owner is a third small page or a section on the reviewer page: counts by status and the share of completed runs whose route was `auto_approve`. It reads the same tables. It is not a separate analytics service.

Branch staff use the applicant page with the applicant’s reference and token. There is no third role in the prototype.

---

## 15. Reviewer copilot (later slice)

The copilot is a separate module, `app/copilot/`, added after the queue works. It is not on the approve path.

- Corpus: markdown files in `policy/` that the project authors, including a short checklist distilled from the problem statement. The corpus does not include customer cases.
- Retrieval: chunk the files, embed with the configured embeddings API, store vectors in Postgres (`pgvector`) or in a local index if the extension is unavailable.
- Answer path: retrieve the top chunks, answer only from those chunks, return the answer plus the filename and heading of each chunk.
- The endpoint is `POST /review/copilot` with a question and an application id. The application id is used to attach the audit event, not to paste document images into the prompt.
- If retrieval is empty, the response says the notes do not cover the question.
- The copilot cannot call `actions`. The reviewer still uses the decision endpoint.

LangGraph is appropriate here if the slice needs a retrieve-then-answer loop with a retry when the draft cites a missing chunk. The verification pipeline stays ordinary Python.

---

## 16. Error handling

| Failure | Behaviour |
| --- | --- |
| Vision timeout on upload | Failed extraction, HTTP 503, applicant may upload the slot again. No approval. |
| Vision returns prose instead of JSON | One parse attempt from a fenced block. Then a failed extraction. |
| Face library missing | Switch to `vision_fallback` if configured, otherwise `face_match = inconclusive` and route to review. |
| Postgres unavailable on submit | HTTP 503, status left unchanged if the transaction did not commit. |
| Duplicate submit | Return the existing status. |
| Partial object upload | Do not insert the document row if `put` fails. Orphan blobs may be deleted by key on the next successful upload of that slot. |
| Clock skew | Expiry comparisons use the API clock in UTC, via the `Clock` port so tests can freeze a date. |

User-facing messages name the slot and the action (“Upload a sharper PAN image”). They do not include exception text, SQL, or vendor payloads. Those go to the server log with the application id.

---

## 17. Testing and fixtures

Tests treat the router, consistency checks, masking, and state machine as pure units. Adapter tests use fakes.

| Layer | What is asserted |
| --- | --- |
| Unit | PAN regex, name bands, date agreement, Aadhaar masking, legal and illegal transitions, router truth table |
| Pipeline | A fake extractor and fake face matcher drive approve, review, and recapture without network |
| API | Test client covers 401, 403, 409, override note required, submit idempotency |
| Fixtures | `python -m eval.run` loads `fixtures/cases/*/expected.json` and compares parsed fields and the final route |

Each fixture case is a folder:

```text
fixtures/cases/clear_passport/
  pan.png
  ovd.png
  selfie.png
  liveness_secondary.png
  expected.json          # required fields, expected route, reason codes
```

Minimum cases: clear match, blurry PAN, name conflict, expired passport, weak face band, missing portrait box. Images are synthetic or masked. Real customer documents are not committed.

Face and extraction scores in fixture runs use the fakes when the goal is routing, and the live model only when someone intentionally runs an evaluation with credentials. CI defaults to fakes so a missing API key does not fail the suite and does not approve anything.

The prototype target of 90% field accuracy is measured by the live evaluation on the clear-image fixtures, outside the default unit run.

---

## 18. Deployment

Local demo, in order:

1. Postgres available through `DATABASE_URL`. Apply `app/db/schema.sql`.
2. `OBJECT_STORE=local` until Supabase storage credentials are present.
3. Start the API on port 8000.
4. Start Streamlit, with `API_BASE_URL=http://127.0.0.1:8000`.
5. Open the applicant page, then the reviewer page in another session.

A hosted demo comes after the local journey, including recapture and override, has been exercised. The API is a single container or process. Streamlit is a second process. Model keys stay on the API host.

There is no queue worker in the first deployment. Submit runs inside the web request because the post-confirmation work fits the 30-second target. A worker is justified later if vision extraction moves from upload time onto submit, or if traffic is more than a demo.

---

## 19. Build slices

Each slice leaves a path that can be demonstrated. Later slices add tables and events. They do not rewrite earlier audit rows.

| Slice | Ships | Done when |
| --- | --- | --- |
| 1. Case shell | Schema, create, consent, upload to object store, status, audit of consent and file | An applicant can create a case and see stored files listed |
| 2. Extraction | Vision port, schema, masking, confirmation API and UI | Read-back shows fields, and an edited field is marked edited |
| 3. Rules | Quality, PAN format, name, date, expiry, router, submit without biometrics treated as review | Clear fixture text routes to review until face match exists, never to approve, because liveness and face are still missing |
| 4. Biometrics | Selfie slots, liveness, face match, full auto-approve rule | A strong fake face match plus passing flags returns `approved` |
| 5. Reviewer | Queue, case view, actions, override notes, timeline | A high-severity case cannot be approved without a note |
| 6. Fixtures | The six cases and `eval.run` | Fake-backed eval passes locally |
| 7. Copilot | Policy corpus and cited answers | A question with no chunk returns the empty-corpus response and writes an audit event |

Slice 3 is intentionally unable to auto-approve. The approve gate in the router requires a passing face check and a passing liveness check, which appear in slice 4. That keeps a half-built demo from straight-through approving document-only cases.

---

## 20. Observability

Each request gets a `request_id` response header. Log lines include `request_id`, `application_id` when known, `event`, and `latency_ms`.

Counters worth exposing as a simple reviewer summary, computed with SQL:

- Cases by status.
- Median `run_finished - run_started` for completed runs.
- Share of completed runs with `route_approve`.
- Share of reviewer approvals with `override = true`.
- Recapture counts by slot, from `recapture` check payloads.

No metric tag contains a document number or a name.

---

## 21. Related documents

| File | Role |
| --- | --- |
| `problemStatement.md` | Why the system exists, who it serves, product rules, prototype boundaries |
| `architecture.md` | Components, data, APIs, pipeline, security, and build order |
| `app/db/schema.sql` | Created in slice 1 from section 9 |
| `policy/` | Created in slice 7 for the copilot |
