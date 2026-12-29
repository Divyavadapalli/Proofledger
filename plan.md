# ProofLedger — Sprint Readiness Plan (RPI Phase 2)

> **Date:** 2026-12-28  
> **Goal:** Make the existing ProofLedger v1.0 MVP cleanly deployable, live-verified with the event-provided Google account, and demo-ready for Gemini 4 Sprints, Hyderabad Edition with the **smallest practical set of changes**.  
> **Non-Goal:** Do not rewrite existing extraction, matching, evidence graph, reconciliation, or review logic.

## Current Baseline vs. Proposed Sprint Work

- **Already Complete (Preserve As-Is):** Two-stage Gemini extraction (`POST /documents/extract`), deterministic matching/graph/reconciliation/review APIs, 5-screen React workbench, `ProvenanceDrawer`, Demo Fixture mode, offline test suites (documented as passing; to be re-verified in Milestone 4).
- **Proposed Critical Path (Smallest Changes Below):** Live Gemini account check → minimal backend CORS + containerization → frontend container config → Cloud Run deployment → E2E verification & demo rehearsal.
- **Explicitly Deferred Stretch Items (Only After Critical Path Is Live):** Google Cloud Storage PDF persistence, Google Cloud SQL `ReviewDecisionRepository` implementation, auth via `get_reviewer_context()`, append-only `REVOKE`/`SUPERSEDE` events, bounding-box provenance, AI Studio prompt eval suite beyond Synthetic Case 2.

---

## 1. Deployment Architecture (Recommended Minimal Option)

**Two lightweight Cloud Run services, keeping existing API contracts & tests intact:**

1. **`proofledger-backend` (FastAPI + Uvicorn):**
   - `python:3.12-slim` container installing `backend/requirements.txt`, running `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}`.
   - Keeps `GET /` returning `WelcomeResponse` (zero break to `test_health.py`).
   - Adds optional env-configured `CORSMiddleware` (`PROOFLEDGER_CORS_ORIGINS`, default empty/disabled locally so dev stays identical).
   - Reads `GEMINI_API_KEY` from **Secret Manager** and `GEMINI_MODEL` from Cloud Run env var.
2. **`proofledger-frontend` (Static Vite SPA + Nginx):**
   - Multi-stage build: `node:22-alpine` (`npm ci && npm run build` with `VITE_API_BASE_URL` = backend Cloud Run URL) → `nginx:alpine` listening on `$PORT` with SPA fallback (`try_files $uri /index.html`).
   - Zero Gemini keys or secrets in the frontend bundle.

*Why not single-container FastAPI static hosting?* Serving `index.html` at `/` conflicts with `GET /` JSON asserted in `test_health.py`, and running Nginx + Uvicorn together in one container adds process-supervision complexity for no sprint benefit.

---

## 2. Minimal Milestones & Acceptance Criteria

### Milestone 1 — Live Gemini API Verification (Event Google Account)
- **Changes:** None to code or dependencies (config/env check only).
- **Tasks:**
  1. Generate or confirm an AI Studio Gemini API key under the event-provided Google account (verify whether API key or Vertex AI is mandated).
  2. Set `GEMINI_API_KEY` and `GEMINI_MODEL` in local `backend/.env` (never print, commit, or paste the key).
  3. Confirm configured model (currently documented as `gemini-3.5-flash`) is available and check RPM/RPD quota (note: Synthetic Case 2 uses **6 calls** per upload: 1 segmentation + 5 slice extractions).
  4. Run one live `POST /documents/extract` against `tests/fixtures/synthetic_transaction_case_2.pdf` and verify schema v2.0 output, 5 segments, remapped source pages 1–5, and `is_bank_confirmed=false` on payer payment advices.
- **Acceptance Criteria:**
  - Live `/documents/extract` returns `HTTP 200` with `schema_version: "2.0"`, `document_count: 5`, no unassigned pages, and valid page-level provenance.
  - Zero API keys logged, printed, or committed.
  - If `429` or `404` model errors occur, model/quota issue is documented and resolved before deployment.

### Milestone 2 — Minimal Production Packaging & CORS Config
- **Smallest Code/Config Changes:**
  1. `backend/app/config.py`: add optional `cors_origins: str = ""` (`PROOFLEDGER_CORS_ORIGINS`, comma-separated).
  2. `backend/app/main.py`: mount `CORSMiddleware` only when `cors_origins` is non-empty (exact origin list, no `*` with credentials).
  3. Add `backend/Dockerfile` (`python:3.12-slim`, non-root user, `requirements.txt`, binds `0.0.0.0:${PORT:-8080}`) and `backend/.dockerignore` (exclude `.env`, `.env.*`, `.venv`, `__pycache__`, `.pytest_cache`, `tests`, `.git`).
  4. Add `frontend/Dockerfile` (multi-stage Node 22 build accepting build-arg `VITE_API_BASE_URL` → Nginx serving `dist/` on `${PORT:-8080}` with SPA fallback) and `frontend/.dockerignore` (exclude `node_modules`, `dist`, `.env`, `.git`).
  5. Update `backend/.env.example` (if desired; never real keys) documenting `PROOFLEDGER_CORS_ORIGINS`.
