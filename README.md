# KATHAN — From Statement to Verifiable Evidence

AI-assisted investigation support through claim-centric digital evidence correlation.

KATHAN breaks witness and suspect statements into individual, time-bound **claims** and checks each claim against digital records: call detail records (CDR), GPS, Wi-Fi logs, device activity and CCTV metadata. For every claim it shows which records are relevant, **why** they are relevant, and what remains uncertain. An investigator then reviews each finding.

### Guiding principles

- KATHAN is an **investigation-support tool, not a judge**. It never declares anyone guilty or innocent, or a statement false.
- A device's location does not prove who carried it. A call record does not prove who made the call.
- Potential contradictions are **leads for human review**, never proven facts.
- Original files are preserved unchanged, with a SHA-256 hash, and every finding links back to its source records.
- Source records, AI interpretations, the deterministic fallback and synthetic demo data are always labelled.
- This is not a certified forensic tool. Human review and professional forensic examination remain essential.

## Features

| Area | What it does |
|---|---|
| **Sign-up / sign-in** | Investigators register with Investigator ID, name, email and a password, and confirm the email once with a 6-digit code. After that they sign in with their email or Investigator ID and password. An emailed code is still available to reset a forgotten password, or to sign in instead. Signing out ends the session on the server |
| **Overview** | Live metrics, cases awaiting review, recent activity |
| **Cases** | Create, list and open cases. Each case workspace has these tabs: Overview, Statements, Evidence, Claims, Analysis, Timeline, Evidence Map, Reports, Activity |
| **Case access** | Only the owner and the investigators they add can see a case. Roles: **Viewer** (read only), **Analyst** (+ upload evidence, run analysis, review findings, reports), **Editor** (+ case details, statements, claims), **Owner** (+ manage access, transfer ownership, change the Case ID, permanently delete). Optionally, the owner can share a case with **all verified investigators**, who can then read it but not change it; they find it under **Shared with me** in Cases. Enforced by the server on every request and recorded in the audit log |
| **Case status** | Active, Under review, Solved or Archived, colour-coded everywhere, with filters on the Cases page. Only an investigator changes it: marking a case Solved needs an explicit confirmation, and the analysis never changes the status. Cases can also be marked Urgent by hand. Every change is in the audit log |
| **Archiving a case** | An Editor or the owner can archive a solved case. It moves to **Archived cases** with every record kept, is read-only, and can be restored |
| **Holds** | A legal or investigation hold stops a case from being permanently deleted. An Editor or the owner can place one; only the owner can release it, with their password |
| **Permanent deletion** | Owner only, for a solved or archived case with no hold, once `CASE_RETENTION_DAYS` (default 30) have passed since it was solved. It takes the account password and then a separate final confirmation, and removes the case, its records and its files. A case created by mistake or only for testing can be deleted at once, with a written reason, if it was never shared, has no report and no hold. The audit log is always kept |
| **People** | Each person in a case has a role (Complainant, Victim, Witness, Person of interest, Other) and an optional photograph (JPG, PNG or WEBP, up to 5 MB). The uploader must confirm permission to use it. KATHAN keeps a cleaned copy: turned upright, location and camera details removed, at most 1024 px. Photographs are shown only to members of the case, never through a public link, and appear in the case overview, the Evidence Map and the PDF report; without one, initials are shown |
| **Statements** | Pasted text, `.txt` and `.pdf` (text extracted), and audio/video. When speech-to-text is configured, recordings are sent to OpenAI and the transcript is marked "not checked yet" until an investigator compares it with the recording. Otherwise the transcript is entered manually. Transcription is never faked |
| **Claim extraction** | An LLM (OpenAI or Gemini) with a strict, validated JSON schema. Without a key, a **clearly labelled deterministic demonstration fallback** is used. Claims can be edited, added and confirmed by the investigator |
| **Evidence Vault** | Upload CSV/JSON records (calls, GPS, Wi-Fi, device activity, CCTV, other). Records are parsed into normalised rows; originals are kept and hashed |
| **Evidence integrity and chain of custody** | Open an evidence item to see the SHA-256 hash recorded at upload. **Verify Integrity** re-reads the stored original and compares: *Verified*, *Mismatch*, or *Unavailable* if the check could not be completed. Below it is the history of the file: uploaded, viewed (repeat views within 15 minutes count once), downloaded, checked, each with the investigator and time. These are audit log entries, which the database refuses to change or delete. A matching hash shows the file has not changed since upload, not that it was authentic before that or collected lawfully |
| **Correcting evidence** | An Analyst, Editor or the owner can edit an item's title, description, category and source period without touching the file. **Replace File** adds the correct file as a new version, after a reason and a confirmation. The earlier version keeps its file, hash, records and custody history and can still be opened. Lists, timeline, reports and new analysis runs use the current version; earlier findings keep citing the version they were based on |
| **CCTV video** | Upload MP4 video (up to 200 MB) under **CCTV / video**. It is stored unchanged and hashed, never analysed. CCTV metadata rows whose `video_filename` matches the video's file name are listed beside the player; clicking one, or the event on the timeline, plays the video from its `offset_seconds` |
| **Analysis** | A deterministic rules engine (`rules-1.1`; no AI decides matches). Each claim gets a status: **Consistent**, **Potential Contradiction**, **Insufficient Evidence** or **Unverifiable**. Each finding shows the claim and its records side by side, with the reasoning and limitations. Investigator review options: Reviewed / Accepted for further investigation / Dismissed / Requires additional evidence |
| **Timeline** | Claims and records in one lane per source, at their exact time in the case timezone. Zoom from hours to seconds (events too close together are grouped with a count), show one person, shade the time after a claim, and **Replay timeline** to see events appear in order. Claims without a stated time are left out |
| **Evidence Map** | A board with three columns: people, claims and related evidence, joined by pinned strings. Click a person to see only their claims, or search and filter claims by finding. Only the selected claim's strings are drawn, and only its own statement and records are listed, each with its file, time and **View Source**. A side panel gives the original words, the finding, why each link exists, its limitations and the review status. Every link shows its basis: recorded, investigator-confirmed, system-derived or AI-suggested |
| **Reports** | A 13-section PDF snapshot, hashed and labelled "investigation-support, not certified forensic" |
| **Audit Log** | An append-only log of every upload, extraction, edit, analysis run, review and report |

