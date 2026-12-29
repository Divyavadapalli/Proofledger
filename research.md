# ProofLedger — Research (RPI Phase 1)

> **Date:** 2026-12-28  
> **Event:** Gemini 4 Sprints, Hyderabad Edition  
> **Inspected Project Root:** `c:\Users\Divya\OneDrive\Documents\proofledger\proofledger` (README/docs reference `/home/antigravity/proofledger` as the original Linux path)  
> **Inspection Scope:** Source code, `README.md`, `docs/architecture_explanation.md`, `docs/judge_qa.md`, outer sprint PDFs (`ProofLedger- Gemini 4 Sprints.pdf`, `ProofLedger.pdf`, `ProofLedger_Explainer_Deck.pdf`), configs, and test files. No application code, dependencies, or cloud resources were modified.

## Verification & Environment Caveats

- **Git history unavailable here:** `.git/` exists with `hooks`, `info`, `objects`, `refs`, `config`, `description`, and `HEAD`, but `git log` / `git status` returned `not a git repository`, `.git/HEAD` and `.git/config` returned access denied, and `.git/logs/HEAD` is absent.
- **Secrets not read:** `backend/.env` exists (access denied in this environment and excluded by `.gitignore`). No API key values were viewed, printed, or copied.
- **Tests not re-run in this session:** `backend/.venv/Scripts/python.exe` execution was denied by the environment, `frontend/node_modules` is not installed locally, and `gcloud` CLI is not installed. Test counts quoted below (**101 backend pytest**, **23 frontend Vitest**, live Synthetic Case 2 run) are **documented in `docs/`** rather than re-verified in this turn.
- **Local runtimes observed:** system `python` 3.8.10 (repo requires 3.12+; venv exists), `node` v24.12.0, `npm` 11.6.2, `docker.exe` present.

---

## 1. Purpose & Target Users

- **Purpose:** AI-assisted, evidence-based financial reconciliation platform that turns fragmented multi-document PDF bundles into a traceable evidence trail—showing what matches, what conflicts, what is unverified, and what supporting proof is missing.
- **Target Users:** Indian MSME suppliers, accounts-receivable/finance managers, proprietors, and Chartered Accountants reconciling buyer remittances against POs, invoices, challans, payment advices, and emails.
- **Core Design Rule:** Strict boundary between **probabilistic perception (Gemini)** and **deterministic Python reasoning**. ProofLedger deliberately **withholds final payable balances and legal/accounting verdicts** in v1.0.

---

## 2. Current Architecture & Technology Stack

| Layer | Technology | Status |
| --- | --- | --- |
| Backend API | Python 3.12+ (documented), FastAPI `0.168.0`, Pydantic `2.14.4`, `pydantic-settings 2.16.4`, Uvicorn `0.56.0` (`uvloop` Linux-only in `requirements.txt`, omitted in `requirements-windows.txt`) | **Implemented** |
| PDF Processing | `pypdf 7.3.1` (in-memory validation & page slicing via `io.BytesIO`, zero disk writes) | **Implemented** |
| AI SDK | `google-genai 3.9.0` (`google-auth 2.63.5`) | **Implemented** |
| Frontend | React 19, TypeScript `5.8.2`, Vite `6.2.0`, Tailwind CSS `v4.1.0`, Vitest `3.0.8` | **Implemented** |
| Persistence / Auth / Cloud | None (stateless in-memory browser session; `ReviewDecisionRepository` protocol & `get_reviewer_context()` stub exist) | **Proposed / Not Yet Implemented** |
| Container / IaC | No `Dockerfile`, `.dockerignore`, `cloudbuild.yaml`, or deployment scripts | **Missing** |

---

## 3. Existing Gemini Integration & Extraction Pipeline

Implemented in `backend/app/services/gemini_service.py` (`GeminiDocumentExtractor`), `backend/app/api/documents.py`, and `backend/app/utils/pdf_utils.py`:

