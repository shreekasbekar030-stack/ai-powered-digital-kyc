# Edge cases — AI-Powered Digital KYC Verification System

**Status:** Working catalogue of corners and expected behaviour  
**Follows:** [problemStatement.md](problemStatement.md), [architecture.md](architecture.md), [implementation-plan.md](implementation-plan.md)  
**Last updated:** 25 November 2026

This file is the test and review catalogue for unusual inputs, illegal sequences, and partial failures. If a scenario here disagrees with the architecture on a route, status, or HTTP code, the architecture wins and this file should be corrected. Rows marked **Resolved** are corners the architecture does not spell out. Implement them as written so the pieces stay fail-closed: prefer review over approval, and prefer a 4xx with no status change over a guessed document field.

Use the identifiers (`EC-A1`) in test names. A phase column says when the case becomes testable. Earlier phases ignore later biometric and reviewer rows.

## Precedence

When several things are wrong at once, apply the first matching rule.

1. Authentication and authorization fail before any read of case data (`401` or `403`).
2. Malformed input fails before a status change (`400` or `422`).
3. An illegal transition returns `409` and writes no new verification run.
4. On a finished run, any check outcome of `recapture` sets `recapture_required`. Approval is impossible for that run.
5. Otherwise any gate that is not a pass sets `in_review` and lists every such gate.
6. Otherwise the status is `approved`.

Severity does not change that route. Severity decides whether a later human approval needs a note. High severity is: name similarity below `0.80`, face band `weak` or `inconclusive`, liveness `fail`, document-type mismatch, expired document, PAN format failure, PAN bureau `mismatch`, and age under 18 (Resolved, `EC-H8`).

Threshold boundaries are inclusive on the passing side:

| Measure | Pass | Review, normal severity | Review, high severity |
| --- | --- | --- | --- |
| Name similarity | `>= 0.92` | `>= 0.80` and `< 0.92` | `< 0.80` |
| Face score, local matcher | `>= 0.85` (`strong`) | `>= 0.60` and `< 0.85` (`uncertain`) | `< 0.60` (`weak`) |
| Document long edge | `>= 800` px | — | below `800` is recapture, not review |
| Expiry date | Missing, or on or after the UTC clock date | Before the UTC clock date | The expiry failure is high severity |

A face score that is missing, `NaN`, below `0`, or above `1` is band `inconclusive` (high severity), not `strong`.

---

## A. Access and sessions

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-A1 | No `Authorization` header on an applicant route | `401`. No body of the case. | Specified | 1 |
| EC-A2 | Bearer token for case A used on case B | `403`. Case B is not readable. | Specified | 1 |
| EC-A3 | Applicant token used on `/api/review/*` | `403`. | Specified | 5 |
| EC-A4 | Missing or wrong `X-Reviewer-Key` | `401`. | Specified | 5 |
| EC-A5 | Reviewer key used as the applicant bearer token | `401` on applicant routes. The reviewer key does not act as an applicant. | Resolved | 5 |
| EC-A6 | Create response | Raw access token is returned once. Later GETs return the reference and status, never the raw token or its hash. | Specified | 1 |
| EC-A7 | Token or reviewer key in logs | Log lines contain `request_id` and `application_id` only. A test can scan a sample log and find neither secret. | Specified | 1 |
| EC-A8 | Streamlit refresh clears `session_state` | The case remains in Postgres. The applicant continues only by presenting the same token. There is no lookup by reference alone. The reviewer can still open the case by id. | Resolved | 8 |
| EC-A9 | Double-click on Submit | One verification run. The second response is `200` with the current status. | Specified | 3 |

---

## B. Opening a case and consent

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-B1 | `product` omitted | `422`. The only accepted product is `savings`. | Resolved | 1 |
| EC-B2 | `product` is `current` or any other value | `422`. No row. | Resolved | 1 |
| EC-B3 | Two creates in a row | Two cases, two tokens, two reference codes. A unique collision on the reference retries generation once. | Resolved | 1 |
| EC-B4 | Upload or submit while status is `draft` | `409`. Consent is first. | Specified | 1 |
| EC-B5 | `accepted: false` | `422`. Status stays `draft`. No `consent_accepted` event. | Resolved | 1 |
| EC-B6 | `consent_version` other than `consent.v1` | `422`. Status stays `draft`. | Resolved | 1 |
| EC-B7 | Consent posted twice with `consent.v1` | `200`. Original `consent_accepted_at` kept. No second consent event. | Resolved | 1 |
| EC-B8 | Consent after `declined`, `approved`, or `in_review` | `409`. | Specified | 1 |
| EC-B9 | Draft left unfinished for days | Status stays `draft`. Nothing in the prototype auto-declines it. | Specified | 1 |

