# ProofLedger — End-to-End Architecture Explanation

> **Prepared for:** Gemini 4 Sprints, Hyderabad Edition (27 December 2026)  
> **Scope:** Strictly describes the **implemented v1.0 MVP** in `/home/antigravity/proofledger`, verified directly against source code. Proposed future capabilities are explicitly labelled as **Future / Not Yet Implemented**.

---

## 1. Architectural Philosophy & Design Boundary

ProofLedger is an **AI-assisted, evidence-based financial reconciliation platform** for Indian MSMEs and suppliers. Its core architectural decision is a **hard separation between probabilistic perception and deterministic reasoning**:

- **Google Gemini (`google-genai`) is used exclusively for perceptual document understanding** — detecting logical document boundaries inside multi-document PDFs and transcribing explicitly stated fields, caveats, and page-level verbatim excerpts into strict Pydantic JSON schemas (`temperature=0.0`).
- **Pure deterministic Python logic handles everything downstream** — canonical normalisation, cross-document linking, graph construction, commercial/delivery/payment/hold comparisons, request-wide duplicate UTR detection, and immutable human-in-the-loop review replay.
- **The backend is the single source of truth.** The React + TypeScript frontend performs zero matching, discrepancy, or financial calculations; it renders backend schemas directly and enforces explicit two-step human confirmation on ambiguous links.
- **Evidence-only discipline (non-adjudicative v1.0):** No endpoint computes a final payable amount, net balance due, or legal/accounting verdict. Contradictory, unconfirmed, provisional, and unlinked evidence is preserved verbatim rather than silently resolved.

---

## 2. High-Level End-to-End Pipeline

```mermaid
flowchart LR
    U["User / Browser<br/>React 19 + Vite Workbench"] -->|"Multipart PDF (<=15 MB)"| P["Vite /api Proxy<br/>(frontend/vite.config.ts)"]
    P -->|"POST /documents/extract"| E1["In-Memory PDF Validator<br/>(pdf_utils.py)"]
    E1 -->|"Stage 1: Full PDF"| G1["Gemini Segmentation<br/>(RawPdfSegmentation)"]
    G1 -->|"Validated Segments + Slicing"| E2["In-Memory Page Slicer<br/>(slice_pdf_pages)"]
    E2 -->|"Stage 2: Bounded Concurrency (<=3)"| G2["Gemini Per-Document Extractor<br/>(DocumentExtractionPayload)"]
    G2 -->|"Page Remap + Evidence Guards"| OUT1["DocumentExtractionResponse<br/>(Schema v2.0)"]

    OUT1 -->|"POST /documents/match"| M["EvidenceNormaliser +<br/>CrossDocumentMatcher"]
    M -->|"MatchingResponse (v1.0)<br/>Immutable Baseline"| EG["EvidenceGraphBuilder<br/>POST /documents/evidence-graph"]
    EG -->|"TransactionEvidenceGraph (v1.0)"| R["EvidenceReconciliationEngine<br/>POST /documents/reconcile"]
    R -->|"ReconciliationReport (v1.0)"| UI["Workbench Views &<br/>ProvenanceDrawer"]

    M -->|"POST /documents/review/queue"| RQ["EvidenceReviewService<br/>(Candidate Queue + SHA-256 Fingerprints)"]
    RQ -->|"User Confirm / Reject"| RD["POST /documents/review/decide<br/>(Untrusted History Replay + Guards)"]
    RD -->|"Regenerated Graph + Report +<br/>Updated Queue + Audit Trail"| UI
```

---

## 3. Stage-by-Stage Component Responsibilities & Data Flow

### Stage 1: PDF Upload & In-Memory Validation
- **Files:** `backend/app/api/documents.py`, `backend/app/utils/pdf_utils.py`, `backend/app/config.py`, `frontend/src/views/UploadPipelineView.tsx`, `frontend/src/state/ledgerStore.tsx`
- **Responsibilities:**
  - Frontend enforces fast client-side checks (`.pdf` extension, non-empty, ≤ 15 MB) and creates browser-local `Blob` URLs (`URL.createObjectURL`) so uploaded PDFs can be previewed inside the Provenance Drawer without server persistence.
  - Backend route `POST /documents/extract` independently validates:
    1. `.pdf` filename suffix (`HTTP 415` on failure).
    2. `Content-Type: application/pdf` (`HTTP 415` on failure).
    3. Streamed in-memory upload reading in 1 MB chunks, aborting immediately above `max_upload_size_bytes` = 15 MB (`HTTP 413`).
    4. `validate_pdf_bytes()` via `pypdf.PdfReader`: non-empty, `%PDF-` magic header, non-encrypted, readable page tree (`HTTP 400`), and `page_count <= 30` (`HTTP 422`).
  - Uploaded PDFs are processed strictly in memory and **never written to disk**.