- **Auth & Config (`backend/app/config.py`):** Reads `GEMINI_API_KEY` (`SecretStr`) and `GEMINI_MODEL` via `validation_alias` from environment or `backend/.env`. No hardcoded keys; `model` must match `^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$`. `README.md` and `frontend/src/fixtures/synthetic_case_2_extraction.json` reference `gemini-3.5-flash`.
- **Upload Guards:** `.pdf` suffix + `application/pdf` MIME (`415`), streamed 1 MB chunks capped at `15 MB` (`413`), `%PDF-` magic header, non-encrypted, readable page tree (`400`), max `30` pages (`422`).
- **Stage 1 — Segmentation (`_segment_pdf`):** Sends full PDF bytes (`types.Part.from_bytes`) at `temperature=0.0` with `response_schema=RawPdfSegmentation`. Deterministically validates page bounds, rejects duplicates/unmarked overlaps, warns on `shares_page_with_other_documents=True`, creates fallback `unknown` segments for unassigned pages, and caps at `20` logical documents (`422`).
- **Stage 2 — Page-Sliced Extraction (`_extract_single_segment`):** Slices each segment in memory via `slice_pdf_pages()` and calls Gemini with `DocumentExtractionPayload` (`temperature=0.0`, `ThreadPoolExecutor` with `gemini_max_concurrency=3`) using **atomic failure semantics** per PDF.
- **Safety & Provenance Guards:**
  - `remap_slice_page()` maps slice-relative page numbers back to original PDF pages; out-of-range values fail with `HTTP 502`.
  - Resets `is_bank_confirmed=False` if Gemini marks `payer_payment_advice` (or `payment_advice` with `unknown` source) as bank-confirmed.
  - Retries **only** transient `503`/`UNAVAILABLE` once (`0.5s` delay). `429`/`RESOURCE_EXHAUSTED` maps immediately to `HTTP 429` without retry. Auth/model/schema failures map to `HTTP 502`. Missing config maps to `HTTP 500`.

---

## 4. Existing Backend, Frontend & Core Engines

### Backend (`backend/app/`) — Zero LLM calls & zero DB writes after `/extract`
- **`GET /` & `GET /health` (`main.py`):** Welcome JSON (`test_health.py` asserts `GET /` returns `WelcomeResponse`) and health probe. No `CORSMiddleware` mounted.
- **`POST /documents/match` (`normalisation_service.py`, `matching_service.py`):** Preserves raw + canonical dual values; refuses to guess ambiguous dates (`05/06/2026`) or symbols (`$`, `Rs.`); uses `Decimal` via `to_safe_decimal()`. Auto-links **only** exact canonical PO/invoice/challan/UTR references with party mismatch, cross-PO conflict, duplicate ref, and bridge-quarantine guards. Separator drift & party-only overlaps remain `auto_linked=False`.
- **`POST /documents/evidence-graph` (`evidence_graph_service.py`):** Separates `confirmed_linked`, `supplied_but_unlinked`, and `not_supplied`; distinguishes `direct_primary` vs. `reported_secondary` evidence; enforces `is_confirmed: Literal[False]` on candidate edges.
- **`POST /documents/reconcile` (`reconciliation_service.py`):** Exact canonical line-item comparison; separates invoice presence from GST tax validity; compares delivery/lots/damaged/handwritten counts; separates payer advices from bank settlements and provisional holds from approved deductions; request-wide `global_duplicate_utrs` hash registry; keeps unmatched docs isolated inside `unresolved_evidence`.
- **`POST /documents/review/queue` & `/decide` (`review_service.py`, `api/review.py`):** Deterministic candidate IDs (`cand:doc_to_txn:...`), supporting signals, immutable frozen `ReviewDecisionRecord`, untrusted history replay, mandatory `prior_review_state_fingerprint` chaining (`422`), `matching_state_fingerprint` & optional top-level `expected_*_fingerprint` guards (`409`), automatic regeneration of graph + report.