## Tech stack

- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS 4, Radix primitives (shadcn-style components), React Router, Axios, React Flow (`@xyflow/react`), Lucide icons, Sonner, Vitest, oxlint
- **Backend:** FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, PostgreSQL 17, Pandas, pypdf, ReportLab, httpx, PyJWT, Pytest
- **Runtime:** Docker Compose. Everything runs in containers, so Node.js and Python are **not** needed on your computer

## Quick start

You only need **Docker Desktop**.

```bash
cp .env.example .env          # first time only. Then edit .env:
                              #   SECRET_KEY, POSTGRES_PASSWORD (and SMTP_* for email codes)
docker volume create kathan_pgdata   # first time only: the database's protected storage
docker compose up -d --build  # db + backend + frontend
```

Open **http://localhost:5173**, choose **Create New Account**, and enter an Investigator ID, your name, your email and a password. Type the 6-digit code you receive to finish. Next time, sign in with your email or Investigator ID and password.

Accounts created before passwords were added have none yet: choose **Sign in with an email code instead**, then set a password in **Settings**.

> Email not set up yet? In development, KATHAN prints the code to the backend log instead of sending it, and says so on screen:
> `docker compose logs backend | grep "EMAIL NOT CONFIGURED"`

When the backend starts, it runs the database migrations and seeds the synthetic demo case automatically. API docs are at http://localhost:8000/docs.

```bash
docker compose ps                 # all three services should be running
docker compose logs -f backend    # follow backend logs
docker compose down               # stop (data is kept)
docker compose down -v            # same, and also deletes the frontend packages. The database is protected and kept
```

The database lives in the Docker volume `kathan_pgdata`, marked *external* so that no `docker compose` command can delete it by accident. To erase all KATHAN data on purpose (this cannot be undone): `docker compose down && docker volume rm kathan_pgdata`.

## Email sign-in codes (Gmail)

Emailed one-time codes confirm a new account, reset a forgotten password, and let investigators sign in without a password. To send real emails with a Gmail account:

1. Turn on **2-Step Verification** for the Google account.
2. Create an **App Password** at https://myaccount.google.com/apppasswords (16 characters).
3. In `.env`, set:
   ```
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USERNAME=your.address@gmail.com
   SMTP_PASSWORD=the-16-character-app-password
   ```
4. Run `docker compose up -d --force-recreate backend`.

