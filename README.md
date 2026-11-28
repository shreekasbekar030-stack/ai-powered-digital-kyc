# AI-Powered Digital KYC Verification System

Sample digital KYC for a savings-account application. An applicant accepts consent, stores a PAN, a passport or other identity document, a straight selfie, and a second frame, confirms the fields, and submits. A reviewer can approve, ask for a new photo, or decline. Approval sets `ready_for_account_opening`. It does not open a bank account, and it does not call UIDAI, NSDL, CKYC, or a core banking system.

Both screens show: "This is sample KYC. It does not open a bank account." The liveness step is a demo head-turn, not a certified biometric product.

## What you need

Python 3.11 or newer, and Postgres 15. Docker is the usual way to get Postgres. A local Postgres with database `kyc`, user `kyc`, and password `kyc` works too.

`pip install -r requirements.txt` installs `opencv-python-headless==5.1.0.95`. On Windows, if that install fails to build, install the same pin directly:

```text
pip install opencv-python-headless==5.1.0.95
```

If OpenCV still cannot be imported, image quality and the demo liveness check return unavailable or inconclusive. The case goes to a person. It does not approve.

## Local sequence

From the repository root:

```text
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
docker compose up -d
python -m app.db.apply
uvicorn app.main:app --port 8000
```

`python -m app.db.apply` applies `app/db/schema.sql` to `DATABASE_URL`. Health does not need the database: `GET http://127.0.0.1:8000/health` returns `{ "status": "ok" }`.

In a second terminal, with the virtual environment active:

```text
set API_BASE_URL=http://127.0.0.1:8000
streamlit run ui/app.py
```

On macOS or Linux, activate with `source .venv/bin/activate`, copy the env file with `cp .env.example .env`, and export the API address with `export API_BASE_URL=http://127.0.0.1:8000`.

If port 8000 is already taken, start uvicorn on a free port and set `API_BASE_URL` to that same address.

The same journey is also served by the API, with no second process: http://127.0.0.1:8000/app/ for the applicant and http://127.0.0.1:8000/app/reviewer.html for the reviewer. The access token and reviewer key stay in the browser session. The pages only call the API.

Postgres from `docker-compose.yml` listens on `localhost:5432`. The password `kyc` is for this local database only.

### `.env`

Keep secrets in `.env`. It is gitignored.

- `DATABASE_URL=postgresql://kyc:kyc@localhost:5432/kyc`
- `OBJECT_STORE=local` until you choose Supabase below
- `REVIEWER_API_KEY=local-demo-reviewer`, or any other local value you will type on the reviewer page
- `VISION_API_KEY` or `GROQ_API_KEY` for Groq document reading. An empty key still starts the API. Extraction then fails closed and the applicant types the fields. Tests do not call Groq.
- `FACE_MATCHER=vision_fallback` is the default. That path cannot auto-approve. `FACE_MATCHER=local` uses the on-device matcher when OpenCV imports.

## Applicant session

Open http://127.0.0.1:8501/ . The sidebar also has Applicant and Reviewer.

1. Choose **Open a savings account**. The reference and the access token stay in this browser session.
2. Read the consent notice, check the box, and continue.
3. Store a PAN image, choose Passport (or another identity document), and store that image. A sharp image is one whose long edge is at least 800 pixels.
4. In **Read fields**, change one value that the model read, or type the fields when nothing was read. Save them. A change from a read value is marked edited.
5. Under **Liveness**, capture a straight selfie and a second frame after "Turn slightly to your left." The caption says this check is a demo. Image files in the expander work the same way. The two frames must be different images.
6. Submit. The page polls for up to 30 seconds.
7. If the status is `approved`, the page shows the reference and `ready_for_account_opening`. That flag does not open an account.
8. If the status is `in_review`, continue on the reviewer page.

## Reviewer session

Open http://127.0.0.1:8501/reviewer in a separate browser session. Enter the same value as `REVIEWER_API_KEY` and choose **Use this key**.

The counts are cases by status, the share of completed runs routed to approve, the share of reviewer approvals that override a check, the median completed-run time, and recapture checks by slot. An applicant token cannot open this page.

1. Open the queued case. High-severity reasons are listed first. There is no score editor.
2. Approve needs a note when any check is high severity. Decline and Request recapture always need a note. Recapture also needs the slots to replace.
3. The timeline under the case is oldest first, labelled system or reviewer.
4. After approval, the applicant page shows the reference and `ready_for_account_opening` is true.
5. To force a recapture, use **Request recapture** on a case that is still `in_review`, then return to the applicant page, store a new photo for the named slot, and submit again.
6. Decline a different case. The applicant page says further uploads are closed, and a new image for that case is rejected.

The policy copilot under the timeline answers from `policy/` and cites the file and heading. It cannot approve, decline, or recapture, and it does not send document images to a model.

## Delete demo data

On an open reviewer case, **Delete this sample case** removes that case, its rows, and its stored images.

The same call from a terminal, with the case id from the page:

```text
curl -X DELETE -H "X-Reviewer-Key: local-demo-reviewer" http://127.0.0.1:8000/api/applications/{id}
```

This does not drop the schema. To wipe every local case, connect to the `kyc` database and run `TRUNCATE applications CASCADE;`, then delete the files under `.local-data/`.

## Hosting

Run this only after the local journey above works, including recapture and decline.

- One process runs the API. A second process runs Streamlit.
- `VISION_API_KEY`, `EMBEDDINGS_API_KEY`, `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `REVIEWER_API_KEY` stay on the API host. Streamlit only needs `API_BASE_URL`.
- Set `OBJECT_STORE=supabase`, plus `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`, to store images in the private bucket `kyc-documents`. The database schema does not change. With those values empty, a storage call fails closed.
- Submit stays inside the API request. There is no background worker.

## Tests

```text
pytest
python -m eval.run --fake
```

`python -m eval.run --live` calls Groq and is not part of pytest. An empty vision key fails closed and cannot auto-approve. The images under `fixtures/cases` are synthetic.