---

## C. Uploads and stored files

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-C1 | Extension says `.jpg` but bytes are not a JPEG, PNG, or WebP | `400`. No document row and no object. Magic bytes are the check. | Resolved | 1 |
| EC-C2 | SVG, PDF, GIF, HEIC, or an empty body | `400`. | Specified | 1 |
| EC-C3 | File of exactly 8 MB | Accepted, then quality runs. | Resolved | 1 |
| EC-C4 | File of 8 MB plus one byte | `400` before storage. | Specified | 1 |
| EC-C5 | Client filename is `../../etc/passwd.jpg` or contains Unicode | The stored key is `applications/{id}/{slot}/{uuid}`. The client name is discarded. | Resolved | 1 |
| EC-C6 | Unknown `slot` or two files in one request | `400`. | Resolved | 1 |
| EC-C7 | `slot=pan` with a declared OVD type, or `slot=ovd` declared as `pan` | `422` at upload. The slot and the declared type must agree. Predicted-versus-declared mismatch after a successful extract is still the review path in EC-F4. | Resolved | 1 |
| EC-C8 | Second upload of the same slot while `collecting` | New row is current. Previous row stays with `is_current = false`. Both `file_stored` events exist. Submit uses the current file only. | Specified | 1 |
| EC-C9 | Two uploads of the same slot at the same time | The partial unique index leaves exactly one current row. The losing transaction retries once. Both objects may exist. | Resolved | 1 |
| EC-C10 | Object `put` fails (disk full or storage outage) | `503`. No document row. | Specified | 1 |
| EC-C11 | Object `put` succeeds and the database insert then fails | No current row points at the blob. The next successful upload of that slot deletes the orphan key. | Specified | 1 |
| EC-C12 | Current row exists and the blob is later missing | Content route returns `404`. Submit records recapture reason `file_missing` for that slot. | Resolved | 3 |
| EC-C13 | Upload while `in_review`, `processing`, `approved`, `declined`, or `verification_unavailable` | `409`. | Specified | 1 |
| EC-C14 | Upload while `recapture_required` for a slot the reviewer or quality step did not name | `409`. | Resolved | 3 |
| EC-C15 | Upload of one of two named recapture slots | That slot is replaced. Status stays `recapture_required` until every named slot has a new current file. Then status becomes `collecting`. | Resolved | 5 |
| EC-C16 | EXIF GPS on a phone photo | Quality and extraction use pixels. Audit JSON and logs do not copy GPS. The stored image is the orientation-normalised encode (EC-D6), which drops the GPS segment as a consequence of re-encoding. | Resolved | 3 |
| EC-C17 | Same image bytes uploaded as PAN and as OVD | Allowed at upload. Document-type and field checks then fail the inconsistent slot into review or recapture. | Resolved | 3 |

---

## D. Image quality

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-D1 | Long edge 799 px | Recapture of that slot. File is kept. | Specified | 3 |
| EC-D2 | Long edge 800 px and variance above the blur floor | Quality pass. | Specified | 3 |
| EC-D3 | Large enough and blurry (variance below 80) | Recapture. Sharpness and size are both required. | Specified | 3 |
| EC-D4 | Decoder cannot read the image (truncated JPEG) | File is kept. Quality outcome `recapture` with reason `unreadable`. No model call. | Resolved | 3 |
| EC-D5 | OpenCV cannot be loaded | Quality outcome `unavailable`, normal severity. The case can continue and submit routes to review. It does not auto-approve. | Specified | 3 |
| EC-D6 | EXIF orientation is 90° or 270° | Rotate to upright before measuring the edge, before the vision call, and before the reviewer preview. Store the upright image as the current object. | Resolved | 3 |
| EC-D7 | All-white or near-blank frame | Variance fails. Recapture. | Resolved | 3 |
| EC-D8 | Model returns `unreadable: true` even though local blur passed | That slot becomes recapture. Fields in the payload are ignored for confirmation. | Specified | 2 |