Codes expire after 5 minutes and work only once. After 5 wrong tries the code is locked, a new code can be requested after 60 seconds, and only a keyed hash of each code is stored. Every sign-up and sign-in appears in the Audit Log. When `APP_ENV=production`, the server refuses to fall back to the log.

Passwords must have at least 10 characters and must not contain the investigator's name, email or ID. Only a salted hash is stored (PBKDF2-SHA256, 600,000 rounds). After 5 wrong passwords in a row, password sign-in for that account pauses for 15 minutes (an emailed code still works), and online one network can make at most 60 password attempts an hour. Changing or resetting a password signs the account out on every other device.

## Configuring AI services (optional)

KATHAN works fully without any API key: claim extraction uses the labelled demonstration fallback, and audio/video need a manual transcript. To enable the AI features, set these values in `.env` and run `docker compose up -d` again:

| Feature | `.env` entries |
|---|---|
| Claim extraction with OpenAI | `LLM_PROVIDER=openai`, `OPENAI_API_KEY=...`, optionally `OPENAI_MODEL` (default `gpt-4.1-mini`) |
| Claim extraction with Gemini | `LLM_PROVIDER=gemini`, `GEMINI_API_KEY=...`, optionally `GEMINI_MODEL` (default `gemini-2.5-flash`) |
| Audio/video transcription | `STT_PROVIDER=openai`, `OPENAI_API_KEY=...`, optionally `OPENAI_STT_MODEL` (default `whisper-1`) |

Speech-to-text accepts MP3, WAV, M4A, OGG, FLAC, MP4 and WEBM up to 25 MB. Other recordings (AAC, MOV, MKV) are stored, but need converting first or a typed transcript. A recording that already has text is never transcribed again, so corrections cannot be lost.

These are paid APIs, billed to your own account. Uploading a recording or extracting claims sends that recording or statement to the provider, so only use them for material you are allowed to share. **Settings** in the app shows which services are active. Keys are never sent to the browser.

## Running KATHAN online

The steps above are for your own computer. To put KATHAN on the internet, use the separate production setup: [docker-compose.prod.yml](docker-compose.prod.yml). It has its own database and storage, builds the app once instead of running development servers, sets up HTTPS automatically, and keeps the database and backend unreachable from outside.

**You need:** a Linux server with Docker (2 GB of memory is a sensible minimum), and a domain name whose DNS record points to that server. Ports 80 and 443 must be open. Some hosting companies block outgoing email (port 587); ask before you choose one, because nobody can sign in without the emailed codes.

On the server, in the project folder:

```bash
cp .env.production.example .env.production    # then fill in every required value
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

Then open `https://your-domain`.

- Fill in `.env.production` **before** the first start. The database keeps the password it was first created with.
- KATHAN refuses to start online with placeholder secrets, without email, or without `ALLOWED_EMAIL_DOMAINS`. The reason is in the log: `docker compose -f docker-compose.prod.yml --env-file .env.production logs backend`.
- `ALLOWED_EMAIL_DOMAINS` takes domains and single addresses, e.g. `police.gov.in,asha@gmail.com`. With `*`, strangers can sign up and use your paid OpenAI key. Set a monthly spending limit in your OpenAI account either way.
- One network can request at most 30 codes per hour. If another proxy (such as Cloudflare) is placed in front of KATHAN, all visitors share that limit.
- If an AI key is set, the first start uses it once to prepare the synthetic demo case.