### Frontend (`frontend/src/`)
- Typed HTTP client (`api/client.ts`) defaults to `VITE_API_BASE_URL ?? "/api"` and relies on Vite's `/api` dev/preview proxy (`vite.config.ts` → `PROOFLEDGER_BACKEND_URL`, default `http://127.0.0.1:8000`).
- Five views: `UploadPipelineView`, `TransactionOverviewView`, `ReconciliationView`, `DiscrepanciesView`, `HumanReviewView`, plus universal `ProvenanceDrawer` (shows live PDF `#page=N` iframe preview only for `live_upload` mode).
- `ledgerStore.tsx` separates `baseMatchingResponse` (immutable) from `updatedMatchingResponse`, isolates per-file partial extraction failures in multi-PDF uploads, shows persistent `DEMO FIXTURE ACTIVE` and stateless session banners, and warns on `beforeunload`.
- Demo Fixture mode loads `frontend/src/fixtures/synthetic_case_2_extraction.json` and calls real backend `/match` → `/evidence-graph` → `/reconcile` → `/review/queue`.

### Completed vs. Proposed (per `ProofLedger- Gemini 4 Sprints.pdf`)
- **Implemented (v1.0 MVP):** Multi-document Gemini extraction, deterministic normalisation & matching, Evidence Graph, reconciliation & global duplicate UTRs, human-in-the-loop review, 5-screen React workbench, provenance drawer, offline test suites (documented: 101 pytest, 23 Vitest).
- **Proposed Sprint Extensions (Not Yet Implemented):** Live Gemini/AI Studio prompt evaluation & tuning, Google Cloud Run backend deployment, Google Cloud Storage document storage, Google Cloud SQL persistence for transactions/reviews.

---

## 5. Gaps Between Current Prototype & Sprint Requirements

1. **Deployment Packaging Missing:** No `Dockerfile`, `.dockerignore`, Cloud Run startup command binding `0.0.0.0:$PORT`, or deployed URL.
2. **Production Frontend–Backend Routing / CORS Gap:** `frontend/vite.config.ts` proxies `/api` only in dev/preview; production static `dist/` has no proxy, and `backend/app/main.py` has no `CORSMiddleware`. Also `GET /` currently returns `WelcomeResponse` JSON (tested in `test_health.py`), so mounting `dist/` directly at `/` in FastAPI would break existing tests.
3. **Unverified Live Gemini Access on Event Account:** `GEMINI_API_KEY` and `GEMINI_MODEL` (`gemini-3.5-flash` in repo) have not yet been verified against the event-provided Google account's quota, enabled models, and billing/free-tier limits.
4. **No Persistence or Auth (Sprint Deck Stretch Items):** Review history, uploaded PDFs, and cross-batch duplicate UTR checks are strictly stateless/in-memory; reviewer identity is `unrecorded`; decisions cannot be revoked via API (`409` immutable).
5. **Local Verification Gaps:** `gcloud` CLI is absent locally; `frontend/node_modules` is absent here; backend/frontend tests and live Synthetic Case 2 extraction need fresh verification prior to demo.
6. **Operational / Demo Gaps:** Dev-only `npm audit` notices reported in `README.md` (3 advisories in Vitest packages; 0 in runtime deps). No real-world noisy MSME scan benchmark or formal AI Studio prompt eval log yet. No request rate limiting or auth gate on the public `/documents/extract` endpoint if deployed publicly.

---

## 6. Gemini API Integration (Event-Provided Google Account)

