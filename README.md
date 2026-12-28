# ProofLedger

ProofLedger is an AI-assisted, evidence-based financial reconciliation platform built for Indian MSMEs and suppliers.

Rather than guessing payable balances or issuing opaque automated verdicts, ProofLedger extracts structured evidence from multi-document PDFs with strict page- and field-level provenance, normalises and matches documents deterministically, builds a traceable Transaction Evidence Graph, flags factual discrepancies and missing supporting artefacts, and puts humans in control of ambiguous candidate links.

---

## Architecture Overview

ProofLedger consists of a stateless FastAPI backend (`backend/`) and a React + TypeScript + Vite workbench (`frontend/`):

1. **Multi-Document PDF Extraction (`POST /documents/extract`, Schema v2.0)**
   - Validates `.pdf` extension, MIME type, PDF signature, structure, page limit (30 pages), and size limit (15 MB) entirely in memory without permanently storing uploaded files.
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
5. **Human-in-the-Loop Review Workflow (`POST /documents/review/queue`, `POST /documents/review/decide`, Schema v1.0)**
   - Lists unmatched documents and deterministic, stable candidate links with structured supporting signals (`reference`, `party`, `date`, `amount`, `quantity`, `currency`, `other`).
   - Enforces immutable confirm/reject decisions, SHA-256 stale-state protection (`HTTP 409`), untrusted decision-history replay validation, separation of automatic explicit-reference links from human-confirmed links, and automatic backend regeneration of the Evidence Graph and Reconciliation Report.
6. **Frontend Workbench (`frontend/`)**
   - Five screens (`Upload & Pipeline`, `Transaction Overview`, `Reconciliation`, `Discrepancies`, `Human Review`) plus a universal slide-over **Source & Provenance Inspector** (with in-browser PDF page preview for live-uploaded PDFs).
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

### 2. Frontend Setup

```bash
cd frontend
npm install
```

---

## Environment Variable Configuration

### Backend (`backend/.env` — excluded from Git)

Create `backend/.env` for live PDF extraction (never commit secrets):

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash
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

---

## Running Automated Tests & Builds

### Backend Offline Test Suite (Pytest)

```bash
cd backend
.venv/bin/python -m pytest -v
```

### Frontend Tests, Type-Check & Production Build

```bash
cd frontend
npm test
npm run typecheck
npm run build
```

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

## Current Limitations (v1.0 MVP)

- **Stateless Sessions (No Database Yet)**: Uploaded PDFs, matching results, and human review decisions live only in browser session memory. Refreshing or closing the tab clears review history (communicated via a persistent banner and unload warning).
- **No Authentication or Verified Reviewer Identity**: Reviewer metadata defaults to `identity_source: "unrecorded"` (`reviewer_id: null`). The backend exposes a clean `get_reviewer_context()` dependency and `ReviewDecisionRepository` protocol ready for future auth and database persistence.
- **Not Cryptographically Tamper-Proof Yet**: Stateless SHA-256 chain validation detects in-chain tampering, truncation, and stale-state conflicts, but full non-repudiation and multi-user concurrency locking require server-side persistence in a future milestone.
- **No Payable Balances or Legal/Accounting Verdicts**: By design, Reconciliation Engine v1.0 reports traceable comparisons, discrepancies, and open evidence gaps without computing a final payable amount or settlement determination.
- **Dev-Only Frontend Audit Notices**: `npm audit` currently flags 3 advisories exclusively in dev-only Vitest test runner packages (`vitest`, `@vitest/mocker`, `tinypool`); zero production runtime dependencies are affected.