**Back up** the database and the uploaded files together, and copy both files to another computer:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > kathan-db.dump
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T backend tar -C /workspace/storage -cf - . > kathan-files.tar
```

**Restore** on a new, empty server (after filling in `.env.production`). This replaces whatever is in that server's database:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d db     # wait about 10 seconds
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T db sh -c 'pg_restore --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < kathan-db.dump
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm -T --no-deps backend tar -C /workspace/storage -xf - < kathan-files.tar
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

## Demo walkthrough: CASE-2026-001 "The Midnight Contradiction"

All demo data is **synthetic** and marked that way everywhere. It lives in [sample_data/](sample_data/).

1. **Cases → CASE-2026-001.** Vikram (complainant) reports a threatening call and a masked person at his gate. Arjun (subject) states that he reached home at about 11:00 PM, switched off his phone, and did not contact Vikram.
2. **Statements / Claims.** Both statements have already been split into claims by the demonstration fallback (labelled).
3. **Evidence.** Five synthetic sources: device activity, GPS, CDR, Wi-Fi and CCTV metadata (23 records).
4. **Analysis → Run analysis.** Expect:
   - *Potential contradiction*: "did not contact Vikram" vs an outgoing call at 00:07:22, with GPS records near Vikram's residence as context
   - *Consistent*: arrival home at 22:58:41 (supported by Wi-Fi) and the phone shutdown at 23:15:04, with later device activity shown as context, not as a contradiction
   - *Unverifiable*: the "masked person" claim. The CCTV metadata cannot identify anyone
5. Open a finding, compare the claim and records side by side, and record a review decision.
6. Then view the **Timeline** and **Evidence Map**, and generate a **PDF report**.

To reset the demo case to its original state (this deletes only the synthetic demo case):

```bash
docker compose exec backend python -m app.seed --reset
```

If the owner of a case can no longer sign in, a server administrator can give the case to another registered investigator (this is recorded in the audit log):

```bash
docker compose exec backend python -m app.assign_owner CASE-ID INVESTIGATOR-ID
```

Accounts are not verified when they sign up. Once you have checked who an investigator is, mark the account as verified (add `--remove` to undo it). They can then read every case shared with all verified investigators:

```bash
docker compose exec backend python -m app.verify_investigator INVESTIGATOR-ID
```

## Testing

```bash
docker compose exec backend python -m pytest -q -p no:cacheprovider         # backend (261 tests)
docker compose run --rm --no-deps frontend sh -c 'npm run lint && npm run build && npm test'
```

The backend tests use a separate `kathan_db_test` database and temporary storage, so they never touch your data.

## Project structure

```
KATHAN/
├── backend/app/
│   ├── api/routes/      HTTP endpoints (auth, cases, statements, evidence, analysis, workspace)
│   ├── services/        Business logic (cases, evidence, analysis, timeline, network, reports, audit…)
│   ├── ai/              LLM providers, prompt, JSON schema, demonstration fallback, transcription
│   ├── correlation/     Deterministic rules engine
│   ├── evidence/        CSV/JSON parsers and normalisation
│   ├── reports/         PDF generation (ReportLab)
│   ├── models/ schemas/ Database models and API schemas
│   └── seed.py          Synthetic demo case
├── backend/alembic/     Database migrations
├── backend/tests/       Pytest tests
├── frontend/src/
│   ├── features/        One folder per area (auth, cases, statements, claims, evidence, analysis,
│   │                    timeline, network, reports, audit, settings, dashboard)
│   ├── components/      Shared UI components
│   ├── layouts/         App shell and navigation
│   └── lib/ hooks/ types/
├── sample_data/         SYNTHETIC demo files only
├── storage/             Uploaded originals and reports (never committed)
├── docker-compose.yml       Runs KATHAN on your computer
└── docker-compose.prod.yml  Runs KATHAN on an online server
```

## Known limitations

- Correlation uses rules and time/distance tolerances. It does not "understand" evidence, and findings are only as good as the imported records.
- Device-to-person and number-to-person associations are taken from the case setup; KATHAN does not verify them.
- Wi-Fi records give no coordinates, so they support claims only through the investigator-named network (e.g. "home").
- Without an LLM key, claim extraction uses simple sentence patterns. Review the claims before running analysis.
- Only claims about the speaker are compared automatically. Claims about other people or objects, and negated arrivals, departures and phone on/off events, are marked Unverifiable for manual review.
- A person's photograph is a reference picture, not evidence: only the cleaned copy is kept. Put photographs that are evidence in the Evidence Vault, where originals are preserved and hashed.
- The synthetic demonstration case is shared with every investigator (as Editor). All other cases are private to their members.
- Case IDs are unique across the whole system, so trying to reuse one shows that it is taken (but nothing about the case).
- Anyone with an email address can create an account unless `ALLOWED_EMAIL_DOMAINS` is set in `.env`.
- Scanned (image-only) PDFs are not OCR'd; enter the text manually.
- Machine transcripts can contain mistakes, or words nobody said, especially with noise or silence. They must be checked against the recording.
- `docker-compose.yml` runs development servers and is only for your own computer. Use `docker-compose.prod.yml` online.
- The production setup was tested on one computer with a local HTTPS certificate, not yet on a public server with a real domain.