- **Existing Compatibility:** `GeminiDocumentExtractor` uses `google-genai` with an API key (`genai.Client(api_key=...)`)—which works directly with an API key generated in **Google AI Studio** under the event-provided Google account (no SDK rewrite needed).
- **Required Checks Before Live Runs:**
  - Confirm the event-provided Google account can create/use a Gemini API key in Google AI Studio (or whether the event instead mandates Vertex AI / project-scoped credentials).
  - Verify whether `gemini-3.5-flash` is enabled and within rate limits on the event account; if not, update `GEMINI_MODEL` env var only (code accepts any valid model name via config).
  - Note: Stage 1 (1 call) + Stage 2 (up to 20 calls; 5 calls for Synthetic Case 2) means a single 5-page upload makes **6 Gemini requests**. Free-tier RPM limits can trigger `HTTP 429` (which ProofLedger does **not** retry).
  - If Vertex AI were mandated instead of an AI Studio key, `GeminiDocumentExtractor._get_client()` would need an optional ADC/Vertex mode (not needed if API key is provided).

---

## 7. Google Cloud Run Deployment Requirements

- **Backend Container:** Linux base (e.g. `python:3.12-slim`) installing `backend/requirements.txt` (includes `uvloop`, `uvicorn`, `pypdf`, `google-genai`). Must bind `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}` (Cloud Run injects `PORT`).
- **Configuration Injection:** Provide `GEMINI_API_KEY` (via **Secret Manager**), `GEMINI_MODEL`, `PROOFLEDGER_ENVIRONMENT=production`, and CORS allowed origins via Cloud Run env vars. Do **not** bake `backend/.env` into the image.
- **Sizing & Limits:**
  - Memory: `512 MiB` minimum (`1 GiB` recommended to buffer up to 15 MB upload + in-memory `pypdf` slices + up to 3 concurrent Gemini requests per upload).
  - CPU: `1 vCPU` (request-based billing).
  - Timeout: `120–300 s` (6 synchronous Gemini calls for a 5-page PDF; longer for 20-doc bundles).
  - Concurrency: conservative (e.g. `4–8`) to cap peak in-memory PDF usage.
  - Scaling: `--min-instances=0`, `--max-instances=2` (or `3`) to prevent surprise billing.
- **Frontend Serving:** Build static SPA (`npm ci && npm run build`) with `VITE_API_BASE_URL` pointing at the backend Cloud Run URL, served via lightweight `nginx` on Cloud Run (or Firebase/GCS static hosting), **plus** env-driven `CORSMiddleware` on FastAPI.

---

## 8. Security, Secrets Management & Cost Considerations

- **Secrets Management:** Store `GEMINI_API_KEY` in Google Secret Manager and mount as an env var on Cloud Run with a dedicated least-privilege runtime service account (`roles/secretmanager.secretAccessor`). Enforce `.dockerignore` excluding `.env`, `.env.*`, `.git`, `.venv`, `node_modules`, and test fixtures if unnecessary. Never commit secrets or pass API keys as Docker `ARG`/build args or frontend `VITE_*` variables.
- **Public Endpoint Risk:** `/documents/extract` calls a billed/quota-limited Gemini API with zero authentication today. For the sprint demo, mitigate exposure via demo-only URL sharing, low `--max-instances`, Gemini quota/budget caps, and optionally Cloud Run IAM auth or a simple server-side access-token header if exposed beyond judges.
- **Data Privacy:** Uploaded PDFs are processed in memory and not stored on server disk, but **Live Upload mode transmits PDF slices to Google's Gemini API**. Demo strictly with **synthetic test documents** (`tests/fixtures/synthetic_transaction_case_2.pdf`), never real MSME customer PDFs.
- **Cost Controls:**
  - Scale-to-zero (`--min-instances=0`), cap `--max-instances=2`, request-based CPU, and short demo lifespan (delete/stop service post-event if not needed).
  - Set a GCP budget alert before enabling traffic (confirm with event organizers whether credits/billing apply to the event account).
  - Use **Demo Fixture mode** for repeated UI rehearsals so Gemini API quota is reserved for live extraction verification and judging demos.
  - Defer Cloud SQL (always-on cost) and Cloud Storage until post-sprint hardening or only if explicitly required for judging.