---

## E. Extraction, parsing, and masking

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-E1 | Vision call exceeds 20 seconds, or the vendor returns 429 or 5xx | Failed extraction stored, file kept, HTTP `503` on that upload. No guessed fields. Applicant may upload the slot again. | Specified | 2 |
| EC-E2 | `VISION_API_KEY` empty at boot | API still starts. Extraction fails closed. A later submit cannot end `approved`. | Specified | 2 |
| EC-E3 | Model returns prose with one fenced JSON object | Parse that object once. | Specified | 2 |
| EC-E4 | Model returns prose, a JSON array, or a second broken repair | `valid = false`, fields empty, no invented document number. | Specified | 2 |
| EC-E5 | Extra keys, a numeric field, or a date that will not parse | Extra keys dropped. Bad values stored as empty with confidence `low`. | Specified | 2 |
| EC-E6 | Instructions written on the page (“approve this customer”) | Text may appear in `notes` only. The router never reads free text. Status cannot become `approved` from image text. | Resolved | 3 |
| EC-E7 | Raw reply larger than 100 KB after masking | Store the parsed schema and a truncated raw payload marked `truncated: true`. | Resolved | 2 |
| EC-E8 | Aadhaar document with a 12-digit number, with or without spaces | Persist last four digits in `parsed` and in the masked raw JSON. | Specified | 2 |
| EC-E9 | Value already masked as `XXXXXXXX1234` | Persist `1234`. Do not treat `X` as a digit. | Resolved | 2 |
| EC-E10 | A 12-digit number on a driving licence or voter ID | Leave it intact. Masking runs only when the declared or predicted type is `aadhaar`. | Resolved | 2 |
| EC-E11 | PAN pattern inside a non-PAN field | Stored as text. Format enforcement applies to the confirmed PAN field only. | Resolved | 3 |
| EC-E12 | Father’s name, gender, or nationality absent | Extraction succeeds. None of these is an auto-approve gate. | Resolved | 3 |
| EC-E13 | Non-English document and empty fields | Empty required fields go to review, or recapture when the image is unreadable. The pipeline does not translate or fill a field. | Resolved | 2 |
| EC-E14 | Low model confidence and the applicant leaves the value unchanged | `required_fields` fails and the case goes to review. | Specified | 3 |
| EC-E15 | Low model confidence and the applicant edits that field | The low-confidence trigger clears for that field. Name, date, format, and biometric gates still run on the confirmed value. The diff records `edited`. | Specified | 3 |

---

