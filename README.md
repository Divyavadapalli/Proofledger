# ProofLedger

ProofLedger is an AI-assisted, evidence-based financial reconciliation platform built for Indian MSMEs and suppliers.

Rather than guessing payable balances or issuing opaque automated verdicts, ProofLedger extracts structured evidence from multi-document PDFs with strict page- and field-level provenance, normalises and matches documents deterministically, builds a traceable Transaction Evidence Graph, flags factual discrepancies and missing supporting artefacts, and puts humans in control of ambiguous candidate links.

---

## Architecture Overview

ProofLedger consists of a stateless FastAPI backend (`backend/`) and a React + TypeScript + Vite workbench (`frontend/`):

1. **Multi-Document PDF Extraction (`POST /documents/extract`, Schema v2.0; persistent route `POST /transactions/{id}/documents/extract`)**
   - Validates `.pdf` extension, MIME type, PDF signature, structure, page limit (30 pages), and size limit (15 MB). Authenticated uploads are stored in a private organisation-scoped GCS bucket, with object identifiers and SHA-256 metadata in PostgreSQL; stateless development compatibility uploads remain in memory.
   - Detects logical document boundaries via Gemini (`google-genai`), slices per-document pages in memory, and extracts structured evidence with 1-indexed source-page provenance and atomic failure semantics.
2. **Evidence Normalisation & Deterministic Cross-Document Matching (`POST /documents/match`, Schema v1.0)**
   - Deterministically normalises references, unambiguous dates, unambiguous ISO currencies (never guessing `$` as USD), `Decimal` quantities/amounts, and parties while preserving raw values.
   - Links documents strictly on exact canonical explicit references (PO, invoice, challan, payment UTR) with party/cross-PO conflict guards. Matching party names, dates, or amounts alone never auto-merge documents.
3. **Transaction Evidence Graph (`POST /documents/evidence-graph`, Schema v1.0)**
   - Models transaction nodes, matched and unmatched document nodes, direct primary vs. reported secondary evidence nodes, unresolved contradiction/uncertainty nodes, and confirmed vs. candidate edges.
   - Strictly separates `confirmed_linked`, `supplied_but_unlinked`, and `not_supplied` evidence.
4. **Evidence-Based Reconciliation Engine (`POST /documents/reconcile`, Schema v1.0)**
   - Compares commercial PO/invoice terms (explicitly distinguishing invoice presence from tax-invoice validity), delivery dispatch/receipt/lots/damaged/handwritten quantities, payer-side payment advices vs. confirmed bank settlements, request-wide global duplicate UTRs, and provisional holds vs. approved deductions.
   - Keeps unmatched documents strictly inside `unresolved_evidence` and never computes a final payable amount or legal/accounting verdict.
5. **Human-in-the-Loop Review Workflow (`POST /documents/review/queue`, `POST /documents/review/decide`, and persistent transaction review routes, Schema v1.0)**
   - Lists unmatched documents and deterministic, stable candidate links with structured supporting signals (`reference`, `party`, `date`, `amount`, `quantity`, `currency`, `other`).
   - Enforces authenticated immutable confirm/reject decisions, PostgreSQL persistence, SHA-256 stale-state protection (`HTTP 409`), untrusted decision-history replay validation, separation of automatic explicit-reference links from human-confirmed links, and automatic backend regeneration of the Evidence Graph and Reconciliation Report.
6. **Frontend Workbench (`frontend/`)**
   - Firebase email/password sign-in and organisation selection; five screens (`Upload & Pipeline`, `Transaction Overview`, `Reconciliation`, `Discrepancies`, `Human Review`) plus a universal slide-over **Source & Provenance Inspector** (with in-browser PDF page preview via short-lived signed URLs for previously saved documents).
   - Proxies `/api/*` directly to FastAPI during development (`vite.config.ts`) so backend contracts remain untouched.

---

## Project Structure

```text
proofledger/
├── backend/                     # FastAPI API, Gemini v2.0 extractor, deterministic matching/graph/reconciliation/review engines
├── frontend/                    # React 19 + TypeScript + Vite + Tailwind CSS v4 workbench
├── tests/fixtures/              # Synthetic multi-document PDF test fixture (synthetic_transaction_case_2.pdf)
├── docs/                        # Architecture & domain notes
├── README.md
└── .gitignore
```

---

## Prerequisites

- **Python 3.12+** (backend)
- **Node.js 22+** and **npm 10+** (frontend)
- **Google Gemini API Key** (required only for live `POST /documents/extract` PDF extraction; deterministic Demo Fixture mode and all automated tests run completely offline without Gemini calls)