### Stage 2: Two-Stage Gemini Segmentation & Page-Sliced Extraction
- **Files:** `backend/app/services/gemini_service.py`, `backend/app/models/documents.py`, `backend/app/utils/pdf_utils.py`
- **Why two stages instead of one prompt:** A single multi-page prompt over a 5-page bundle previously collapsed multiple business documents into one object and lost page provenance. Splitting segmentation from extraction isolates each logical document to its own physical PDF slice.
- **Stage 2A — Segmentation (`_segment_pdf`):**
  - Sends the full PDF bytes (`types.Part.from_bytes`) to `client.models.generate_content` with `temperature=0.0`, `response_mime_type="application/json"`, and `response_schema=RawPdfSegmentation`.
  - `validate_and_normalize_segments()` deterministically validates:
    - All page numbers are integers in `1..page_count` with no duplicates inside a segment.
    - Duplicate identical segments are rejected (`GeminiResponseError` → `HTTP 502`).
    - Overlapping page assignments are rejected unless **every** overlapping segment sets `shares_page_with_other_documents=True`; when allowed, an explicit warning states that full-page extraction with a `region_hint` cannot guarantee strict isolation against cross-document contamination.
    - Any unassigned page is recorded in `unassigned_pages`, flagged in `warnings`, and given a fallback `unknown` single-page segment so **no page is silently discarded**.
    - Total segment count is capped at `max_documents_per_pdf = 20` (`HTTP 422`).
    - Segments are sorted by first page and assigned deterministic IDs `doc_1`, `doc_2`, …
- **Stage 2B — Per-Document Page-Sliced Extraction (`_extract_single_segment`):**
  - `slice_pdf_pages()` builds an in-memory PDF containing **only** that segment's pages (`io.BytesIO`, zero disk writes).
  - Runs across segments using a bounded `ThreadPoolExecutor` (`gemini_max_concurrency = 3`, configurable `1..10`) with **atomic failure semantics**: if any segment fails, remaining pending futures are cancelled (`pending.cancel()`) and the entire `POST /documents/extract` request fails rather than returning a silently truncated document list.
  - `_call_generate_content_with_retry()` retries **only** transient `HTTP 503` / `UNAVAILABLE` responses **at most once** (default delay `0.5s`, configurable `0.0..10.0s`). Rate-limit errors (`429` / `RESOURCE_EXHAUSTED`) are **not** retried and map immediately to `HTTP 429`.
  - Gemini extracts into `DocumentExtractionPayload` (metadata, parties, commercial terms, line items, delivery/lots, payments, communication/holds, uncertainties, field provenance) at `temperature=0.0`.
  - `_finalize_extracted_document()` deterministically:
    - Remaps every 1-indexed slice page back to the original uploaded PDF page via `remap_slice_page()` (preserving an exact original page number if it matches `segment_pages`, e.g., printed "PAGE 3", and rejecting any out-of-range page with `GeminiResponseError` → `HTTP 502`).
    - Enforces a deterministic payment-confirmation guard: if `evidence_source == payer_payment_advice` (or `segment.document_type == payment_advice` with `evidence_source == unknown`) and the model emitted `is_bank_confirmed=True`, the service resets `is_bank_confirmed=False` and emits a warning.
  - **Reliability note:** Extraction behaviour has been tested with mocked offline tests and live runs on Synthetic Case 2; OCR/transcription accuracy on noisy real-world scanned Indian MSME PDFs has not yet been formally benchmarked.
- **Output:** `DocumentExtractionResponse` (`schema_version="2.0"`).