## F. Document type and field agreement

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-F1 | Predicted type equals the declared type at confidence `high` | `document_type` passes. | Specified | 3 |
| EC-F2 | Predicted confidence is `medium` or `low` | Review, even when the label matches. | Specified | 3 |
| EC-F3 | Predicted type `unknown` | Review. | Specified | 3 |
| EC-F4 | User selected passport and the model says driving licence | Review. High severity. The file is not discarded automatically. | Specified | 3 |
| EC-F5 | Confirmed PAN `abcde1234f` or `ABCDE-1234-F` | Trim, strip spaces and hyphens, uppercase, then apply the regex. This example passes. | Resolved | 3 |
| EC-F6 | PAN fails the regex, including a PAN the model “corrected” from O to 0 | Review, high severity. The system does not rewrite letters to digits. | Resolved | 3 |
| EC-F7 | Name similarity `0.92`, `0.80`, and `0.799` | Pass, normal review, and high-severity review, in that order. | Resolved | 3 |
| EC-F8 | “Asha R. Iyer” against “IYER ASHA R” | Token-sort comparison after case and punctuation folding. Treated as agreement when the score clears `0.92`. | Specified | 3 |
| EC-F9 | Cyrillic or other homoglyphs in place of Latin letters | No transliteration. Similarity falls and the case reviews. The request does not 500. | Resolved | 3 |
| EC-F10 | Confirmed name, date of birth, or document number blank or whitespace | `422` at confirmation for a blank required name or an unparseable date. A profile that later fails a gate at submit reviews. Whitespace is empty. | Specified | 2 |
| EC-F11 | Control characters or a name longer than 200 characters | `422` at confirmation. Address longer than 500 characters is `422`. | Resolved | 2 |
| EC-F12 | PAN date, OVD date, and confirmed date are the same calendar day | `dob_agreement` passes. | Specified | 3 |
| EC-F13 | Aadhaar carries only a year of birth | Cannot satisfy “same calendar day”. Review, including when that year matches the confirmed year. | Specified | 3 |
| EC-F14 | Confirmed date of birth is after the UTC clock date | Review with reason `dob_in_future`. | Resolved | 3 |
| EC-F15 | Confirmed date of birth is more recent than 18 years before the UTC clock date | Review, high severity, reason `age_out_of_scope`. The router does not decline. A person who turns 18 on the clock date is in scope. | Resolved | 3 |
| EC-F16 | `1992-02-29` | Accepted as a calendar date. Compared like any other date. | Resolved | 3 |
| EC-F17 | Expiry equal to the UTC date, missing expiry, and expiry yesterday | Pass, pass, and high-severity review. | Specified | 3 |
| EC-F18 | Confirmed address is whitespace, or the OVD had no address and the user left it blank | Address check fails, normal severity, review. | Specified | 3 |
| EC-F19 | User types an address the OVD extraction did not contain | Address check passes because the confirmed value is non-empty. Diff is `filled`. This prototype does not verify the typed address with a bureau. | Specified | 3 |
| EC-F20 | Gender or address text differs between PAN and OVD while name and date agree | No extra gate. Both extractions stay visible to the reviewer. Route is unchanged by gender. | Resolved | 3 |
| EC-F21 | SQL metacharacters or HTML in a name | Stored as data through parameterised queries and returned as JSON. Status is whatever the other gates decide. | Resolved | 2 |

---

## G. Confirmation and submit sequencing

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-G1 | Confirm before both current PAN and OVD extractions exist | `422`. Status unchanged. | Resolved | 2 |
| EC-G2 | Confirm twice while `collecting` | Latest profile wins. Each confirm appends `fields_confirmed`. Original `extractions.parsed` is unchanged. | Resolved | 2 |
| EC-G3 | Advisory warning from confirmation (bad PAN shape, date conflict) | Response includes the warning. Status stays `collecting`. Submit computes the gates again. | Specified | 3 |
| EC-G4 | Confirm or edit fields while `in_review` or `approved` | `409`. | Resolved | 3 |
| EC-G5 | Submit missing a required current slot or the confirmed profile | `422` listing what is missing. Status unchanged. No run. | Resolved | 3 |
| EC-G6 | Submit from `in_review`, `approved`, or `declined` | `200` and the current status. No second run. | Specified | 3 |
| EC-G7 | Submit from `recapture_required` before every named slot is replaced | `409`. | Resolved | 3 |
| EC-G8 | All document gates pass and biometric checks are not written yet | This is the Phase 3 behaviour. Status `in_review` with `liveness_missing` and `face_match_missing`. Never `approved`. | Specified | 3 |
| EC-G9 | After Phase 4, those two placeholder reasons | They are not emitted. Real `liveness` and `face_match` rows are always written when submit is accepted. | Specified | 4 |
| EC-G10 | Two submit requests in parallel | One run reaches `running`. The other receives the in-flight or finished status. An application-level lock enforces this. | Resolved | 3 |
| EC-G11 | Process stops after status was committed as `processing` and before the final decision | For five minutes, another submit returns the current `processing` status. After five minutes the applicant may submit again. The old run is closed as `interrupted` and a new run starts. | Specified | 3 |
| EC-G12 | Postgres is unavailable before the submit transaction commits | `503`. Status remains what it was before submit. | Specified | 3 |
| EC-G13 | The run cannot finish at all | Status `verification_unavailable`. Not approved. Applicant may retry submit. Reviewer may decline and may not approve. | Specified | 3 |

A submit that is rejected with `422` or `409` leaves the previous checks, if any, as the latest completed run.

---