---

## Installation

### 1. Backend Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell (use the Windows-specific dependency file because `uvloop` is not available):

```powershell
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-windows.txt
```

### 2. Frontend Setup

```bash
cd frontend
npm install
```

On Windows, run the same commands in PowerShell from `frontend` (`npm ci` is preferred when using
the checked-in lockfile).

---

## Environment Variable Configuration

### Backend (`backend/.env` — excluded from Git)

Create `backend/.env` for live PDF extraction (never commit secrets):

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-helium
```

Optional runtime settings (prefixed with `PROOFLEDGER_`):

| Variable | Default | Description |
| --- | --- | --- |
| `PROOFLEDGER_APP_NAME` | `ProofLedger API` | Service display name |
| `PROOFLEDGER_APP_VERSION` | `0.1.0` | API version |
| `PROOFLEDGER_ENVIRONMENT` | `development` | Runtime environment (`development`, `staging`, `production`) |
| `PROOFLEDGER_DEBUG` | `false` | Enable FastAPI debug mode |
| `PROOFLEDGER_HOST` | `127.0.0.1` | Bind host |
| `PROOFLEDGER_PORT` | `8000` | Bind port |
| `PROOFLEDGER_LOG_LEVEL` | `INFO` | Application log level |

### Frontend (Optional)

| Variable | Default | Description |
| --- | --- | --- |
| `PROOFLEDGER_BACKEND_URL` | `http://127.0.0.1:8000` | Target backend URL used by the Vite `/api` proxy in `frontend/vite.config.ts` |
| `VITE_API_BASE_URL` | `/api` | Base URL used by the typed frontend API client (`frontend/src/api/client.ts`) |

### ProofLedger v2 persistent mode

When `PROOFLEDGER_DATABASE_URL` is set, all legacy stateless document/matching/review endpoints
return `401`; use the authenticated workflow endpoints through the frontend. Firebase ID tokens
are verified by Firebase Admin, and every resource lookup is scoped to the selected organisation.
For local development, use Application Default Credentials (`gcloud auth application-default
login`) for Firebase Admin and GCS. No service-account key belongs in the repository.

| Variable | Required | Description |
| --- | --- | --- |
| `PROOFLEDGER_DATABASE_URL` | Yes | SQLAlchemy PostgreSQL URL, e.g. `postgresql+psycopg://...`; Cloud SQL Auth Proxy/connector configuration may be used in place of public IP access |
| `PROOFLEDGER_FIREBASE_PROJECT_ID` | Yes | Firebase project used to verify ID tokens |
| `PROOFLEDGER_GCS_BUCKET` | Yes | Existing private bucket name; public access prevention and uniform bucket-level access must be enabled |
| `PROOFLEDGER_CORS_ORIGINS` | Yes in browser production | Comma-separated exact frontend origins; wildcard is rejected in production |
| `PROOFLEDGER_SIGNED_URL_TTL_SECONDS` | No | Signed document read URL lifetime (60–900 seconds; default 300) |
| `PROOFLEDGER_EXTRACTION_REQUESTS_PER_MINUTE` | No | Per-process/user extraction request limit (default 5; shared distributed rate limiting is recommended at scale) |
| `PROOFLEDGER_GEMINI_TIMEOUT_MS` | No | Per-call Gemini timeout in milliseconds (default 90,000; maximum 180,000) |
| `GEMINI_API_KEY` | Yes for extraction | Inject through Secret Manager in production |
| `GEMINI_MODEL` | Yes for extraction | Explicit supported Gemini model |
| `VITE_FIREBASE_API_KEY` | Frontend build | Firebase web API key (Firebase web configuration, not an Admin credential) |
| `VITE_FIREBASE_AUTH_DOMAIN` | Frontend build | Firebase Authentication domain |
| `VITE_FIREBASE_PROJECT_ID` | Frontend build | Same Firebase project as backend verification |
| `VITE_FIREBASE_APP_ID` | Frontend build | Firebase web app ID |

### Persistent mode operations and APIs

- Create/list organisation: `POST /organisations`, `GET /organisations`.
- Create/list/reopen transaction: `POST /transactions`, `GET /transactions`,
  `GET /transactions/{id}`. Mutations are idempotent when the caller supplies an
  `Idempotency-Key`.
- Upload + extract: `POST /transactions/{id}/documents/extract` with multipart PDF; PDFs remain
  private in GCS. SHA-256 duplicate uploads within a transaction return the existing extraction.