- **Acceptance Criteria:**
  - Local `backend` pytest suite passes (confirming `GET /` and existing endpoints unchanged, plus a small test verifying `CORSMiddleware` only activates when configured).
  - Local `frontend` `npm test`, `npm run typecheck`, and `npm run build` pass.
  - Both Docker images build cleanly locally (`docker build`) and respond to `GET /health` (`backend`) and `GET /` (`frontend`) when run locally with `PORT=8080` and no `.env` copied into the image.

### Milestone 3 — Google Cloud Run Deployment (Requires Explicit User Approval & Billing/IAM Ready)
- **Prerequisite:** Install/authenticate `gcloud` CLI with the event-provided Google account (or run in Cloud Shell), confirm GCP project ID, region (e.g., `asia-south1` Mumbai for Hyderabad latency), and billing/credits status.
- **Tasks:**
  1. Store `GEMINI_API_KEY` in **Secret Manager** (e.g., `proofledger-gemini-api-key`). Do not pass via CLI plaintext env vars.
  2. Grant a dedicated runtime service account only `roles/secretmanager.secretAccessor` on that secret.
  3. Deploy `proofledger-backend` from `backend/`:
     - `--region asia-south1`, `--memory 1Gi`, `--cpu 1`, `--timeout 300s`, `--concurrency 4`
     - `--min-instances 0`, `--max-instances 2`
     - `--set-secrets GEMINI_API_KEY=proofledger-gemini-api-key:latest`
     - `--set-env-vars PROOFLEDGER_ENVIRONMENT=production,GEMINI_MODEL=<verified-model>`
  4. Deploy `proofledger-frontend` from `frontend/` passing `VITE_API_BASE_URL=<backend-url>` at build time, `--memory 256Mi`, `--min-instances 0`, `--max-instances 2`.
  5. Update `proofledger-backend` env var `PROOFLEDGER_CORS_ORIGINS=<frontend-url>`.
  6. Configure a GCP budget alert for cost guardrails.
- **Acceptance Criteria:**
  - `GET <backend-url>/health` returns `200 OK` with `"environment": "production"`.
  - `<frontend-url>` loads the workbench, displays **API Online**, and passes CORS preflight without browser console errors.
  - Cloud Run logs confirm zero secret values emitted; `max-instances=2` and `min-instances=0` are set.
  - Service accounts and Secret Manager bindings follow least privilege.

### Milestone 4 — End-to-End Testing & Demo Verification
- **Tasks:**
  1. **Offline Regression Suite:** Re-run full backend `pytest -v` and frontend `npm test`, `npm run typecheck`, `npm run build` in the target runtime environment (Python 3.12 + Node 22).
  2. **Deployed Demo Fixture Walkthrough (no Gemini quota spent):** Load Synthetic Case 2 Demo Fixture → verify `DEMO FIXTURE ACTIVE` badge, `txn_1` PO + Invoice confirmed, non-tax invoice disclaimer, 3 unmatched docs, `ProvenanceDrawer`, confirm `doc_3` (Delivery Challan) via 2-step UI, reject `doc_5` (Buyer Email), verify audit trail and updated Reconciliation report.
  3. **Deployed Live PDF Upload Walkthrough:** Upload `tests/fixtures/synthetic_transaction_case_2.pdf` → verify live 5-stage pipeline, `Live Upload` badge, 5 extracted docs, `ProvenanceDrawer` embedded PDF `#page=N` preview, and confirm/reject behavior.
  4. **Negative / Guardrail Smoke Checks:** Reject non-PDF (`415`), confirm invalid/stale fingerprint behavior works via existing tests, and verify error UI if backend/Gemini returns `429`/`503`.
  5. **Demo Runbook:** Keep Demo Fixture mode ready as a transparent fallback if venue Wi-Fi or Gemini `429` quota spikes during judging; use only synthetic PDFs.
- **Acceptance Criteria:**
  - Both Demo Fixture mode and Live Upload mode succeed end-to-end against the deployed Cloud Run backend.
  - Zero fabricated balances, zero silent auto-merges, and visible distinction between `Live Upload` and `DEMO FIXTURE ACTIVE`.
  - Known v1.0 limitations (stateless session, unauthenticated reviewer, no DB persistence, synthetic-only demo data) are accurately stated in pitch/Q&A.

### Milestone 5 — Optional Post-Core Sprint Stretch (Only If Time Remains)
- Add a clean AI Studio prompt evaluation note comparing 2–3 prompt/model runs on synthetic fixtures.
- Implement `ReviewDecisionRepository` with Cloud SQL (PostgreSQL) **or** Firestore + GCS PDF storage, starting strictly behind the existing `ReviewDecisionRepository` protocol and `get_reviewer_context()` dependency.
- Note: Do **not** start Milestone 5 until Milestones 1–4 are verified and stable.