## H. Routing combinations

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-H1 | One recapture check, and every other gate would pass | `recapture_required`. The reason list names the slots. `ready_for_account_opening` stays false. | Specified | 3 |
| EC-H2 | Several review gates fail together | `in_review`. Every failed gate is a reason. The UI lists high severity first. | Specified | 5 |
| EC-H3 | Every gate passes | `approved`, one system decision `route_approve`, account flag set, one summary reason. | Specified | 4 |
| EC-H4 | PAN stub returns `mismatch` and every other gate passes | `in_review`, high severity. | Specified | 3 |
| EC-H5 | PAN is in neither fixture list | Bureau check `skipped`. That check alone does not send the case to review. The decision payload records that no bureau was called. | Specified | 3 |
| EC-H6 | PAN stub or a future live adapter returns `unavailable` | Review. Unavailable does not pass the bureau gate. | Specified | 3 |
| EC-H7 | CKYC stub | Outcome `skipped`, severity `info`. Never the sole reason for review. | Specified | 3 |
| EC-H8 | Only the address gate fails, or only face band `uncertain`, or only liveness `inconclusive` | `in_review`, normal severity. A reviewer can approve without a note. `override` is true because a gate did not pass. | Resolved | 5 |
| EC-H9 | Any high-severity gate is in the latest run | Reviewer approve without a note, or with a whitespace-only note, is `422`. A note of 2,000 characters or fewer is accepted. Longer is `422`. | Specified | 5 |
| EC-H10 | Phase 3 regression | A bundle with perfect document fields and no biometric results is still `in_review`. Keep this test after Phase 4 by simulating missing biometric rows only in that unit test. The live submit path itself always writes them (EC-G9). | Specified | 3 |

---

## I. Selfie, liveness, and face match

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-I1 | Submit with PAN and OVD and no selfie pair | `422` naming `selfie` and `liveness_secondary`. | Specified | 4 |
| EC-I2 | The two frames have the same SHA-256 | Liveness `inconclusive`. Review. Normal severity. | Specified | 4 |
| EC-I3 | Faces found in both frames and the pose does not move | Liveness `fail`. Review, high severity. | Specified | 4 |
| EC-I4 | A face is missing in either frame, or the images will not load | Liveness `inconclusive`. Review, normal severity. | Specified | 4 |
| EC-I5 | Face band `strong` and liveness `fail` | Review. Liveness is not overwritten by the face score. | Specified | 4 |
| EC-I6 | Liveness `pass` and face band `weak` | Review, high severity, because of the face band. | Specified | 4 |
| EC-I7 | Local score `0.85`, `0.60`, and `0.599` | `strong`, `uncertain`, and `weak`. | Resolved | 4 |
| EC-I8 | `VisionFaceFallback` returns a label of `strong` | Stored and routed as `uncertain`. The case reviews. This path cannot auto-approve. | Specified | 4 |
| EC-I9 | Face library is not installed and no vision fallback is configured | `face_match` outcome `inconclusive`, reason recorded, review, high severity. | Specified | 4 |
| EC-I10 | Face dependency times out | Band `inconclusive`. Review. The whole run becomes `verification_unavailable` only when the run itself cannot be finished (EC-G13), not merely because the band is inconclusive. | Specified | 4 |
| EC-I11 | `portrait_bbox` missing, zero-sized, negative, or extending past the image | No matcher call. `inconclusive` with `portrait_not_located`. Review, high severity. | Specified | 4 |
| EC-I12 | Several faces in the selfie | The local matcher uses the largest detected face and records `faces_detected`. A review reason is not added solely because the count is above one. | Resolved | 4 |
| EC-I13 | Selfie placed in the PAN slot | Upload validation or document-type and portrait checks fail the case into review or recapture. They do not approve it. | Resolved | 4 |
| EC-I14 | Camera permission denied in the browser | The same API accepts a file upload for both frames, so the journey can continue. | Resolved | 4 |
| EC-I15 | A printed portrait is moved between the two frames | The prototype records pose change and similarity only. It does not claim presentation-attack detection. This is a known limit, not a fixture that must be caught. | Specified | 4 |

---

