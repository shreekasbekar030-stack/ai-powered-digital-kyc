# AI-Powered Digital KYC Verification System

**Status:** Working project context  
**Domain:** Retail banking — digital customer onboarding  
**Audience:** Product, engineering, compliance review, and anyone continuing this build  
**Last updated:** 25 November 2026

This file is the source of context for the project. Later design, implementation, and demo decisions should stay consistent with it. Where a detail is still open, it is listed under [Open questions](#open-questions) rather than treated as decided.

---

## 1. Project snapshot

A bank wants new customers to open a savings account from a phone or laptop, with identity checked in minutes and a complete audit trail left behind. Today that check is slow, manual, and uneven. This project builds a **digital Know Your Customer (KYC) verification system** that:

1. Collects consent, an identity document, and a live selfie.
2. Uses vision and language models to read the document, check that the fields agree, and compare the selfie with the photo on the document.
3. Approves straightforward cases automatically and sends uncertain cases to a human reviewer with a written reason.
4. Stores every decision, score, and reviewer action so compliance can reconstruct what happened.

The build is a **working prototype** for the NextLeap Generative AI cohort. It demonstrates the full customer and reviewer journey with realistic documents, model-assisted checks, and a review queue. Live connections to UIDAI, NSDL/Protean, CKYCR, and a core banking system are represented by clear adapter interfaces and simulated responses.

---

## 2. Background

Banks must identify and verify every customer before opening an account. In India that duty comes from the Prevention of Money Laundering Act (PMLA), the Reserve Bank of India (RBI) Master Direction on KYC, and related rules for video-based customer identification (V-CIP), Central KYC (CKYCR), and the Digital Personal Data Protection Act, 2023 (DPDP).

A typical digital onboarding attempt still breaks down in the same places:

- The customer photographs a PAN card and one Officially Valid Document (passport, driving licence, voter ID, or Aadhaar).
- An analyst, or a brittle rules engine, retypes the name, date of birth, document number, and address.
- Someone compares the selfie with the photograph on the document.
- Mismatches, glare, cropped edges, and expired documents land in a queue that can take hours or days.
- Many customers abandon the application before a decision.

The bank already has the regulatory obligation and the customer demand. What it lacks is a single flow that reads documents reliably, explains its confidence, and keeps a human in the loop where the evidence is weak.

---

## 3. The problem

**Customers drop off because onboarding feels like a branch visit on a phone.** They are asked to upload the same details more than once, wait without a status, and restart when a photo is rejected for a reason they cannot see.

**Operations spend analyst time on cases a model could clear.** Reviewers retype PAN numbers, squint at selfies, and apply checklist judgment that differs from person to person. Straight-through processing stays low because the system cannot tell a clean capture from a doubtful one.

**Compliance cannot always reconstruct a decision.** When a field was corrected, which score triggered review, or why an analyst approved an exception, the evidence is scattered across emails, shared drives, and core-banking notes.

**Fraud and error look similar at the point of capture.** A glare-struck photo, a name spelled differently across PAN and the address document, and a manipulated image all become “manual review,” with no ranked reason and no consistent threshold.

The project exists to close those four gaps for **new retail savings-account onboarding**.

---

## 4. Who is affected

| Person | What they need |
| --- | --- |
| **Applicant** | Finish KYC in one sitting, on a phone, and know whether the account can proceed. |
| **KYC analyst** | See the images, the extracted fields, the scores, and a short list of issues. Approve, request a recapture, or decline with a note. |
| **Compliance officer** | Trace consent, documents, model output, human override, and final status for any application. |
| **Onboarding product owner** | Measure completion, time to decision, auto-approval rate, and how often reviewers overturn the model. |
| **Branch staff** | Help a customer who started digitally and got stuck, using the same application record. |

The prototype serves the applicant and the analyst directly. Compliance and the product owner are served by the audit log and a small status dashboard. Branch assistance is the same record, opened by staff, and is in scope only as a read-and-resume path.

---

## 5. Goals

1. **One guided journey** from consent to a decision: approved, in review, recapture requested, or declined.
2. **Model-assisted reading** of PAN and one photo identity document, with the customer confirming every extracted field before submission.
3. **Face comparison** between the selfie and the document portrait, plus a simple liveness step so a still photo of a photo is harder to pass off as a live capture.
4. **Risk-based routing.** Clean, consistent applications can be auto-approved. Low image quality, field conflicts, weak face match, or expired documents go to review with explicit reasons.
5. **Reviewer workstation** that shows evidence and records the human decision.
6. **Auditability.** Consent text and timestamp, document hashes, extracted JSON, scores, prompts version, and reviewer actions are stored with the application.
7. **A demo that can run without production bureau access**, behind interfaces that a real PAN, CKYC, or core-banking adapter could later replace.

## 6. Success in the prototype

The prototype is successful when a reviewer can watch this happen end to end:

- An applicant grants consent, uploads a PAN image and an OVD image, takes a selfie, and confirms the read-back fields.
- The system returns field-level extraction, a face-match score, quality flags, and a decision of **approve** or **review**, each with reasons a non-engineer can read.
- An analyst opens the queue, inspects the same evidence, and records approve, recapture, or decline.
- The application timeline shows the model output and the human action separately.

Target demonstration numbers, measured on a labelled fixture set the project creates (not on live customers):

| Measure | Prototype target |
| --- | --- |
| Field extraction on clear PAN and OVD images | At least 90% of required fields correct |
| Decision time after the customer confirms fields | Under 30 seconds for the model stage |
| Every auto-approval and every review | At least one stored reason |
| Reviewer can finish a queued case | Without leaving the analyst screen |
| Audit record | Consent, files, extraction, scores, and decision present for every submitted case |

Production targets (straight-through rate, false-accept rate, handle time) are **not** claimed by the prototype. They are listed in [Measures the bank would track later](#measures-the-bank-would-track-later) so the design does not block them.

---

## 7. Customer journey

1. **Start.** The applicant chooses “Open a savings account” and sees what will be collected and why.
2. **Consent.** They accept a short notice: purpose (identity verification and account opening), what is collected (images, selfie, device time), how long the prototype retains it, and that a human may review the case. The application cannot continue without this acceptance.
3. **Identity.** They upload a PAN card image. The system checks that the image is readable enough to try extraction.
4. **Address and photo identity.** They upload one OVD: passport, driving licence, voter ID, or Aadhaar. For Aadhaar, the prototype accepts a **masked** image (first 8 digits hidden) or an offline XML/QR-style fixture. It does not call UIDAI.
5. **Read-back.** Extracted name, date of birth, gender if present, document numbers, and address are shown for correction. The applicant’s confirmation is what gets submitted, alongside the original extraction.
6. **Selfie and liveness.** They capture a selfie in the browser. A short challenge (for example, turn slightly or blink when prompted) is recorded as pass or fail with a confidence note. This is a prototype liveness check, not a certified biometric product.
7. **Checks.** The system compares names and dates across PAN, OVD, and the confirmed form; scores face similarity; flags expiry, missing fields, and poor quality.
8. **Result.**
   - **Approved** — evidence is consistent and scores clear the bar. The applicant sees a reference number.
   - **In review** — an analyst must decide. The applicant sees that the case is with the bank and the reference number.
   - **Recapture** — the image or selfie is unusable. The applicant is told which capture to repeat.
   - **Declined** — used when the reviewer, or a hard rule such as an expired document the applicant cannot replace, ends the case.
9. **Handoff.** An approved prototype application is marked ready for account opening. No real account is created.

## 8. Analyst journey

1. Sign in to a separate reviewer view.
2. Open the queue, sorted by oldest waiting case.
3. See documents, selfie, confirmed fields, original extraction, face score, quality flags, and the reasons the case was queued.
4. Approve, request recapture, or decline. A note is required for decline and for any approval that overrides a high-severity flag.
5. The customer-visible status updates, and the action is appended to the timeline.

---

## 9. What the system checks

### Documents in scope

| Document | Role in this project | Required fields to extract |
| --- | --- | --- |
| PAN card | Identity and tax identifier | Name, father’s name if printed, date of birth, PAN |
| Passport | OVD | Name, date of birth, passport number, expiry, nationality if visible |
| Driving licence | OVD | Name, date of birth, licence number, address if visible, validity |
| Voter ID | OVD | Name, voter ID number, address if visible |
| Aadhaar (masked image or offline fixture) | OVD | Name, date of birth or year of birth, gender, address, last 4 digits only |

The applicant submits **PAN plus one OVD**. If the OVD has no full address, the prototype still accepts it and flags address as incomplete for review rather than inventing an address.

### Automated checks

- **Capture quality.** Blur, very low resolution, heavy crop, or unreadable text produces a recapture outcome before any approval.
- **Document type.** The model states which document it believes it sees. A mismatch with what the applicant selected is a review reason.
- **Field extraction.** Each required field is returned with the text and a confidence indicator (high / medium / low).
- **Format checks.** PAN matches the standard pattern (five letters, four digits, one letter). Dates parse. A document with a printed expiry in the past is not auto-approved.
- **Cross-document agreement.** Name and date of birth on PAN, the OVD, and the confirmed form are compared. Minor spacing and abbreviation differences are explained; material conflicts go to review.
- **Face match.** Similarity between the selfie and the portrait on the OVD, reported as a score and a band (strong / uncertain / weak).
- **Liveness result.** Pass, fail, or inconclusive, stored separately from face match.
- **Risk routing.** Rules combine the flags into approve or review. The prototype does not auto-decline on model output alone. Decline is a human action, except when the applicant abandons the case.

### Routing rules (prototype defaults)

Auto-approve only when all of the following hold:

- Quality is acceptable on PAN, OVD, and selfie.
- Document type matches the applicant’s selection.
- Required fields are present and the applicant confirmed them.
- Name and date of birth agree across PAN and OVD.
- PAN format is valid and the OVD is not expired.
- Face match is strong and liveness passed.

Any miss sends the case to review with the specific failed conditions listed. Thresholds live in configuration so they can be tightened without a code change.

### Explicitly human decisions

- Overriding a weak face match or a name conflict.
- Declining an application.
- Treating an inconclusive liveness result as acceptable.
- Anything the model marks low confidence on a required identity field that the applicant did not correct.

---

## 10. AI in the product

Models assist verification. They do not replace the bank’s policy or the reviewer’s accountability.

| Capability | How it is used | What is stored |
| --- | --- | --- |
| Vision-language extraction | Read PAN and OVD images into a fixed JSON schema | Raw model JSON, schema version, model name |
| Document classification | Confirm the image is the document the applicant claimed | Predicted type and confidence |
| Consistency narrative | Short explanation of name, date, and number agreement for the reviewer | The paragraph shown in the queue |
| Face match | Compare selfie and document portrait | Score, band, model or library version |
| Liveness | Score the capture challenge | Pass / fail / inconclusive and the challenge used |
| Reviewer copilot (later slice) | Answer questions from the bank’s KYC checklist using retrieval over policy notes | Question, cited note, answer |

Guardrails for model use:

- Extraction is validated against a schema. Fields that fail validation are shown as missing, not guessed in the customer confirmation screen.
- The customer always sees and confirms identity fields before a decision.
- Auto-approval is a rule over structured flags, not a free-text “looks fine” from the model.
- Reviewer-facing explanations cite the flags. They are an aid, and the decision record stores the flags themselves.
- Prompts and model identifiers are versioned with the application so a past decision can be understood after a prompt change.
- Policy text for any copilot is limited to documents the project includes. The copilot does not invent regulatory citations.

The first build prioritises extraction, quality, face match, routing, and the reviewer screen. The policy copilot is a follow-on slice once the core journey works.

---

## 11. Compliance and trust boundaries

This prototype is an educational product that **behaves like** a careful KYC system. It is not a certified V-CIP deployment and must not be used on real customers.

Design choices that keep the prototype aligned with how a bank would have to behave:

- **Purpose limitation.** Images and biometrics are collected to verify identity for this application only.
- **Consent before capture.** The notice states purpose, categories of data, retention for the demo, and the possibility of human review.
- **Data minimisation.** Aadhaar numbers are stored only as last-four when a masked card or offline fixture is used. Full Aadhaar numbers are not required for the demo.
- **No silent model decline.** A model can withhold auto-approval. Ending an application as declined is recorded as a human decision with a note, aside from applicant abandonment.
- **Separation of duties in the record.** Model output and human action are different events.
- **Access split.** Applicants see their own case. Reviewers see the queue. The prototype uses distinct roles even if login is simple.
- **Retention.** Demo data lives in the project database until it is deleted. The product copy tells the user this is sample onboarding, not a live bank.
- **Secrets.** API keys and service credentials stay in environment variables and are never committed.

Production controls that the prototype only **describes**, and does not claim to implement: UIDAI licensing, CKYCR filing, PEN/NSDL PAN verification contracts, video recording standards for V-CIP, geo-tagging, certified liveness vendors, encryption-key management, and a formal record-retention schedule under PMLA.

---

## 12. System shape

The prototype is a small web application with a clear split, matching the cohort toolset.

```text
Applicant UI  ──►  API (FastAPI)  ──►  Verification workflow
Reviewer UI   ─┘         │                    │
                         │                    ├─ document understanding (vision LLM)
                         │                    ├─ face match and liveness
                         │                    └─ rules router
                         ▼
              Supabase (Postgres, storage, auth)
              applications, documents, extractions, decisions, audit events
```

| Layer | Choice for this project | Responsibility |
| --- | --- | --- |
| Applicant and reviewer UI | Streamlit first, or a small web front end if the journey needs a camera-native flow | Consent, upload, confirmation, status, review queue |
| API | FastAPI | Validation, file intake, workflow calls, role checks |
| Workflow | A single orchestrated pipeline (plain Python or LangGraph if branching warrants it) | Extraction → checks → route → persist |
| Models | A vision-capable API (Grok or equivalent) for documents; a dedicated face library or API for similarity | Read images and compare faces |
| Data | Supabase Postgres and storage | Applications, files, JSON results, audit events |
| Policy copilot (later) | Retrieval over a short KYC checklist in the repo | Ground reviewer answers in project notes |
| Deployment | Local demo first; Vercel or a simple host only after the local journey is solid | Share the demo |

**Application states:** `draft` → `submitted` → `processing` → `approved` | `in_review` | `recapture_required` → (`approved` | `declined` | back to capture).

**Audit events (minimum):** consent accepted, file stored, extraction completed, customer confirmed fields, face scored, liveness scored, routed, reviewer action, status changed.

External systems are **ports with fake adapters** in the prototype:

| Port | Prototype behaviour | Later real adapter |
| --- | --- | --- |
| PAN verification | Format check plus optional stub that returns “verified” for fixture PANs | NSDL / Protean |
| CKYC search | Returns “not checked in this prototype” | CKYCR |
| Account opening | Sets `ready_for_account_opening` on approval | Core banking |

---

## 13. Prototype boundaries

**In scope**

- Savings-account onboarding for one individual applicant (resident individual).
- English document images and English UI.
- PAN plus one OVD, selfie, and a basic liveness challenge.
- Customer confirmation of extracted fields.
- Rule-based approve versus review.
- Analyst queue with notes.
- Persistent audit trail in the project database.
- A small set of fixture images and expected JSON so extraction and routing can be checked again after changes.
- Sample data only. The UI says this is a demonstration.

**Out of scope for the prototype**

- Joint accounts, minors, non-residents, sole proprietors, and companies.
- Video KYC with a live bank officer, random question banks, geo-fencing, and call recording standards required for production V-CIP.
- Live Aadhaar e-KYC, PAN bureau calls, CKYC upload, sanctions/PEP list licensing, and core-banking account creation.
- Certified presentation-attack detection and any claim of regulatory sign-off.
- Ongoing KYC refresh, periodic review, and transaction monitoring.
- Native mobile apps. A mobile browser is enough.
- Training a custom OCR or face model from scratch. The project uses existing models and measures them on fixtures.

---

## 14. Measures the bank would track later

These are the production measures the design should be able to support. The prototype records the raw events; it does not need a full analytics product.

- Completion rate from consent to decision.
- Drop-off step (consent, PAN, OVD, selfie, confirmation).
- Share of submitted cases auto-approved.
- Median time from submit to decision, split by auto-approve and review.
- Analyst handle time per case.
- Override rate: reviewer decision differs from the route the rules suggested.
- Extraction field accuracy and face-match error bands on a held-out, consented test set.
- Recapture rate by reason.

False accepts (a bad case approved) matter more than false rejects (a good case sent to review). Routing defaults should prefer review when evidence is weak.

---

## 15. Risks to design for

| Risk | What the prototype does about it |
| --- | --- |
| The model invents a document number | Schema checks and format rules; unparsed fields stay empty; customer confirms the text |
| A clear photo of another person’s document plus a mismatched selfie is approved | Face match below the strong band always goes to review; auto-approve requires a strong band and passed liveness |
| Reviewers trust the paragraph and ignore the images | The queue shows images and structured flags first; the narrative is secondary |
| Prompt or model changes make old cases inexplicable | Model name and prompt version stored on each extraction |
| Demo data is mistaken for a live onboarding | Persistent banner that this is sample KYC and creates no bank account |
| Full identity numbers end up in git or logs | Fixtures use synthetic or masked values; secrets stay in the environment; logs store application ids, not document bodies |
| Scope grows into a core-banking build | Account opening remains a status flag behind an adapter |

---

## 16. Assumptions

- Applicants can use a camera and upload JPEG or PNG images.
- Fixture documents are synthetic, masked, or otherwise safe to store in the project. No real customer KYC pack is committed.
- Reviewer login can be a simple shared demo role for the cohort, with the authorization boundary still expressed in the API.
- English is sufficient for the UI and for document reading in the demo.
- One case belongs to one natural person.
- Network access to a vision model API is available during extraction. If it is not, the pipeline returns a clear “verification unavailable” state and does not approve the case.

---

## 17. Delivery context

This project is the banking build inside the NextLeap Generative AI bootcamp. The cohort tools that fit this system are Cursor for implementation, FastAPI for the service, Supabase for data and files, a vision-capable model API for document reading, LangChain or LangGraph if the workflow needs an explicit agent graph, and Streamlit or a hosted front end for the demo.

Suggested build order:

1. Application record, consent, upload, and status — no model yet.
2. Document extraction into the schema, plus customer confirmation.
3. Quality, format, and cross-field rules, with approve versus review.
4. Selfie, face match, and liveness flag folded into the same rules.
5. Analyst queue and audit timeline.
6. Fixture checks for a handful of clear, blurry, mismatched, and expired cases.
7. Optional policy copilot for the reviewer.

Each slice should leave the journey demoable. A later slice must not remove the audit events or the human override from earlier slices.

---

## 18. Glossary

| Term | Meaning in this project |
| --- | --- |
| **KYC** | Know Your Customer. The bank’s process for identifying the applicant and verifying that the evidence belongs to them. |
| **OVD** | Officially Valid Document accepted as identity and address evidence. Here: passport, driving licence, voter ID, or Aadhaar. |
| **PAN** | Permanent Account Number. Collected alongside the OVD. |
| **V-CIP** | Video-based Customer Identification Process described by RBI. The prototype borrows the idea of a live capture plus checks. It does not implement production V-CIP. |
| **CKYCR** | Central KYC Registry. Out of scope except as an adapter stub. |
| **DPDP** | Digital Personal Data Protection Act, 2023. Informs consent, purpose, and minimisation in the demo. |
| **Straight-through** | An application approved by rules without an analyst. |
| **Recapture** | The applicant must submit a specific image or selfie again. |
| **Face match** | Similarity between the live selfie and the portrait printed on the OVD. |
| **Liveness** | A check that the selfie capture was a live person responding to a prompt during this session. |

---

## 19. Open questions

These are unresolved on purpose. Implementation should pick the default in the right-hand column until a later decision changes it.

| Question | Default until decided |
| --- | --- |
| Streamlit or a separate web UI for the camera step? | Start with the simplest UI that can upload and, if needed, capture a selfie in the browser. |
| Which vision model reads documents? | One vision-capable API, named in configuration, behind a single extraction function. |
| Numeric face-match cutoff for “strong”? | Set from the fixture set once face match runs; until then, only a clearly separated high band auto-approves, and everything else is review. |
| Does the analyst need login, or is a demo switcher enough? | Role flag on the API (`applicant` vs `reviewer`) from the first reviewer slice. |
| Where are files kept for the cohort demo? | Supabase storage if credentials exist; local disk only as a development fallback, never as the documented production path. |

---

## 20. One-sentence brief

Help a bank verify a new savings-account customer from a document photo and a live selfie, approve only the cases the evidence supports, and send everything else to a reviewer with the images, the fields, and the reasons still attached.