- Match/reconcile/review: `POST /transactions/{id}/match`, `/reconcile`,
  `GET /transactions/{id}/review-queue`, `POST /transactions/{id}/review-decisions`.
- Read access: `GET /documents/{id}/signed-url` after Firebase and organisation membership checks.
  URLs are V4 GET URLs and short-lived; they are bearer capabilities while valid.
- Audit history: `GET /audit-events`; PostgreSQL triggers reject ordinary `UPDATE`/`DELETE` on
  audit events and review decisions. This is append-only at the database layer, not a
  cryptographically tamper-evident system.
- `GET /health` is liveness. Configure Cloud Run startup/liveness against `/health` and readiness
  against `/ready`, which checks PostgreSQL when persistent mode is configured.

Run database migrations before deploying the backend:

```powershell
Set-Location backend
$env:PROOFLEDGER_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST:5432/proofledger"
.\.venv\Scripts\alembic.exe upgrade head
```

PostgreSQL is required in production. SQLite is used only by integration tests and is not an
equivalent deployment configuration. Configure TLS/private networking or the Cloud SQL connector
for database transport; never place raw production database credentials in source control.

---

## Running Both Servers Locally

Open two terminals:

**Terminal 1 — Start FastAPI Backend (`http://127.0.0.1:8000`):**

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

**Terminal 2 — Start Vite Frontend (`http://127.0.0.1:5173`):**