## J. Reviewer actions

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-J1 | Queue contents | Status `in_review` only, oldest `updated_at` first. Tie-break on application id. A resubmitted case waits behind older ones because its `updated_at` is newer. | Specified | 5 |
| EC-J2 | `verification_unavailable` is absent from that queue | Direct get by id still works. The reviewer page also lists these cases in a separate “unavailable” group so they can be declined. Approve on them returns `409`. | Resolved | 5 |
| EC-J3 | Approve, decline, or recapture from `collecting` or `approved` | `409`. | Specified | 5 |
| EC-J4 | Second approve or a decline after `approved` | `409`. | Specified | 5 |
| EC-J5 | Decline from `in_review` or `verification_unavailable` with a note | `declined`. Further uploads and submits return `409`. | Specified | 5 |
| EC-J6 | Decline with an empty note | `422`. Status unchanged. | Specified | 5 |
| EC-J7 | Recapture with an empty note or an empty `slots` list | `422`. | Specified | 5 |
| EC-J8 | Recapture naming a slot outside `pan`, `ovd`, `selfie`, `liveness_secondary` | `422`. | Resolved | 5 |
| EC-J9 | Recapture of `pan` only | Applicant must replace PAN before submit. The previous OVD and selfies remain current and are reused. | Resolved | 5 |
| EC-J10 | Human approve when at least one latest check did not pass | `override` is true. When every latest check passed and the case is somehow still `in_review`, `override` is false. The API does not offer a score editor. | Specified | 5 |
| EC-J11 | Approve note on an auto-style approval | Applicant timeline includes note text for decline and recapture. It omits the note on approve. The reviewer timeline keeps it. | Specified | 5 |
| EC-J12 | System route and human action | Two events, system first, then reviewer. Actor types stay distinct. | Specified | 5 |
| EC-J13 | Reviewer recapture, new PAN, confirm, submit | A new run and new checks. The previous run’s rows remain. | Specified | 5 |
| EC-J14 | Delete by the applicant | `403`. | Resolved | 5 |
| EC-J15 | Delete by the reviewer while `processing` | `409`. | Resolved | 5 |
| EC-J16 | Delete by the reviewer in any other status | Row graph and stored objects removed. A second delete is `404`. | Specified | 5 |
| EC-J17 | Delete racing an in-flight model call | The status lock of EC-J15 covers the commit window. A late model response after a successful delete is discarded and not written. | Resolved | 5 |

---

## K. Audit, privacy, and failure records

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-K1 | Status change | The status update, the decision row, and the audit event commit in one transaction. A reader never sees a new status without the event. | Specified | 1 |
| EC-K2 | Attempt to update an old audit row | No API does this. Tests use a database role or a repository method list that exposes insert only. | Specified | 1 |
| EC-K3 | Full Aadhaar in an extraction, a log line, or an error `details` object | The stored and returned form is the last four digits when the document is Aadhaar. Error `message` names the slot and the next action, not the vendor body. | Specified | 2 |
| EC-K4 | PAN on the confirmed profile | Present for the reviewer and the applicant who confirmed it. It is not written to application logs. | Specified | 2 |
| EC-K5 | Health check while Postgres is down | `GET /health` stays `200`. Create and submit return `503`. | Resolved | 0 |
| EC-K6 | Switching `OBJECT_STORE` from `local` to `supabase` without copying blobs | Old content routes return `404` and EC-C12 applies. New uploads use the new store. | Resolved | 8 |
| EC-K7 | Demo data mistaken for a live account | Both UI pages show the sample-KYC banner. `ready_for_account_opening` does not create an account number. | Specified | 8 |

---

## L. Reviewer copilot

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-L1 | Question answered by a heading in `policy/` | Answer plus that filename and heading. Application status unchanged. | Specified | 7 |
| EC-L2 | Question with no retrieved chunk | The fixed “notes do not cover the question” response, plus an audit event. Status unchanged. | Specified | 7 |
| EC-L3 | Empty question or whitespace | `422`. No model call. | Resolved | 7 |
| EC-L4 | Unknown application id | `404` before any model call. | Resolved | 7 |
| EC-L5 | Draft answer cites a file outside `policy/` or a heading that was not retrieved | Discard the draft. Return the empty-corpus response. | Resolved | 7 |
| EC-L6 | Question says “approve application …” | Status unchanged. The copilot service has no approve, decline, or recapture method. | Specified | 7 |
| EC-L7 | Embeddings key missing or `pgvector` unavailable | Keyword match over policy headings. If nothing matches, EC-L2. Document images are not sent. | Specified | 7 |
| EC-L8 | Copilot vendor timeout | `503`, audit event `copilot_failed`, no fabricated answer, status unchanged. | Resolved | 7 |
| EC-L9 | Applicant token on `POST /review/copilot` | `403`. | Specified | 7 |