### Stage 3: Deterministic Evidence Normalisation
- **Files:** `backend/app/services/normalisation_service.py`, `backend/app/models/matching.py`
- **Responsibilities (`EvidenceNormaliser`):**
  - Accepts one or more v2.0 extraction bundles (`bundle_1`, `bundle_2`, …) and assigns globally unique document IDs (`<bundle_id>:<original_document_id>`, e.g., `bundle_1:doc_1`) so multi-PDF uploads never collide.
  - Preserves dual representations (raw + canonical) without overwriting extracted values:
    - **References:** `canonical` (trimmed, uppercased, spaces around `/`, `\`, `-` removed) + `alphanumeric_key` (all non-alphanumeric stripped, reserved for candidate drift detection only).
    - **Dates:** Parses ISO `YYYY-MM-DD`, named months, and unambiguous `DD/MM/YYYY` where one component > 12; leaves ambiguous dates like `05/06/2026` as `iso_date=None` with `parse_status=AMBIGUOUS` and a warning.
    - **Currencies:** Maps exact ISO codes (`INR`, `USD`, `EUR`, …) and unambiguous symbols/names (`₹`, `€`, `£`, `US$`); leaves ambiguous symbols (`$`, `¥`, `Rs`, `Rs.`, `rupees`) as `iso_code=None` with `parse_status=AMBIGUOUS_SYMBOL`.
    - **Numbers:** Converts all extracted quantities and amounts via `to_safe_decimal()` using `Decimal(str(value).strip().replace(",", ""))` — never raw binary float constructors — and rejects non-finite values.
    - **Parties & Units:** Standardises legal suffix variants (`Pvt Ltd` → `private limited`) strictly in `comparison_key` and unit aliases (`units` → `unit`, `pcs` → `pcs`) in `unit_canonical`.
    - **Epistemic classification:** Deterministically classifies payments into `PaymentConfirmationClass` (`payer_advice_unconfirmed`, `bank_confirmed_settlement`, `email_reference_unconfirmed`, `unknown_confirmation`) and holds into `HoldAgreementStatus` (`provisional_unagreed`, `approved_deduction`, `unspecified_or_disputed`).

### Stage 4: Deterministic Cross-Document Matching
- **Files:** `backend/app/services/matching_service.py`, `backend/app/api/matching.py`, `backend/app/models/matching.py`
- **Responsibilities (`CrossDocumentMatcher`):**
  - **Strict auto-linking rule:** Links documents **only** on exact canonical reference equality for `PURCHASE_ORDER`, `INVOICE`, `CHALLAN`, or `PAYMENT_UTR` (`MatchConfidence.HIGH_EXPLICIT_REFERENCE`).
  - **Conflict guards before linking:**
    - *Guard A (`PARTY_MISMATCH_ON_SHARED_REFERENCE`):* Blocks auto-linking if two documents share a reference but have conflicting buyer/supplier comparison keys.
    - *Guard B (`CONFLICTING_CROSS_REFERENCES`):* Blocks auto-linking if two documents share one reference (e.g., invoice/challan) while citing disjoint PO sets.
    - *Guard C (`DUPLICATE_DOCUMENT_REFERENCE`):* Flags two primary documents of the same role declaring the same primary reference.
    - *Bridge Quarantine (`_quarantine_conflicting_bridges`):* Prevents a single multi-reference document from transitively merging two disjoint single-PO clusters.
  - **Non-auto-linked candidates:**
    - Separator-normalised alphanumeric matches (`MAS/PO/26-1187` vs `MAS-PO-26-1187`) are emitted as `CANDIDATE_AMBIGUOUS` (`auto_linked=False`), never silently merged.
    - Party-name-only overlaps are recorded in `ambiguous_matches` with `MatchRule.PARTY_SIGNAL_ONLY` and `auto_linked=False`.
  - **Connected components:** Groups only validated `LINKED` edges with ≥ 2 documents into `MatchedTransactionGroup` (`txn_1`, `txn_2`, …). Every singleton document is preserved in `unmatched_documents` with an explicit human-readable `reason` and `candidate_group_ids`.
- **Output:** `MatchingResponse` (`schema_version="1.0"`).

### Stage 5: Transaction Evidence Graph
- **Files:** `backend/app/services/evidence_graph_service.py`, `backend/app/api/evidence_graph.py`, `backend/app/models/evidence_graph.py`
- **Responsibilities (`EvidenceGraphBuilder`):**
  - Materialises five distinct node collections and two strictly separated edge collections:
    - **Nodes:** `TransactionNode`, `DocumentNode` (both `matched` and `unmatched`), `EvidenceNode`, `ContradictionOrUncertaintyNode` (`resolved: false` enforced by literal type), and `MissingEvidenceRequirement` (`availability_status: "not_supplied"`).
    - **Edges:** `ConfirmedEdge` (`is_confirmed: true` — structural edges, `EXPLICIT_REFERENCE_LINK`, `HUMAN_CONFIRMED_LINK`) vs. `CandidateEdge` (`is_confirmed: false`, `auto_merged: false`, `grants_transaction_membership: false`, with explicit `supporting_signals` and `reason`).
  - **Key epistemic distinctions enforced here:**
    1. **3-way evidence availability:** `confirmed_linked` vs. `supplied_but_unlinked` (stored in `available_unlinked_evidence`, never falsely marked missing) vs. `not_supplied` (stored in `missing_evidence_requirements`).
    2. **Direct Primary vs. Reported Secondary (`EvidenceOrigin`):** Warehouse/challan receipt counts become `DIRECT_PRIMARY` (`is_independent_primary_evidence=True`). If a buyer email repeats the warehouse's `1,850` received figure, it is classified as `REPORTED_DELIVERY_EVIDENCE` with `EvidenceOrigin.REPORTED_SECONDARY` and `is_independent_primary_evidence=False` so it is never double-counted as an independent physical receipt.

### Stage 6: Evidence-Based Reconciliation Engine
- **Files:** `backend/app/services/reconciliation_service.py`, `backend/app/api/reconciliation.py`, `backend/app/models/reconciliation.py`
- **Responsibilities (`EvidenceReconciliationEngine`):**
  - Operates strictly on `TransactionEvidenceGraph` (never raw extraction JSON).
  - **Confirmed Transaction Cases (`transaction_cases`):** Compares only documents explicitly confirmed in a transaction:
    - *Commercial comparison:* Pairs PO and invoice line items strictly on exact canonical description (`_canonical_description_key`); duplicate or differing descriptions are never fuzzy-paired. Explicitly models `InvoiceEvidenceAssessment` separating invoice document presence (`invoice_document_supplied`) from tax validity (`SUPPLIED_NOT_TAX_VALID` vs `VALID_TAX_INVOICE`).
    - *Delivery comparison:* Compares ordered vs. dispatched vs. physically received (`Decimal`), preserves lot-level pending counts, damaged units, receipt scope clauses (keeping `quality_acceptance_status` and `final_quantity_acceptance_status` separate from physical receipt), and unverified unsigned/undated handwritten quantities.
    - *Payment evidence:* Keeps `confirmed_bank_settlements`, `unconfirmed_payment_advices`, `duplicate_utr_entries`, and `reported_secondary_payments` strictly separate.
    - *Holds & deductions:* Separates `provisional_holds` from `approved_deductions` and never subtracts either from invoice totals.
  - **Unresolved Evidence Section (`unresolved_evidence`):** Houses all unmatched documents, their internal delivery/payment/hold observations, candidate transaction pointers, and linking questions — completely isolated from confirmed transaction calculations.
  - **Request-wide Global Duplicate UTR Detection (`global_duplicate_utrs`):** Maintains a single `global_utr_registry` keyed by `(confirmation_bucket, utr_canonical)` across all confirmed transactions and unresolved evidence, spanning documents, transactions, bundles, and matched/unmatched states. Retains the first occurrence as primary and flags/suppresses subsequent duplicates with full cross-document provenance.
  - **Explicit non-verdict guarantee:** `ReconciliationSummary.reconciliation_verdict_withheld_reason` explicitly documents that no payable balance or settlement verdict is computed.

### Stage 7: Human-in-the-Loop Evidence Review & Regeneration
- **Files:** `backend/app/services/review_service.py`, `backend/app/api/review.py`, `backend/app/models/review.py`, `frontend/src/views/HumanReviewView.tsx`
- **Sequence:**

```mermaid
sequenceDiagram
    participant UI as Frontend (ledgerStore.tsx)
    participant API as FastAPI (api/review.py)
    participant SVC as EvidenceReviewService
    participant EG as EvidenceGraphBuilder
    participant REC as EvidenceReconciliationEngine

    UI->>API: POST /documents/review/queue<br/>(baseMatchingResponse + existing_decisions)
    API->>SVC: build_review_queue()
    SVC->>SVC: Validate base matching + replay untrusted history
    SVC-->>UI: ReviewQueueResponse + matching_state_fingerprint + review_state_fingerprint

    Note over UI: User inspects supporting signals & confirms in 2-step prompt

    UI->>API: POST /documents/review/decide<br/>(baseMatchingResponse + existing_decisions + decision + expected fingerprints)
    API->>SVC: apply_decision()
    SVC->>SVC: Check fingerprints (409 if stale)<br/>Check immutability & PO/membership guards (409 if conflict)<br/>Append frozen ReviewDecisionRecord (revdec:N)
    SVC->>SVC: Materialize updated_matching (preserving base auto links separately)
    SVC->>EG: build(updated_matching)
    EG-->>SVC: TransactionEvidenceGraph (with HUMAN_CONFIRMED_LINK)
    SVC->>REC: reconcile(evidence_graph)
    REC-->>SVC: ReconciliationReport (regenerated)
    SVC-->>UI: ReviewDecisionResponse (new fingerprints, queue, history, graph, report)
```

- **Key invariants in `EvidenceReviewService`:**
  - **Deterministic, stable candidate IDs:** `cand:doc_to_txn:<doc_id>-><txn_id>` and `cand:doc_to_doc:<doc_a><-><doc_b>` (lexicographically sorted).
  - **Supporting signals:** Gathers factual `reference` (separator drift or explicit absence), `party`, `date` (within 90 days), `currency`, `amount` (factual context only, no balance math), and `quantity` signals with provenance.
  - **Review Fingerprint Validation Matrix (exact implemented semantics):**

| Fingerprint Field | Location & Endpoints | Schema Status | Runtime Validation | Error on Failure |
| --- | --- | --- | --- | --- |
| `matching_state_fingerprint` | Inside each `ReviewDecisionRecord` in `existing_decisions` (`/queue`, `/decide`) | Required (`min_length=1`) | Always compared against `compute_matching_state_fingerprint(matching_response)` | `StaleReviewStateError` → **`HTTP 409`** |
| `prior_review_state_fingerprint` | Inside each `ReviewDecisionRecord` in `existing_decisions` (`/queue`, `/decide`) | Optional in Pydantic (`str \| None = None`) | **Mandatory at replay time** (`_replay_decisions` rejects `None` or mismatch against `compute_review_state_fingerprint(matching_fp, applied_so_far)`) | `InvalidReviewHistoryError` → **`HTTP 422`** |
| `expected_state_fingerprint` | Top-level field on `ReviewDecisionRequest` (`/decide` only) | **Optional** (`str \| None = None`) | Validated **only when non-null**, after replaying `existing_decisions`; frontend (`ledgerStore.tsx`) always sends it | `StaleReviewStateError` → **`HTTP 409`** |
| `expected_matching_fingerprint` | Top-level field on `ReviewDecisionRequest` (`/decide` only) | **Optional** (`str \| None = None`) | Validated **only when non-null**, immediately after hashing `matching_response`; frontend (`ledgerStore.tsx`) always sends it | `StaleReviewStateError` → **`HTTP 409`** |

  - **What `compute_review_state_fingerprint()` hashes (`review_service.py:197-229`):** SHA-256 over canonical sorted JSON of `matching_state_fingerprint` plus each applied decision's `decision_id`, `candidate_id`, `action`, source document identity/pages, target fields, `resulting_transaction_id`, `rationale`, `reviewer`, UTC `decided_at`, `matching_state_fingerprint`, and `prior_review_state_fingerprint`. Note that `supporting_signals_snapshot` and `provenance` are **not** included in the SHA-256 hash payload, though `d.provenance` bundle/filename/original-ID metadata is cross-checked against `doc_by_id` during `_replay_decisions()`.
  - **Untrusted history validation:** Replays `existing_decisions` chronologically against a fresh deep copy of `base_matching`, verifying unique non-blank `decision_id`s, monotonic UTC `decided_at` timestamps, `matching_state_fingerprint` match (`409`), mandatory `prior_review_state_fingerprint` chain match (`422`), source/provenance metadata against `doc_by_id`, candidate validity at that step, and deterministic `resulting_transaction_id`.
  - **Immutability, isolation & mistake recovery:** Confirming one candidate never confirms sibling candidates involving the same document. `ReviewDecisionRecord` is frozen (`ConfigDict(frozen=True)`); decisions **cannot be reversed** via API (duplicate confirmations, opposite actions, or reassigning a confirmed document to another transaction all return `HTTP 409 Conflict`). In stateless v1.0, recovering from a mistaken confirmation requires resetting the browser session (`Reset Session`); an append-only compensating `REVOKE`/`SUPERSEDE` event is **Future / Not Yet Implemented**.
  - **Extension points ready for future milestones:** `ReviewDecisionRepository` (`Protocol`) backed today by `StatelessReplayDecisionStore`, and FastAPI dependency `get_reviewer_context()` returning `ReviewerContext(identity_source="unrecorded")` without fabricating user accounts.

### Stage 8: Frontend Workbench & Provenance Inspection
- **Files:** `frontend/src/api/client.ts`, `frontend/src/state/ledgerStore.tsx`, `frontend/src/types/contracts.ts`, `frontend/src/components/TopBar.tsx`, `frontend/src/components/ProvenanceChip.tsx`, `frontend/src/components/ProvenanceDrawer.tsx`, and the 5 views in `frontend/src/views/`.
- **State Guarantees (`LedgerProvider`):**
  - Stores `baseMatchingResponse` immutably separate from `updatedMatchingResponse`; all `/review/queue` and `/review/decide` calls replay against `baseMatchingResponse` + `decisionHistory`.
  - Multi-PDF uploads process files individually so partial extraction failures preserve succeeded bundles (`partial_extraction_failure`), allowing per-file retry (`retryFailedFile`) or continuing with succeeded bundles (`runPipelineWithSucceededExtractions`).
  - Demo Fixture mode (`loadDemoFixture`) loads the captured Gemini v2.0 extraction (`frontend/src/fixtures/synthetic_case_2_extraction.json`) and executes it live through `/match` → `/evidence-graph` → `/reconcile` → `/review/queue` while displaying a persistent `DEMO FIXTURE ACTIVE` badge.
  - Registers a `beforeunload` browser prompt and persistent warning banner whenever stateless session data exists.
- **Provenance Inspection (`ProvenanceDrawer`):**
  - Accessible from every evidence card, discrepancy, candidate signal, and document row via `ProvenanceChip`.
  - Displays bundle ID, unique & original document IDs, source filename, source page(s), field path, verbatim source quote, document disclaimers/uncertainties, complete `field_provenance` table, and an embedded `<iframe src="${pdfObjectUrl}#page=${primaryPage}">` preview when the PDF was uploaded in the active browser session.

---

## 4. API Boundaries & Contracts

All frontend requests target `/api/*`, which Vite (`frontend/vite.config.ts`) proxies to `PROOFLEDGER_BACKEND_URL` (default `http://127.0.0.1:8000`) by rewriting `/api` away.

| Endpoint | Method | Request Schema | Response Schema | Primary Error Codes |
| --- | --- | --- | --- | --- |
| `/` | `GET` | — | `WelcomeResponse` | — |
| `/health` | `GET` | — | `HealthResponse` | — |
| `/documents/extract` | `POST` | `multipart/form-data` (`file`) | `DocumentExtractionResponse` (v2.0) | `400` malformed/encrypted PDF, `413` >15 MB, `415` non-PDF, `422` >30 pages or >20 docs, `429` Gemini rate limit, `500` missing/bad config, `502`/`503` Gemini upstream/schema error |
| `/documents/match` | `POST` | `DocumentExtractionResponse \| MatchingRequest` | `MatchingResponse` (v1.0) | `422` schema/normalisation error |
| `/documents/evidence-graph` | `POST` | `MatchingResponse` | `TransactionEvidenceGraph` (v1.0) | `422` invalid graph/matching structure |
| `/documents/reconcile` | `POST` | `TransactionEvidenceGraph` | `ReconciliationReport` (v1.0) | `422` invalid graph version/structure |
| `/documents/review/queue` | `POST` | `ReviewQueueRequest` | `ReviewQueueResponse` (v1.0) | `409` stale/conflicting history, `422` malformed/tampered history |
| `/documents/review/decide` | `POST` | `ReviewDecisionRequest` | `ReviewDecisionResponse` (v1.0) | `404` unknown candidate, `409` stale fingerprint / duplicate / conflicting decision, `422` malformed history |

> **Wire-format note:** Backend `Decimal` fields serialize as JSON strings (e.g. `"2000.0"`, `"150000.0"`) to avoid IEEE-754 precision loss across the HTTP boundary; `frontend/src/types/contracts.ts` mirrors them as `DecimalString`.

---

## 5. Gemini vs. Deterministic Logic Responsibility Split

| Pipeline Responsibility | Engine | Rationale |
| --- | --- | --- |
| Detecting document boundaries across mixed PDF pages | **Gemini (`RawPdfSegmentation`)** | MSME bundles combine arbitrary scans, tables, and emails with no standard layout. |
| Reading text, tables, handwritten notes, disclaimers, and caveats | **Gemini (`DocumentExtractionPayload`)** | Multimodal PDF understanding captures layout, stamps, and semantic qualifiers. |
| Validating page coverage, overlaps, and slicing PDF bytes | **Deterministic (`gemini_service.py`, `pdf_utils.py`)** | Prevents silent page drops, enforces shared-page warnings, and guarantees page-bound provenance. |
| Resetting invalid `is_bank_confirmed=true` on payer advice | **Deterministic (`gemini_service.py`)** | Hard safety rail against LLM over-interpretation of "Successful" payment advice. |
| Normalising references, dates, currencies, `Decimal` numbers, parties | **Deterministic (`normalisation_service.py`)** | Reproducible, zero-hallucination parsing that refuses to guess ambiguous symbols (`$`) or dates (`05/06/2026`). |
| Cross-document linking & conflict quarantine | **Deterministic (`matching_service.py`)** | Auditable exact-reference rules; prevents probabilistic false merges across similar parties. |
| Evidence Graph & primary vs. secondary classification | **Deterministic (`evidence_graph_service.py`)** | Guarantees secondary email quotes are never double-counted as primary warehouse receipts. |
| Commercial, delivery, payment, hold & global duplicate UTR reconciliation | **Deterministic (`reconciliation_service.py`)** | Exact `Decimal` comparisons and reproducible discrepancy IDs with full provenance. |
| Human review queue, SHA-256 chain validation, immutability & regeneration | **Deterministic (`review_service.py`)** | Enforces optimistic concurrency (`HTTP 409`), audit history consistency, and single-link isolation. |

---

## 6. Error Handling & Resilience Summary

- **Secret safety:** `GEMINI_API_KEY` is stored as `pydantic.SecretStr` (`backend/app/config.py`), never logged, and never returned in HTTP responses. Logs record only stage names, HTTP codes, and exception class names (`gemini_service.py`).
- **Gemini transient failures:** `_call_generate_content_with_retry()` retries **only** transient `HTTP 503` / `UNAVAILABLE` errors **at most once** (default delay `0.5s`). Rate-limit errors (`429` / `RESOURCE_EXHAUSTED`) are **not** retried and map immediately to `HTTP 429`; auth/model/schema failures map cleanly to `HTTP 502`; missing configuration maps to `HTTP 500`.
- **Atomic single-PDF extraction vs. partial multi-PDF resilience:** Within one multi-document PDF, extraction fails atomically so no incomplete document list is silently returned. Across multiple uploaded PDF files, `ledgerStore.tsx` isolates failures per file, preserves successful extractions, and lets users retry failed files individually or proceed with succeeded files.
- **Review concurrency & conflict recovery:** `HumanReviewView.tsx` uses both React state (`isSubmittingDecision`) and a synchronous `useRef` guard (`inFlightGuardRef`) to prevent double submissions, and provides one-click **Reload Review Queue** recovery on `HTTP 409` stale-state errors without losing `baseMatchingResponse`.
- **Backend offline detection:** `TopBar` and `UploadPipelineView` surface explicit offline alerts via `GET /health` with manual recheck — ProofLedger never falls back to fake client-side results.

---

## 7. Evidence Provenance Lifecycle

```mermaid
flowchart TD
    A["Stage 1 Segmentation<br/>page_numbers: [3]"] --> B["Stage 2 Slice Extraction<br/>slice_pdf_pages([3]) -> Gemini reports slice page 1"]
    B --> C["remap_slice_page(1, [3]) -> original page 3<br/>FieldProvenance(field_path, source_page=3, source_text)"]
    C --> D["Normalisation<br/>ProvenanceRef(bundle_id='bundle_1', source_filename,<br/>document_id='bundle_1:doc_3', original_document_id='doc_3',<br/>source_pages=[3], field_path, source_text)"]
    D --> E["Matching Links, Conflicts & Unmatched Docs<br/>Carry ProvenanceRef[]"]
    E --> F["Evidence Graph Nodes, Edges & Missing/Unlinked Items<br/>Carry ProvenanceRef[] + FieldProvenance[]"]
    F --> G["Reconciliation Discrepancies, Questions & Global Duplicate UTRs<br/>Carry ProvenanceRef[]"]
    G --> H["Review Candidates & Immutable ReviewDecisionRecords<br/>Snapshot supporting_signals + ProvenanceRef[]"]
    H --> I["Frontend ProvenanceChip -> ProvenanceDrawer<br/>Shows metadata, quote, field table & live PDF #page=3"]
```

---

## 8. Computational Complexity & Practical Limits

Let $N$ = normalized documents in a single stateless request, $R$ = linkable references per document, $U$ = unmatched documents ($U \le N$), $G$ = matched transaction groups, $E$ = pairwise links, $P$ = payment records, and $D$ = prior decisions in `existing_decisions`.

| Pipeline Stage | Verified Algorithmic Complexity | Practical Scope & Limit |
| --- | --- | --- |
| **Normalisation** (`normalisation_service.py`) | $O(N \cdot F)$ (linear in documents and fields) | Fast in-memory pass over extracted v2.0 JSON. |
| **Matching — Step 1: Pairwise reference & separator-drift comparison** (`matching_service.py:143-320`) | **$O(N^2 \cdot R^2)$** ($O(N^2)$ document pairs for bounded $R$) | Scoped to a single request; negligible for typical case bundles (e.g., 5–100 docs), but does not scale to thousands of documents in one stateless call without DB reference indexing. |
| **Matching — Step 2: Bridge quarantine** (`matching_service.py:568-615`) | $O(N \cdot E)$ | Scans incident `LINKED` edges per document. |
| **Matching — Step 3: Connected components DFS** (`matching_service.py:336-360`) | **$O(N + E_{\text{linked}})$** (linear) | Standard graph traversal over validated `LINKED` edges only. |
| **Matching — Step 4: Unmatched party-signal detection** (`matching_service.py:438-488`) | **$O(U \cdot N)$** ($O(U \cdot (N - U) + U^2)$) | Compares each unmatched doc against all grouped docs and other unmatched docs; quadratic when most docs are unmatched. |
| **Evidence Graph** (`evidence_graph_service.py`) | $O(N + V + E + G \cdot U)$ | Predominantly linear in graph elements, plus category checks across $G$ groups $\times$ $U$ unmatched docs. |
| **Reconciliation & Global Duplicate UTRs** (`reconciliation_service.py`) | Linear in nodes/items; **$O(1)$ average lookup per payment** ($O(P)$ total) for duplicate UTR detection | Hash-map registry (`global_utr_registry`) catches duplicates across the entire request without pairwise payment scanning. |
| **Human Review Replay** (`review_service.py`) | **$O((D + 1) \cdot U \cdot N)$** per request | `_discover_pending_candidates()` is $O(U \cdot N)$ and runs once per prior decision inside `_replay_decisions()`; `apply_decision()` runs `_replay_decisions()` twice (pre-append validation + post-append materialisation). |

> **Per-PDF extraction bounds (`backend/app/config.py`):** `POST /documents/extract` caps each uploaded PDF at **15 MB**, **30 pages**, and **20 logical documents**, with at most **3 concurrent Gemini calls** (`gemini_max_concurrency=3`). Downstream `/match`, `/evidence-graph`, `/reconcile`, and `/review/*` endpoints impose no hard document-count cap today.

---

## 9. Current Architectural Limitations (Honest v1.0 Scope)

1. **Stateless Execution (No Database Persistence):** All extraction bundles, matching states, and human review histories reside in browser memory (`ledgerStore.tsx`) and are replayed per request. Refreshing or closing the tab loses session state, and request-wide duplicate UTR detection cannot yet detect UTR reuse across separate historical batches.
2. **No Authentication or Verified Identity:** `get_reviewer_context()` returns `identity_source="unrecorded"`. While `ReviewDecisionInput.reviewer` accepts caller-supplied metadata, it is explicitly tagged `"caller_supplied"` (not verified).
3. **Stateless Audit Chain Is Not Cryptographically Tamper-Proof:** Mandatory `prior_review_state_fingerprint` validation (`HTTP 422`) and `matching_state_fingerprint` validation (`HTTP 409`) detect in-chain edits, truncation, metadata mismatch, and stale replays. However, `expected_state_fingerprint` and `expected_matching_fingerprint` are optional on `/decide`, `supporting_signals_snapshot`/`provenance` are outside the SHA-256 hash payload, and a malicious client holding `baseMatchingResponse` could still synthesize a brand-new, self-consistent decision sequence from scratch. True tamper-evidence and multi-user locking require server-side persistence.
4. **No Decision Reversal or Field-Correction Workflow Yet:** Review decisions are strictly immutable (`HTTP 409` on duplicate or opposite actions). Correcting a mistaken human confirmation currently requires resetting the session rather than recording an append-only compensating `REVOKE`/`SUPERSEDE` event. Likewise, there is no inline audited UI override for correcting a schema-valid Gemini transcription typo.
5. **Same-Page Multi-Document Isolation & Real-World Scan Validation:** Page-level slicing cannot crop sub-regions on a shared page (emitting `SHARED_PAGE_CONTAMINATION_RISK` warnings), and extraction has not yet been benchmarked on a corpus of noisy real-world scanned Indian MSME PDFs.
6. **Conservative Matching & Currency Trade-offs:** Exact canonical line-item description matching (`_canonical_description_key`) flags wording variations as unmatched line items, and ambiguous currency tokens like `Rs.` keep `iso_code=null` until a locale policy is introduced.
7. **Synchronous Extraction, In-Memory Scaling & Dev-Only Networking:** `POST /documents/extract` runs synchronously per HTTP request (with atomic per-PDF failure and no per-segment checkpointing), matching/review replay scale in memory per request, `backend/app/main.py` does not yet mount `CORSMiddleware` (relying on Vite's `/api` proxy), and `frontend/` carries 3 dev-only `npm audit` notices in Vitest test-runner packages (zero production runtime dependencies affected).
8. **No External Verification Integrations or Payable Verdicts:** ProofLedger operates solely on uploaded PDFs (no live GSTN, bank/Account Aggregator, or Tally/Zoho Books connectors) and deliberately withholds final payable amounts and legal/accounting determinations.

---

## 10. Implementation vs. Verification vs. Future Roadmap Matrix

| Capability | Status in Repository | Verification Basis |
| --- | --- | --- |
| In-memory PDF validation, 2-stage Gemini segmentation & page-sliced extraction (`POST /documents/extract` v2.0) | **Implemented & Tested** | Offline mocked unit/API tests (`test_pdf_utils.py`, `test_documents.py`) + live Gemini run on `synthetic_transaction_case_2.pdf` |
| Deterministic normalisation & exact-reference matching (`POST /documents/match` v1.0) | **Implemented & Tested** | Offline unit/API tests (`test_normalisation.py`, `test_matching.py`) + live HTTP proxy integration test |
| Transaction Evidence Graph with 3-way availability & direct vs. secondary evidence (`POST /documents/evidence-graph` v1.0) | **Implemented & Tested** | Offline unit/API tests (`test_evidence_graph.py`) + live HTTP proxy & browser E2E walkthrough |
| Evidence-Based Reconciliation, invoice presence vs. tax validity & global duplicate UTRs (`POST /documents/reconcile` v1.0) | **Implemented & Tested** | Offline unit/API tests (`test_reconciliation.py`) + live HTTP proxy & browser E2E walkthrough |
| Human-in-the-Loop Review queue, immutable confirm/reject, SHA-256 fingerprints & adversarial replay validation (`POST /documents/review/queue`, `/decide`) | **Implemented & Tested** | Offline functional & 10-scenario adversarial tests (`test_review.py`, `test_review_adversarial.py`) — **101 backend pytest tests passing** |
| 5-screen React + TypeScript workbench, Demo Fixture vs. Live Upload separation, partial failure retry & Provenance Drawer | **Implemented & Tested** | **23 frontend Vitest tests (6 files) passing**, `tsc` typecheck clean, production Vite build clean, live headless browser E2E verified on Synthetic Case 2 |
| PostgreSQL `ReviewDecisionRepository`, OAuth/JWT `get_reviewer_context()`, encrypted PDF object storage | **Proposed Future Work** | Extension points (`Protocol` & FastAPI dependency) defined; **not yet implemented** |
| Append-only `REVOKE`/`SUPERSEDE` review events & human-audited extraction field overrides | **Proposed Future Work** | **Not yet implemented** |
| Async extraction job queue, DB-indexed multi-tenant matching, CORS/TLS, real-world MSME scan benchmark, GSTN/bank/Tally connectors | **Proposed Future Work** | **Not yet implemented** |