```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

The Vite dev server proxies all `/api/*` requests directly to `http://127.0.0.1:8000/*`.

### Running the authenticated persistent v2 workflow locally (Windows PowerShell)

1. Start local PostgreSQL and create a `proofledger` database. Configure an existing GCS bucket
   with uniform bucket-level access and public access prevention. Enable Firebase Authentication
   email/password and add `localhost` to Firebase authorized domains.
2. Sign in to Google Cloud locally using ADC; no service-account JSON file is required:
   ```powershell
   gcloud auth application-default login
   ```
3. In the backend terminal set configuration and migrate:
   ```powershell
   Set-Location backend
   .\.venv\Scripts\Activate.ps1
   $env:PROOFLEDGER_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/proofledger"
   $env:PROOFLEDGER_FIREBASE_PROJECT_ID = "YOUR_FIREBASE_PROJECT_ID"
   $env:PROOFLEDGER_GCS_BUCKET = "YOUR_PRIVATE_BUCKET"
   $env:PROOFLEDGER_CORS_ORIGINS = "http://127.0.0.1:5173"
   $env:GEMINI_API_KEY = "YOUR_GEMINI_KEY"
   $env:GEMINI_MODEL = "gemini-helium"
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
   ```
4. In a second PowerShell terminal set Firebase web-client config and start Vite:
   ```powershell
   Set-Location frontend
   $env:VITE_FIREBASE_API_KEY = "YOUR_FIREBASE_WEB_API_KEY"
   $env:VITE_FIREBASE_AUTH_DOMAIN = "YOUR_PROJECT.firebaseapp.com"
   $env:VITE_FIREBASE_PROJECT_ID = "YOUR_FIREBASE_PROJECT_ID"
   $env:VITE_FIREBASE_APP_ID = "YOUR_FIREBASE_WEB_APP_ID"
   npm run dev -- --host 127.0.0.1 --port 5173
   ```
5. Visit `http://127.0.0.1:5173`, sign in, create/select an organisation, then upload or load the
   synthetic fixture. The persistent flow is enabled only when the PostgreSQL, Firebase and GCS
   variables are configured. Use environment variables or an ignored local `.env`; never check
   secrets into Git.

---

## Running Automated Tests & Builds

### Backend Offline Test Suite (Pytest)

```bash
cd backend
.venv/bin/python -m pytest -v
```

On Windows: `.\backend\.venv\Scripts\python.exe -m pytest -v` from the repository root.

### Frontend Tests, Type-Check & Production Build

```bash
cd frontend
npm test
npm run typecheck
npm run build
```

On Windows, run those `npm` commands from `frontend`.

---

## Demonstrating Synthetic Case 2

ProofLedger includes a 5-page synthetic transaction fixture (`tests/fixtures/synthetic_transaction_case_2.pdf`) containing a Purchase Order (`MAS/PO/26-1187`), non-tax Supplier Invoice (`DFC/INV/26-204`), unreferenced Delivery Challan & Warehouse Receipt (`DFC/DC/26-091`), unreferenced Payment Advice Records (two payer-side UTRs), and an unreferenced Buyer Accounts Email (provisional INR 12,000 hold).

You can demonstrate it in two visibly distinct modes:

### Option A — Synthetic Demo Fixture Mode (No Gemini API Calls Required)
1. Start both FastAPI and Vite and open `http://127.0.0.1:5173`.
2. Confirm the top bar shows **API Online**.
3. Click **Run Synthetic Case 2 Fixture**. This loads the actual captured v2.0 extraction (`frontend/src/fixtures/synthetic_case_2_extraction.json`) and executes it live against FastAPI's deterministic endpoints (`/match` → `/evidence-graph` → `/reconcile` → `/review/queue`). A persistent **DEMO FIXTURE ACTIVE** banner stays visible.
4. Walk through **2. Overview** (`txn_1` with PO + Invoice confirmed, Delivery + Payment `Supplied — Unlinked`, Valid Tax Invoice `Not Supplied`, and 3 unmatched documents), **3. Reconciliation**, and **4. Discrepancies** (click any provenance chip to open the **Source & Provenance Inspector**).
5. Open **5. Human Review**:
   - Confirm `cand:doc_to_txn:bundle_1:doc_3->txn_1` (Delivery Challan) via the explicit two-step confirmation panel. Observe `DFC/DC/26-091` move into Confirmed Delivery (`2,000` dispatched, `1,850` received, `20` damaged, Lot B pending, handwritten `1,780` unverified) while Payment Advice and Buyer Email remain unmatched.
   - Reject `cand:doc_to_txn:bundle_1:doc_5->txn_1` (Buyer Email) and verify it moves out of pending suggestions into **Rejected Candidates** and **Decision Audit History**.

### Option B — Live PDF Upload Mode (Uses Configured Gemini API Key)
1. Ensure `GEMINI_API_KEY` and `GEMINI_MODEL` are configured in `backend/.env`.
2. On **1. Upload**, upload `tests/fixtures/synthetic_transaction_case_2.pdf` (or any multi-document MSME PDFs ≤ 15 MB).
3. Watch the live 5-stage pipeline progress (`Live Upload` badge active). Uploaded PDFs also unlock the in-browser PDF page preview inside the **Source & Provenance Inspector** drawer.

---

## Current Limitations (v2 implementation)

- **Configuration-dependent v2 persistence**: The authenticated persistent workflow requires PostgreSQL, Firebase Authentication and a private GCS bucket. The original anonymous demo/stateless routes remain available only when persistent mode is not configured and the environment is not production.
- **Audit log is not cryptographically tamper-evident**: PostgreSQL triggers reject ordinary updates/deletes to audit and review rows. Database owner/superuser access can bypass operational controls; no hash-chain or external immutable sink is implemented.
- **Concurrency and rate limiting**: Extraction admission controls and duplicate protection are process-local; use a shared limiter/queue and distributed idempotency coordination before multi-instance high-volume production.
- **No payable balances or legal/accounting verdicts**: Reconciliation reports traceable comparisons, discrepancies, and gaps without computing a final payable amount or settlement determination.
- **No Payable Balances or Legal/Accounting Verdicts**: By design, Reconciliation Engine v1.0 reports traceable comparisons, discrepancies, and open evidence gaps without computing a final payable amount or settlement determination.
- **Dev-Only Frontend Audit Notices**: `npm audit` currently flags 3 advisories exclusively in dev-only Vitest test runner packages (`vitest`, `@vitest/mocker`, `tinypool`); zero production runtime dependencies are affected.

---

## Deploying to Google Cloud Run (Two-Service Architecture)

ProofLedger deploys as two separate Cloud Run services (`proofledger-backend` and `proofledger-frontend`).
The following is a preparation guide; no deployment is run by this task.

1. **Provision services and secrets**: create the Cloud SQL PostgreSQL instance/database, private
   GCS bucket, Firebase project/providers, Artifact Registry repository, and Secret Manager secrets
   `proofledger-gemini-api-key` and `proofledger-database-url`. Set Firebase authorized domains
   after frontend URL is known.
2. **Build and push the backend image** (do not pass secrets as build arguments):
   ```bash
   docker build -t REGION-docker.pkg.dev/PROJECT_ID/proofledger/backend:latest ./backend
   docker push REGION-docker.pkg.dev/PROJECT_ID/proofledger/backend:latest
   ```
3. **Run the Alembic upgrade** as a controlled one-off job before deploying the backend service:
   ```bash
   gcloud run jobs deploy proofledger-migrate \
     --image REGION-docker.pkg.dev/PROJECT_ID/proofledger/backend:latest \
     --region asia-south1 --add-cloudsql-instances PROJECT_ID:REGION:INSTANCE \
     --set-secrets PROOFLEDGER_DATABASE_URL=proofledger-database-url:latest \
     --command alembic --args upgrade,head
   gcloud run jobs execute proofledger-migrate --region asia-south1 --wait
   ```
4. **Deploy `proofledger-backend`** with the Cloud SQL connection. A Cloud SQL socket URL stored in Secret Manager can be `postgresql+psycopg://USER:PASSWORD@/DATABASE?host=/cloudsql/PROJECT_ID:REGION:INSTANCE`.
   ```bash
   gcloud run deploy proofledger-backend \
     --image REGION-docker.pkg.dev/PROJECT_ID/proofledger/backend:latest \
     --region asia-south1 --add-cloudsql-instances PROJECT_ID:REGION:INSTANCE \
     --memory 2Gi --cpu 2 --timeout 300s --concurrency 2 \
     --min-instances 0 --max-instances 3 \
     --set-secrets GEMINI_API_KEY=proofledger-gemini-api-key:latest,PROOFLEDGER_DATABASE_URL=proofledger-database-url:latest \
     --set-env-vars PROOFLEDGER_ENVIRONMENT=production,GEMINI_MODEL=gemini-helium,PROOFLEDGER_FIREBASE_PROJECT_ID=YOUR_FIREBASE_PROJECT_ID,PROOFLEDGER_GCS_BUCKET=YOUR_PRIVATE_BUCKET,PROOFLEDGER_CORS_ORIGINS=https://YOUR_FRONTEND_CLOUD_RUN_URL \
     --allow-unauthenticated
   ```
   Configure startup/liveness probes against `/health`; `/ready` is a DB-aware endpoint for external readiness monitoring and returns 503 if PostgreSQL is not ready.
5. **Build and deploy `proofledger-frontend`** passing the backend Cloud Run URL and Firebase web configuration as build args (web config is public client configuration, not an Admin credential):
   ```bash
   docker build -t REGION-docker.pkg.dev/PROJECT_ID/proofledger/frontend:latest \
     --build-arg VITE_API_BASE_URL=https://YOUR_BACKEND_CLOUD_RUN_URL \
     --build-arg VITE_FIREBASE_API_KEY=YOUR_FIREBASE_WEB_API_KEY \
     --build-arg VITE_FIREBASE_AUTH_DOMAIN=YOUR_PROJECT.firebaseapp.com \
     --build-arg VITE_FIREBASE_PROJECT_ID=YOUR_FIREBASE_PROJECT_ID \
     --build-arg VITE_FIREBASE_APP_ID=YOUR_FIREBASE_WEB_APP_ID \
     ./frontend
   ```
   ```bash
   docker push REGION-docker.pkg.dev/PROJECT_ID/proofledger/frontend:latest
   gcloud run deploy proofledger-frontend \
     --image REGION-docker.pkg.dev/PROJECT_ID/proofledger/frontend:latest \
     --region asia-south1 --memory 256Mi --cpu 1 --concurrency 80 \
     --min-instances 0 --max-instances 3 --allow-unauthenticated
   ```
   Firebase Authentication controls user access; the backend Cloud Run ingress must accept browser requests.
6. **Allow the frontend origin on `proofledger-backend`** (the full frontend Cloud Run HTTPS origin, no path):
   ```bash
   gcloud run services update proofledger-backend \
     --region asia-south1 \
     --update-env-vars PROOFLEDGER_CORS_ORIGINS=https://YOUR_FRONTEND_CLOUD_RUN_URL
   ```
7. **Configure Firebase Authentication**: enable email/password, register the frontend Cloud Run origin in Firebase authorized domains, and ensure frontend/backend Firebase project IDs match. If the browser PDF viewer requires cross-origin range access, configure the GCS bucket CORS policy to allow `GET` from the exact frontend origin; signed URLs remain private bearer URLs and expire after at most 15 minutes.

Suggested starting resource sizing is backend 2 GiB/2 vCPU, concurrency 2 and timeout 300s due to in-memory PDF handling and extraction; frontend 256 MiB/1 vCPU and concurrency 80. Load test representative 15 MB / 30-page PDFs and tune autoscaling limits, rate limits and memory based on measured use. Cloud Run deployment is intentionally not executed by this implementation.