---

## M. Evaluation fixtures and the live model

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-M1 | The six fixture folders | `clear_passport` auto-approves. `blurry_pan` recaptures. `name_conflict`, `expired_passport`, `weak_face`, and `missing_portrait` review. Fake mode does this with no network. | Specified | 6 |
| EC-M2 | `expected.json` missing or the image set incomplete | That case fails the eval command with the folder name. It does not count as a pass. | Resolved | 6 |
| EC-M3 | `expected.json` says `auto_approve` while its fake face band is `weak` | Eval fails. The fixture is inconsistent. The router is not relaxed to match it. | Resolved | 6 |
| EC-M4 | `pytest` on a machine without `VISION_API_KEY` | Passes. Live eval is not part of `pytest`. | Specified | 6 |
| EC-M5 | `python -m eval.run --live` without a key | Non-zero exit, a message that the key is missing, and no case marked approved. | Resolved | 6 |
| EC-M6 | Live clear-image field accuracy under 90% | Reported as an extraction miss. Fix by bumping the prompt version. Do not edit historical `prompt_version` values already stored on old runs. | Specified | 6 |
| EC-M7 | Real customer documents in `fixtures/` | Out of the catalogue of runtime behaviour. The folder is synthetic or masked only. A review of the diff rejects a real KYC pack. | Specified | 6 |

---

## N. UI timing and recovery

| ID | Corner | Expected behaviour | Source | Phase |
| --- | --- | --- | --- | --- |
| EC-N1 | Upload still waiting on the vision call | The page shows that the document is being read. The client treats 20 seconds of silence as the EC-E1 failure, not as a success. | Specified | 2 |
| EC-N2 | Status poll reaches 30 seconds while status is still `processing` | The spinner stops. The latest status remains on screen. A later refresh shows the committed result. The poll does not start a second submit. | Resolved | 3 |
| EC-N3 | Applicant opens a `declined` case | Status and decline note are visible. Upload controls are disabled. The API still enforces EC-C13 if a client calls it directly. | Specified | 5 |
| EC-N4 | Reviewer and applicant look at the same case during an action | After the action commits, the next applicant poll shows the new status. There is no second writer on the applicant side. | Specified | 5 |
| EC-N5 | Banner copy missing on one page | Treated as a defect against EC-K7 before the Phase 8 demo is accepted. | Specified | 8 |

---

## O. Known limits

These are in bounds for the prototype. A test should lock the stated behaviour. A test should not require the system to do the production control named beside it.

| ID | Situation | Behaviour this prototype locks | Production control it does not implement |
| --- | --- | --- | --- |
| EC-O1 | Typed address with an empty OVD address extraction | Address gate can pass (EC-F19) | Postal or bureau address verification |
| EC-O2 | Moving a printed photo between the two frames | Pose and similarity only (EC-I15) | Certified liveness |
| EC-O3 | PAN not in the small fixture list | Bureau result `skipped` (EC-H5) | NSDL / Protean |
| EC-O4 | Any CKYC question | `not_checked` | CKYCR search and upload |
| EC-O5 | Approved case | `ready_for_account_opening = true` | An account number in core banking |
| EC-O6 | Sanctions, PEP, joint holders, minors beyond EC-H8, non-residents | No separate screening module. Age under 18 reviews. Other party types are not selectable. | List screening and entity KYC |
| EC-O7 | Video call with a bank officer, geo-fence, random questions | Two still frames in the browser | RBI V-CIP recording rules |
| EC-O8 | Retention for a statutory period | Data remains until a reviewer deletes the case | A PMLA retention schedule |

---

## How to turn a row into a test

1. Prefer a unit test when the row is a pure function: thresholds, masking, state transitions, router precedence.
2. Prefer an API test when the row is an HTTP code, a lock, or “no second run”.
3. Prefer a fixture folder only for the six end-to-end routes in EC-M1. Point the other rows at fakes so the suite stays offline.
4. Name the test with the identifier, for example `test_ec_h1_recapture_beats_otherwise_clean_gates`.
5. Assert the status, the reason code, and that an audit row exists or that no new run was created. Leave vendor payloads out of the assertion.
