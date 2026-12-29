# ProofLedger — Hackathon Judge Q&A & Critical Technical Review

> **Prepared for:** Gemini 4 Sprints, Hyderabad Edition (27 December 2026)  
> **Verification Standard:** Every technical claim below is verified directly against the implemented ProofLedger v1.0 codebase in `/home/antigravity/proofledger`. Unimplemented capabilities are explicitly marked as **Future / Not Yet Implemented**. No performance benchmarks are fabricated, and production readiness is not claimed.

---

## Section 1: Problem & Market Need

### Q1. What real-world financial problem does ProofLedger solve for Indian MSMEs?
- **Strong spoken answer (30–45s):**  
  Indian MSME suppliers rarely get paid cleanly off a single invoice. Between a Purchase Order, a supplier invoice, a delivery challan with warehouse receipt annotations, buyer-side UTR payment advices, and accounts-payable emails about provisional holds, the financial truth is scattered across five or more unstructured PDFs. When quantities are disputed or deductions are informally withheld, small suppliers spend hours cross-checking documents manually and often accept short payments because they cannot assemble clean proof quickly. ProofLedger turns those messy document bundles into a traceable evidence trail showing exactly what matches, what conflicts, and what proof is still missing.
- **Technical follow-up explanation:**  
  ProofLedger models all 15 `DocumentType` enum values (purchase order, supplier invoice, tax invoice, delivery challan, warehouse receipt, combined delivery challan and warehouse receipt, payment advice, bank confirmation, buyer email, supplier email, debit note, credit note, quality report, other, and unknown) and preserves every extracted caveat—such as unsigned handwritten counts, receipt scope disclaimers, non-tax invoice disclaimers, unconfirmed payer advices, and provisional holds—all the way through the Evidence Graph and Reconciliation Report.
- **Relevant source files:**  
  `README.md`, `backend/app/models/documents.py` (`DocumentType`, `UncertaintyCategory`), `tests/fixtures/synthetic_transaction_case_2.pdf`.
- **Potential weakness or limitation to acknowledge:**  
  v1.0 has been validated on synthetic multi-document MSME test cases (such as Synthetic Case 2) rather than a large corpus of scanned real-world MSME documents from production customers; real-world Indian SME PDFs include poorer scans, regional stamps, and vernacular notes that still need field validation.

### Q2. Why is missing or contradictory evidence such a major pain point compared to simple invoice matching?
- **Strong spoken answer (30–45s):**  
  In B2B supply chains, the hardest disputes aren't missing invoices—they're partial or ambiguous evidence. A warehouse stamp might confirm *package receipt only*, not final quantity or quality acceptance. A buyer email might quote a provisional ₹12,000 hold without a debit note or quality report. A payment advice might say "Successful" on the buyer's portal before money clears in the supplier's bank. Traditional three-way matching collapses all of that into a pass/fail flag. ProofLedger preserves the exact epistemic status of each document so neither side treats unverified claims as settled facts.
- **Technical follow-up explanation:**  
  The backend enforces explicit enums rather than free-text tags: `EvidenceAvailabilityStatus` (`confirmed_linked`, `supplied_but_unlinked`, `not_supplied`), `EvidenceOrigin` (`direct_primary` vs. `reported_secondary`), `PaymentConfirmationClass` (`payer_advice_unconfirmed` vs. `bank_confirmed_settlement`), `HoldAgreementStatus` (`provisional_unagreed` vs. `approved_deduction`), and `InvoiceTaxValidityStatus` (`valid_tax_invoice`, `supplied_not_tax_valid`, `tax_validity_unconfirmed`, `no_invoice_supplied`).
- **Relevant source files:**  
  `backend/app/models/matching.py`, `backend/app/models/evidence_graph.py`, `backend/app/models/reconciliation.py`, `backend/app/services/reconciliation_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  Because v1.0 does not yet integrate with external systems (GSTN e-invoice portals, bank feeds, or ERP ledgers), ProofLedger can only inspect what is stated inside the uploaded PDFs; it cannot independently verify whether a UTR actually settled at a bank unless a supplier bank confirmation document is uploaded.

### Q3. Who is the primary user of ProofLedger during a dispute or reconciliation cycle?
- **Strong spoken answer (30–45s):**  
  The primary user is the accounts-receivable owner, finance manager, or proprietor at an Indian MSME supplier—or their Chartered Accountant—who needs to reconcile a buyer's remittance against what was ordered, dispatched, and invoiced. Instead of digging through email threads and WhatsApp-forwarded PDFs, they get one structured view of confirmed facts, discrepancies, missing proof they should request from the buyer, and candidate links they can explicitly confirm or reject.
- **Technical follow-up explanation:**  
  The workbench (`frontend/src/App.tsx`) maps directly to this workflow across five screens: `UploadPipelineView`, `TransactionOverviewView`, `ReconciliationView`, `DiscrepanciesView`, and `HumanReviewView`, backed by the slide-over `ProvenanceDrawer`.
- **Relevant source files:**  
  `frontend/src/App.tsx`, `frontend/src/views/TransactionOverviewView.tsx`, `frontend/src/views/ReconciliationView.tsx`, `frontend/src/views/DiscrepanciesView.tsx`, `frontend/src/views/HumanReviewView.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  v1.0 is a single-session, unauthenticated workbench without multi-user roles, buyer-supplier collaboration portals, or exportable dispute packs (PDF/CSV exports are future work).

---

## Section 2: Product Differentiation

### Q4. Why would an MSME use ProofLedger instead of existing accounting software (like Tally, Zoho Books, or ERP three-way matching)?
- **Strong spoken answer (30–45s):**  
  Accounting software like Tally or Zoho Books is a system of *record* for clean ledger entries—it assumes you already know which payment belongs to which invoice and whether a deduction is valid. ProofLedger sits **upstream** as an *evidence intelligence layer* for the messy, unstructured reality before posting to the books: multi-page scanned bundles, unreferenced challans, handwritten shortage notes, buyer emails with provisional holds, and payer-side UTR screenshots. We aren't replacing Tally; we're giving MSMEs the verified, source-linked evidence they need before recording settlements or disputing short payments.
- **Technical follow-up explanation:**  
  Standard accounting packages require structured entry of PO/invoice/GRN numbers and either fail or silently mis-post when references are missing or contradictory. ProofLedger handles unstructured multi-document PDFs via Gemini segmentation/extraction, refuses to force-merge unreferenced documents, isolates secondary email quotes from primary warehouse records, and produces an explicit `UnresolvedQuestion` checklist of missing primary artefacts (`quality_report`, `signed_shortage_claim`, `debit_note`, `supplier_bank_confirmation`).
- **Relevant source files:**  
  `README.md`, `backend/app/services/evidence_graph_service.py`, `backend/app/services/reconciliation_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  v1.0 does not yet have native connectors or export bridges into Tally, Zoho Books, or SAP. Today it operates as a standalone verification workbench; ERP/accounting integration is a post-hackathon milestone.

### Q5. How is ProofLedger different from a generic "Chat with your PDF" or LLM invoice extractor?
- **Strong spoken answer (30–45s):**  
  A generic LLM wrapper sends a PDF to a prompt and asks "How much does the buyer owe?"—which leads to hallucinated math, silent merging of unrelated documents, and unverified answers you can't defend in an audit or dispute. ProofLedger restricts Gemini strictly to **structured, page-isolated evidence extraction**. Every match, graph edge, discrepancy, duplicate-UTR check, and human review decision runs in deterministic Python with full page- and field-level provenance and zero fabricated financial verdicts.
- **Technical follow-up explanation:**  
  In `gemini_service.py`, Gemini is never called for matching, arithmetic, or adjudication. Down-pipeline services (`normalisation_service.py`, `matching_service.py`, `evidence_graph_service.py`, `reconciliation_service.py`, `review_service.py`) have zero LLM imports or network calls and are verified by 101 offline pytest tests.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py`, `backend/app/services/matching_service.py`, `backend/app/services/reconciliation_service.py`, `backend/app/services/review_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  Because ProofLedger refuses to guess or fuzzy-match ambiguous links and line descriptions automatically, it asks humans to review more edge cases than an aggressive "auto-reconcile everything" tool. We view this conservatism as a strength for financial trust, though power users may later want opt-in configurable matching policies.

### Q6. Why did you include a "Synthetic Demo Fixture Mode" in the UI—isn't that faking the demo?
- **Strong spoken answer (30–45s):**  
  Not at all—we designed Demo Fixture mode specifically so we *never* fake reconciliation logic. The fixture contains only the real captured Gemini v2.0 extraction JSON from our 5-page Synthetic Case 2 PDF. When you click it, the frontend sends that extraction live to our real FastAPI backend to execute `/match`, `/evidence-graph`, `/reconcile`, and `/review/queue` for real—and stamps a persistent `DEMO FIXTURE ACTIVE` badge in the top bar. If you want live Gemini extraction too, you switch to Live Upload mode and upload the exact same PDF.
- **Technical follow-up explanation:**  
  `frontend/src/state/ledgerStore.tsx` separates `dataSourceMode: "live_upload" | "demo_fixture"`. `loadDemoFixture()` loads `frontend/src/fixtures/synthetic_case_2_extraction.json` and calls `runDeterministicPipeline()`, which makes genuine HTTP `POST` calls to `/api/documents/match`, `/api/documents/evidence-graph`, `/api/documents/reconcile`, and `/api/documents/review/queue`. Zero reconciliation results are hardcoded.
- **Relevant source files:**  
  `frontend/src/fixtures/synthetic_case_2_extraction.json`, `frontend/src/fixtures/syntheticCase2.ts`, `frontend/src/state/ledgerStore.tsx`, `frontend/src/components/TopBar.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  In Demo Fixture mode, no binary PDF file exists in browser memory, so the Provenance Drawer displays verbatim excerpts and field provenance without an embedded PDF page iframe (whereas Live Upload mode renders the live PDF page preview via `Blob` URL).

---

## Section 3: Gemini Integration & Document Extraction

### Q7. Why use Gemini for extraction but deterministic logic for reconciliation?
- **Strong spoken answer (30–45s):**  
  Because perception and accounting require opposite strengths. Indian MSME PDFs are wildly unstructured—combined challans, warehouse stamps, handwritten margin notes, email screenshots—where multimodal Gemini can parse varied document layouts, identify document boundaries, and transcribe explicitly stated caveats into typed JSON without rigid per-vendor templates. Reconciliation, on the other hand, demands repeatability, exact `Decimal` math, strict reference rules, and explainable audit trails where an LLM's probabilistic nature is a liability. Putting a strict schema boundary between Gemini extraction and deterministic Python reconciliation keeps AI strictly in perception and guarantees 100% reproducible logic downstream.
- **Technical follow-up explanation:**  
  Gemini is invoked solely inside `GeminiDocumentExtractor` (`gemini_service.py`) using `google-genai` (`types.Part.from_bytes`, `temperature=0.0`, `response_mime_type="application/json"`, `response_schema=...`). Once `DocumentExtractionResponse` (schema v2.0) is produced, every subsequent stage (`EvidenceNormaliser`, `CrossDocumentMatcher`, `EvidenceGraphBuilder`, `EvidenceReconciliationEngine`, `EvidenceReviewService`) is 100% deterministic Python using `decimal.Decimal`.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py`, `backend/app/services/normalisation_service.py`, `backend/app/services/matching_service.py`, `backend/app/services/reconciliation_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  Deterministic downstream rules are only as accurate as the structured facts Gemini extracts upstream, and we have not yet benchmarked Gemini's OCR/transcription accuracy on a large corpus of noisy real-world MSME scans. If Gemini misreads a number or misses a caveat on a poor scan, deterministic reconciliation will faithfully reconcile that extracted value until a human catches it via provenance.

### Q8. How does ProofLedger handle a single PDF containing multiple different business documents?
- **Strong spoken answer (30–45s):**  
  Early in development, we tested a 5-page bundle containing a PO, invoice, delivery challan, payment advices, and buyer email in one Gemini call—and it collapsed the bundle into a single invoice and mixed a payment reference from page 4. So we engineered a two-stage pipeline: Stage 1 asks Gemini strictly to segment the PDF into logical document boundaries and types, with deterministic validation that no page is dropped or illegally overlapped. Stage 2 physically slices each segment's pages in memory using `pypdf` and extracts each document in isolation with bounded concurrency, then remaps slice page numbers back to the original PDF pages.
- **Technical follow-up explanation:**  
  `validate_and_normalize_segments()` (`gemini_service.py:131-251`) enforces integer bounds `1..page_count`, rejects duplicate segments, requires explicit `shares_page_with_other_documents=True` on any shared page (emitting a cross-document contamination warning), creates fallback `unknown` single-page segments for any `unassigned_pages`, and caps at `max_documents_per_pdf=20`. `slice_pdf_pages()` (`pdf_utils.py:62-91`) slices bytes strictly in memory (`io.BytesIO`), and `ThreadPoolExecutor(max_workers<=3)` executes Stage 2 atomically.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py` (`validate_and_normalize_segments`, `extract_documents_from_pdf`, `_extract_single_segment`), `backend/app/utils/pdf_utils.py` (`slice_pdf_pages`, `remap_slice_page`).
- **Potential weakness or limitation to acknowledge:**  
  Page-level slicing cannot crop sub-regions when two distinct documents share the *same* physical PDF page. For shared pages, ProofLedger passes a `region_hint` prompt and explicitly warns both in extraction and matching (`SHARED_PAGE_CONTAMINATION_RISK`) that strict isolation is not guaranteed.

### Q9. How do you handle incorrect extraction or malformed Gemini responses?
- **Strong spoken answer (30–45s):**  
  We defend against bad extractions at four layers. First, Gemini outputs are validated strictly against Pydantic schemas, and any out-of-range `source_page` or malformed JSON fails cleanly with `HTTP 502` rather than returning corrupt data. Second, deterministic post-extraction guards override unsafe LLM leaps—for example, automatically resetting `is_bank_confirmed` to `false` if Gemini marks a payer payment advice as bank-confirmed. Third, every extracted value carries a verbatim quote and page number so humans can spot extraction errors immediately in the Provenance Drawer. And fourth, multi-PDF uploads isolate failures per file so users can retry a failed file without losing succeeded ones.
- **Technical follow-up explanation:**  
  `_parse_response()` validates against `RawPdfSegmentation` / `DocumentExtractionPayload`; `remap_slice_page()` rejects hallucinated page indices; `_finalize_extracted_document()` enforces the `PAYER_PAYMENT_ADVICE` guard (`gemini_service.py:513-536`); `_call_generate_content_with_retry()` retries transient `503 UNAVAILABLE` at most once; and within one PDF, atomic failure prevents returning partial document lists. Across multiple PDFs, `ledgerStore.tsx` tracks per-file status (`pending`, `extracting`, `succeeded`, `failed`) with `retryFailedFile()`.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py` (`_finalize_extracted_document`, `_parse_response`, `_call_generate_content_with_retry`), `backend/app/utils/pdf_utils.py`, `frontend/src/state/ledgerStore.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  If Gemini produces a schema-valid but factually wrong transcription (for instance, reading `1,850` as `1,800` on a blurry scan), ProofLedger does not yet provide an inline UI editor to manually correct extracted field values and re-run normalisation; today a reviewer can see the mismatch via provenance, but field-level correction/override is a post-hackathon feature.

---

## Section 4: Architecture & Technology Choices

### Q10. Why FastAPI + Pydantic on the backend and React + TypeScript + Vite on the frontend?
- **Strong spoken answer (30–45s):**  
  In a financial evidence system, schema discipline is everything. Pydantic v2 gives us strict typed contracts, exact `Decimal` validation, literal invariants like `is_confirmed: Literal[False]` on candidate edges, and automatic OpenAPI docs via FastAPI—all sharing the exact same Python runtime as the official `google-genai` SDK and `pypdf`. On the frontend, TypeScript mirrors those Pydantic contracts 1:1 so UI components cannot invent or misinterpret epistemic statuses, while Vite's `/api` proxy keeps backend contracts clean without development CORS hacks.
- **Technical follow-up explanation:**  
  Backend runs Python 3.12 with FastAPI `0.168.0`, Pydantic `2.14.4`, `pydantic-settings`, `google-genai 3.9.0`, and `pypdf 7.3.1`. Frontend uses React 19, TypeScript 5.8, Vite 6, Tailwind CSS v4, and Vitest + React Testing Library. Every Pydantic `Decimal` field serializes as a JSON string (`DecimalString` in `frontend/src/types/contracts.ts`) to prevent JavaScript float precision drift.
- **Relevant source files:**  
  `backend/requirements.txt`, `backend/app/main.py`, `backend/app/config.py`, `frontend/package.json`, `frontend/vite.config.ts`, `frontend/src/types/contracts.ts`.
- **Potential weakness or limitation to acknowledge:**  
  `backend/app/main.py` does not yet mount `CORSMiddleware` because development traffic flows through Vite's `/api` proxy. Deploying frontend and backend on separate origins will require adding explicit CORS configuration or a reverse proxy.

### Q11. Why did you design six separate pipeline endpoints instead of one monolithic `/reconcile-pdf` endpoint?
- **Strong spoken answer (30–45s):**  
  Modularity, debuggability, and human-in-the-loop replay. Separating `/extract`, `/match`, `/evidence-graph`, `/reconcile`, and `/review/*` means expensive, probabilistic Gemini extraction runs once per PDF, while deterministic matching, graph building, reconciliation, and review replay can be re-executed instantly without ever re-calling Gemini or re-uploading PDFs. It also lets us test every deterministic stage offline with 101 automated pytest tests and makes each boundary independently auditable.
- **Technical follow-up explanation:**  
  Each stage has a versioned contract (`DocumentExtractionResponse` v2.0 → `MatchingResponse` v1.0 → `TransactionEvidenceGraph` v1.0 → `ReconciliationReport` v1.0 → `ReviewQueueResponse` / `ReviewDecisionResponse` v1.0). The `ReviewDecisionResponse` composes `EvidenceGraphBuilder` and `EvidenceReconciliationEngine` internally on the server when a human confirms a link so the UI receives an atomic regenerated state in one round trip.
- **Relevant source files:**  
  `backend/app/api/__init__.py`, `backend/app/api/documents.py`, `backend/app/api/matching.py`, `backend/app/api/evidence_graph.py`, `backend/app/api/reconciliation.py`, `backend/app/api/review.py`.
- **Potential weakness or limitation to acknowledge:**  
  Because v1.0 is stateless, orchestrating five sequential HTTP calls from the browser passes full JSON payloads back and forth over the wire. For large document bundles in production, server-side persistence with bundle/case IDs is needed to avoid repeatedly transmitting large JSON payloads.

### Q12. How do you protect API keys and uploaded financial documents?
- **Strong spoken answer (30–45s):**  
  `GEMINI_API_KEY` is loaded from `backend/.env` (excluded from Git) into a Pydantic `SecretStr` and is never logged or echoed in error responses—our exception handlers log only stage names and status codes, never document text or credentials. Uploaded PDFs are validated in 1 MB in-memory chunks up to 15 MB, sliced in `io.BytesIO`, and never written to server disk. Even encrypted PDFs and oversized page counts (>30 pages) are rejected before reaching Gemini.
- **Technical follow-up explanation:**  
  `Settings.gemini_api_key: SecretStr | None` (`backend/app/config.py:36-39`); `_read_upload_with_limit()` enforces `max_upload_size_bytes = 15 MB` (`api/documents.py:37-55`); `validate_pdf_bytes()` checks `%PDF-`, encryption, page tree integrity, and `max_pages = 30` (`pdf_utils.py:26-59`); `gemini_service.py` translates SDK exceptions into sanitized domain errors.
- **Relevant source files:**  
  `backend/app/config.py`, `backend/app/api/documents.py`, `backend/app/utils/pdf_utils.py`, `backend/app/services/gemini_service.py`, `.gitignore`.
- **Potential weakness or limitation to acknowledge:**  
  While ProofLedger does not persist uploaded PDFs on its own server, Live Upload mode *does* transmit raw PDF slices to Google's Gemini API over HTTPS. Enterprise MSME/CA deployments would also need HTTPS/TLS termination, authentication, tenant isolation, retention policies, and formal data-processing agreements.

---

## Section 5: Matching & Transaction Identification

### Q13. How do you avoid false-positive document matching?
- **Strong spoken answer (30–45s):**  
  We enforce a strict "explicit reference or don't merge" rule. ProofLedger only auto-links documents when they share an **exact canonical** PO, invoice, challan, or UTR reference—and even then, three deterministic conflict guards can block the link: a buyer/supplier mismatch on the shared reference, disjoint PO references across linked documents, or a multi-PO bridge document that would transitively glue two separate orders together. Even separator drift like `MAS/PO/26-1187` versus `MAS-PO-26-1187` is downgraded to a human-review candidate instead of silently merged.
- **Technical follow-up explanation:**  
  In `CrossDocumentMatcher.match_normalized_documents()` (`matching_service.py`), Step 1 checks Guard A (`PARTY_MISMATCH_ON_SHARED_REFERENCE`), Guard B (`CONFLICTING_CROSS_REFERENCES`), and Guard C (`DUPLICATE_DOCUMENT_REFERENCE`). Step 2 runs `_quarantine_conflicting_bridges()` to block bridge documents referencing ≥2 disjoint single-PO clusters. Step 3 builds connected components strictly from `LinkStatus.LINKED` edges. Separator-normalised matches (`alphanumeric_key` equality with differing `canonical`) emit `LinkStatus.CANDIDATE_AMBIGUOUS` (`auto_linked=False`).
- **Relevant source files:**  
  `backend/app/services/matching_service.py` (`match_normalized_documents`, `_quarantine_conflicting_bridges`), `backend/tests/test_matching.py`.
- **Potential weakness or limitation to acknowledge:**  
  Conservative matching trades recall for precision: when suppliers or buyers omit PO/invoice numbers on challans, payment advices, or emails (very common in Indian MSME trade), those documents remain unmatched until a human confirms them in `HumanReviewView`.

### Q14. Why are party-only matches not automatically confirmed?
- **Strong spoken answer (30–45s):**  
  Because an MSME supplier often ships 20 or 50 orders a year to the exact same buyer, often for the same SKU and similar rupee amounts. If you auto-linked a delivery challan or a ₹50,000 payment advice to a Purchase Order just because both say "Meridian Auto Systems" and "Deccan Fasteners," you would silently attach payment from last month's order to this month's invoice—corrupting the audit trail. Instead, ProofLedger keeps party-only overlaps strictly as unconfirmed candidates, explains *why* the document wasn't linked, and shows party, date, and quantity signals so a human can make the explicit call.
- **Technical follow-up explanation:**  
  `matching_service.py:456-488` emits `AmbiguousMatch(match_rule=MatchRule.PARTY_SIGNAL_ONLY, confidence=MatchConfidence.LOW_PARTY_SIGNAL_ONLY, auto_linked=False)`. `EvidenceGraphBuilder` places these in `candidate_edges` with Pydantic-enforced literals `is_confirmed: Literal[False]`, `auto_merged: Literal[False]`, and `grants_transaction_membership: Literal[False]`. `EvidenceReviewService` enriches each candidate with `party`, `date`, `amount`, `quantity`, and `currency` signals while explicitly emitting a `no_explicit_shared_reference` signal.
- **Relevant source files:**  
  `backend/app/services/matching_service.py`, `backend/app/models/evidence_graph.py` (`CandidateEdge`), `backend/app/services/review_service.py` (`_extract_supporting_signals`).
- **Potential weakness or limitation to acknowledge:**  
  In very high-volume environments where a single buyer-supplier pair has hundreds of unreferenced documents, scanning each unmatched document against all grouped documents and other unmatched documents (`O(U · N)`) could create noisy review queues without pagination, tighter date windows, or ranking/filtering improvements.

### Q15. How do you handle multi-PDF uploads and ambiguous formats like dates or currency symbols?
- **Strong spoken answer (30–45s):**  
  Every uploaded PDF becomes a numbered extraction bundle (`bundle_1`, `bundle_2`), and every document gets a globally unique ID like `bundle_1:doc_1` while preserving its original filename and bundle identity in every provenance reference. During normalisation, we never guess ambiguous formats: a numeric date like `05/06/2026` stays unparsed (`iso_date: null`, `AMBIGUOUS`) rather than guessing DD/MM versus MM/DD, and an ambiguous symbol like `$` or `Rs` keeps `iso_code: null` while unambiguous `INR` or `₹` normalises cleanly to `INR`. All raw text is always preserved alongside canonical values.
- **Technical follow-up explanation:**  
  `EvidenceNormaliser.normalize_bundles()` (`normalisation_service.py:376-410`) enforces unique cross-bundle IDs and checks duplicate IDs within a bundle. `normalize_date_value()` handles ISO, named months, and unambiguous numeric dates; `normalize_currency_value()` maintains explicit `ISO_CURRENCY_CODES`, `UNAMBIGUOUS_CURRENCY_MAP`, and `AMBIGUOUS_CURRENCY_TOKENS` (`$`, `¥`, `rs`, `rs.`, `rupee`, `rupees`, etc.).
- **Relevant source files:**  
  `backend/app/services/normalisation_service.py`, `backend/tests/test_normalisation.py`.
- **Potential weakness or limitation to acknowledge:**  
  Because Indian business documents frequently use `Rs.` for INR, marking `Rs.` as `AMBIGUOUS_SYMBOL` (since Sri Lankan, Pakistani, and Nepalese rupees also use `Rs.`) is maximally safe but may occasionally require a locale/workspace currency policy in production for India-only MSMEs.

---

## Section 6: Evidence Graph & Reconciliation

### Q16. Why build a Transaction Evidence Graph before running reconciliation?
- **Strong spoken answer (30–45s):**  
  Because reconciliation needs a clean, inspectable model of **what evidence exists, where it came from, and how strongly it is linked**. The Evidence Graph explicitly distinguishes three things that flat tables blur together: first, whether evidence is *confirmed linked*, *supplied in the upload but unlinked*, or *truly missing*; second, whether a number is *direct primary evidence* (like a warehouse receipt) or merely *reported secondary evidence* (like a buyer email repeating the warehouse's `1,850` count); and third, confirmed relationships versus unconfirmed candidates. Once that graph is built, the Reconciliation Engine runs cleanly over verified nodes without ever double-counting secondary quotes or contaminating confirmed transactions with unmatched files.
- **Technical follow-up explanation:**  
  `EvidenceGraphBuilder.build()` (`evidence_graph_service.py`) produces typed `TransactionNode`, `DocumentNode`, `EvidenceNode` (`EvidenceOrigin.DIRECT_PRIMARY` vs. `REPORTED_SECONDARY`, `is_independent_primary_evidence: bool`), `ContradictionOrUncertaintyNode`, `MissingEvidenceRequirement` (`not_supplied`), and `AvailableUnlinkedEvidence` (`supplied_but_unlinked`). In Synthetic Case 2, even though Gemini extracts `1,850` on the buyer email, the graph tags it `REPORTED_DELIVERY_EVIDENCE` (`is_independent_primary_evidence=False`), preventing double-counting.
- **Relevant source files:**  
  `backend/app/models/evidence_graph.py`, `backend/app/services/evidence_graph_service.py`, `backend/tests/test_evidence_graph.py`.
- **Potential weakness or limitation to acknowledge:**  
  Today the Evidence Graph is represented as a structured JSON graph and rendered as cards/matrices in the UI rather than an interactive node-link canvas diagram, and it lives in memory per request rather than in a persistent graph/relational store.

### Q17. How are duplicate UTRs detected across transaction groups?
- **Strong spoken answer (30–45s):**  
  Duplicate UTR detection runs **globally across the entire reconciliation request**, not just inside one transaction. As the engine processes every confirmed transaction case and the separate unresolved evidence section, it registers every canonical UTR in a single request-wide registry keyed by confirmation bucket and canonical UTR. If the exact same UTR appears twice—whether across two documents, two separate transaction groups, two different PDF bundles, or once in matched evidence and once in unmatched evidence—we retain the first occurrence as primary, suppress the duplicate from distinct payment counts, emit a `DUPLICATE_PAYMENT_UTR` discrepancy and high-priority question, and publish a request-wide `GlobalDuplicateUtrFinding` preserving provenance for every occurrence.
- **Technical follow-up explanation:**  
  `EvidenceReconciliationEngine.reconcile()` initializes `global_utr_registry: dict[tuple[str, str], list[DuplicateUtrOccurrence]]` (`reconciliation_service.py:222`) and passes it into `_build_payment_summary()` for every confirmed transaction case and for `unresolved_evidence`. Subsequent occurrences set `is_duplicate_utr=True` and record `duplicate_of_evidence_node_id`, `duplicate_of_document_id`, and `duplicate_of_transaction_id`. Step 3 (`reconciliation_service.py:263-312`) builds `GlobalDuplicateUtrFinding` objects with boolean flags `spans_multiple_documents`, `spans_multiple_transactions`, `spans_multiple_bundles`, and `spans_matched_and_unmatched`.
- **Relevant source files:**  
  `backend/app/services/reconciliation_service.py` (`reconcile`, `_build_payment_summary`), `backend/app/models/reconciliation.py` (`GlobalDuplicateUtrFinding`, `DuplicateUtrOccurrence`), `backend/tests/test_reconciliation.py`.
- **Potential weakness or limitation to acknowledge:**  
  Because v1.0 is stateless, global duplicate UTR detection only spans documents submitted within the **same reconciliation request**—it cannot yet detect a UTR reused from a batch uploaded last week (that requires server-side persistence). Also, keying by `(bucket_name, utr_canonical)` separates a payer advice and a matching supplier bank confirmation for the *same* UTR (so bank confirmation isn't wrongly suppressed as a duplicate of the advice), but it does not yet automatically link an advice UTR to its corresponding bank-confirmation UTR as a "corroborated pair."

### Q18. How do you distinguish a supplied non-tax invoice from a missing invoice?
- **Strong spoken answer (30–45s):**  
  In Synthetic Case 2, the supplier invoice explicitly says *"GST excluded. Synthetic test artefact, not a valid tax invoice."* Calling the invoice "missing" would be factually wrong—the document is right there on page 2 and linked to the PO. So we separate **invoice presence** from **tax-invoice validity**: the transaction shows `"invoice"` as `confirmed_linked`, sets `tax_validity_status` to `supplied_not_tax_valid`, flags `valid_tax_invoice_requirement_satisfied: false`, preserves the exact non-tax disclaimer with indexed provenance (`document_metadata.document_disclaimers[0]`), and raises a targeted question asking whether a valid GST tax invoice has been issued.
- **Technical follow-up explanation:**  
  `EvidenceGraphBuilder` evaluates `"invoice"` and `"valid_tax_invoice"` as distinct categories in `standard_categories` (`evidence_graph_service.py:590-597`), and `EvidenceReconciliationEngine._build_commercial_comparison()` constructs `InvoiceEvidenceAssessment` (`reconciliation_service.py:1098-1192`) covering all four `InvoiceTaxValidityStatus` states.
- **Relevant source files:**  
  `backend/app/models/reconciliation.py` (`InvoiceEvidenceAssessment`, `InvoiceTaxValidityStatus`), `backend/app/services/reconciliation_service.py`, `backend/app/services/evidence_graph_service.py`, `backend/tests/test_reconciliation.py`.
- **Potential weakness or limitation to acknowledge:**  
  Non-tax disclaimer detection currently relies on matching explicit disclaimer text (such as `"not a valid tax invoice"`) and `DocumentType.TAX_INVOICE` classification; it does not yet validate Indian GST statutory fields (GSTIN checksum, HSN/SAC codes, IRN/QR e-invoice verification).

---

## Section 7: Hallucination Prevention & Provenance

### Q19. How do you prevent unsupported conclusions or LLM hallucinations?
- **Strong spoken answer (30–45s):**  
  We prevent unsupported conclusions structurally, not just by asking the LLM nicely. First, Gemini is set to `temperature=0.0` with strict Pydantic schemas where unavailable fields must be `null`, and its system prompt explicitly forbids financial conclusions. Second, every logical document is physically sliced to its own PDF pages so Gemini cannot accidentally pull numbers from another page. Third, deterministic guards catch bad LLM classifications—like resetting bank-confirmed flags on payer advices and rejecting out-of-range page numbers. Fourth, every single downstream operation—matching, graph construction, reconciliation, and review—is 100% deterministic Python with zero LLM calls and explicit non-verdict schemas.
- **Technical follow-up explanation:**  
  - Page isolation: `slice_pdf_pages()` + `remap_slice_page()` (`pdf_utils.py`).
  - Deterministic post-extraction guard: resets `is_bank_confirmed=False` on payer payment advice (`gemini_service.py:513-536`).
  - Unambiguous parsing only: `normalisation_service.py` never guesses ambiguous dates or `$` currency.
  - Non-resolution literals: `ContradictionOrUncertaintyNode.resolved: Literal[False]`, `ReconciliationDiscrepancy.resolved: Literal[False]`, `CandidateEdge.is_confirmed: Literal[False]`.
  - Exact line-item matching: `_canonical_description_key()` never assumes "similar" item descriptions are identical (`reconciliation_service.py:982-1047`).
- **Relevant source files:**  
  `backend/app/services/gemini_service.py`, `backend/app/utils/pdf_utils.py`, `backend/app/services/normalisation_service.py`, `backend/app/models/evidence_graph.py`, `backend/app/models/reconciliation.py`.
- **Potential weakness or limitation to acknowledge:**  
  While ProofLedger eliminates *downstream* AI hallucination completely, Stage 1 segmentation and Stage 2 field transcription still depend on Gemini's visual/text reading accuracy—so subtle OCR/transcription mistakes (or bleed on shared-page documents) remain possible and rely on human inspection via provenance.

### Q20. How does end-to-end provenance work, and how can a user verify a discrepancy against the source document?
- **Strong spoken answer (30–45s):**  
  Every single fact in ProofLedger carries a structured `ProvenanceRef` containing its bundle ID, original PDF filename, unique document ID, original document ID, 1-indexed source page number(s), exact field path, and verbatim source excerpt. That provenance object flows untouched from Gemini extraction through normalisation, matching, the Evidence Graph, Reconciliation discrepancies, and Human Review decisions. On any screen in the workbench, clicking a `ProvenanceChip` opens our slide-over **Source & Provenance Inspector**, showing the exact quote, field path, document caveats, and—for live-uploaded PDFs—an embedded PDF preview jumped straight to that page.
- **Technical follow-up explanation:**  
  During Stage 2, Gemini emits slice-relative `source_page` numbers which `remap_slice_page()` maps back to original PDF page numbers. `EvidenceNormaliser` wraps every field into `ProvenanceRef`. `ProvenanceDrawer.tsx` resolves `documentId` against active graph/matching state, highlights the matching row in the `Field-Level Provenance` table, and renders `<iframe src="${pdfObjectUrl}#page=${primaryPage}">` when the uploaded PDF `Blob` URL is present in browser memory.
- **Relevant source files:**  
  `backend/app/utils/pdf_utils.py` (`remap_slice_page`), `backend/app/models/matching.py` (`ProvenanceRef`), `frontend/src/components/ProvenanceChip.tsx`, `frontend/src/components/ProvenanceDrawer.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Provenance is currently **page- and field-level** (with verbatim text quote), not pixel-level bounding-box highlighting on the rendered PDF image. Adding visual bounding-box overlays on scanned PDFs is a strong post-hackathon UX enhancement.

---

## Section 8: Human-in-the-Loop Review

### Q21. How does the Human-in-the-Loop Review workflow keep human confirmations separate from automatic links?
- **Strong spoken answer (30–45s):**  
  We never overwrite or mutate the original automatic matching baseline. Both the backend and frontend preserve the original automatic `MatchingResponse` immutably, while every human confirmation creates a frozen `ReviewDecisionRecord` (`revdec:1`, `revdec:2`) tagged with `MatchRule.HUMAN_REVIEW_CONFIRMED`, `MatchConfidence.HUMAN_CONFIRMED`, and `ConfirmedEdgeType.HUMAN_CONFIRMED_LINK`. In the UI and API, `automatic_confirmed_links` and `human_confirmed_links` are always listed separately, and confirming one candidate never silently confirms sibling candidates involving the same document.
- **Technical follow-up explanation:**  
  `EvidenceReviewService._validate_base_matching()` explicitly rejects any `matching_response` that already contains `HUMAN_REVIEW_CONFIRMED` links (`review_service.py:955-963`), forcing all human decisions to replay cleanly through `existing_decisions`. `ledgerStore.tsx` stores `baseMatchingResponse` separately from `updatedMatchingResponse` and always sends `baseMatchingResponse` + `decisionHistory` to `/review/queue` and `/review/decide`.
- **Relevant source files:**  
  `backend/app/services/review_service.py`, `backend/app/models/review.py` (`ConfirmedLinkSummary`, `LinkOrigin`), `frontend/src/state/ledgerStore.tsx`, `frontend/src/views/HumanReviewView.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Confirming a link currently triggers a full deterministic replay of `existing_decisions`, graph reconstruction, and reconciliation regeneration on the request payload. That is fast for small bundles, but very long decision chains would benefit from persisted materialized state.

### Q22. What happens when a reviewer confirms an incorrect candidate?
- **Strong spoken answer (30–45s):**  
  In implemented v1.0, review decisions are **strictly immutable and cannot be reversed via API**—attempting to flip a confirmation into a rejection or reassign the document to another transaction returns `HTTP 409 Conflict` to protect audit integrity. To reduce mistakes upfront, the UI requires an explicit two-step confirmation panel and blocks double clicks. If a wrong link is confirmed, it stays isolated to that single candidate, tagged `HUMAN_CONFIRMED` with its `review_decision_id` separate from automatic links. Today in stateless v1.0, fixing that mistake requires clicking **Reset Session** and re-reviewing; in a future persisted version, we plan to add an append-only compensating `REVOKE` or `SUPERSEDE` event rather than mutating history.
- **Technical follow-up explanation:**  
  - **Implemented today:** `ReviewDecisionRecord` uses `ConfigDict(frozen=True)`. In `apply_decision()` (`review_service.py:808-821`), submitting a duplicate or opposite action on an already-decided `candidate_id` raises `ReviewConflictError` (`HTTP 409`), and `_assert_confirmation_allowed()` blocks confirming an already-assigned document into another transaction (`HTTP 409`). In `HumanReviewView.tsx`, `pendingConfirm` enforces two-step confirmation and `inFlightGuardRef` prevents duplicate concurrent requests.
  - **Proposed future functionality (Not Yet Implemented):** Append-only `REVOKE` / `SUPERSEDE` audit records with mandatory rationale and authenticated reviewer attribution inside a persisted `ReviewDecisionRepository`.
- **Relevant source files:**  
  `backend/app/models/review.py` (`ReviewDecisionRecord`), `backend/app/services/review_service.py` (`apply_decision`, `_assert_confirmation_allowed`), `frontend/src/views/HumanReviewView.tsx`, `frontend/src/components/TopBar.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Not having a first-class append-only compensating event (`REVOKE` / `SUPERSEDE`) is a real usability gap for human error recovery today; resetting the whole stateless session loses other valid decisions made in the same session.

### Q23. What are the limitations of stateless review sessions, and how does your stale-state protection work?
- **Strong spoken answer (30–45s):**  
  We are completely transparent about this: stateless v1.0 has no database and no user login yet, so refreshing or closing the tab clears session state—communicated via a persistent warning banner and a browser unload prompt. For integrity within a session, we enforce two distinct layers of SHA-256 fingerprints: every replayed `ReviewDecisionRecord` must match the base `matching_state_fingerprint` (`HTTP 409`) and chain cleanly via its mandatory `prior_review_state_fingerprint` (`HTTP 422`), while `/review/decide` also accepts optional top-level `expected_state_fingerprint` and `expected_matching_fingerprint` guards (`HTTP 409`) that our frontend always sends. Even so, we **do not** claim a stateless audit trail is tamper-proof—true non-repudiation, multi-user locking, and verified reviewer identity require server-side persistence and authentication.
- **Technical follow-up explanation:**  
  Exact fingerprint validation rules in `review_service.py` & `models/review.py`:
  1. `ReviewDecisionRecord.matching_state_fingerprint` (**required** in schema, checked on `/queue` and `/decide`): mismatch raises `StaleReviewStateError` → **`HTTP 409`**.
  2. `ReviewDecisionRecord.prior_review_state_fingerprint` (optional in Pydantic `str | None = None`, but **mandatory at runtime** in `_replay_decisions()` on both `/queue` and `/decide`): `None` or mismatch against `compute_review_state_fingerprint(matching_fp, applied_so_far)` raises `InvalidReviewHistoryError` → **`HTTP 422`**.
  3. `ReviewDecisionRequest.expected_state_fingerprint` (**optional** in schema, `/decide` only): validated when non-null after replaying `existing_decisions`; mismatch → **`HTTP 409`**. Always sent by `ledgerStore.tsx:649`.
  4. `ReviewDecisionRequest.expected_matching_fingerprint` (**optional** in schema, `/decide` only): validated when non-null before replay; mismatch → **`HTTP 409`**. Always sent by `ledgerStore.tsx:650`.
  - `compute_review_state_fingerprint()` (`review_service.py:197-229`) hashes `matching_state_fingerprint` and 17 per-decision fields (`decision_id`, `candidate_id`, `action`, source metadata/pages, target fields, `resulting_transaction_id`, `rationale`, `reviewer`, UTC `decided_at`, and both prior fingerprints). `supporting_signals_snapshot` and `provenance` are not included in the hash payload, though `provenance` metadata is cross-checked against `doc_by_id` during `_replay_decisions()`. Clean extension points (`ReviewDecisionRepository`, `get_reviewer_context()`) are already in place for future DB and auth integration.
- **Relevant source files:**  
  `backend/app/models/review.py`, `backend/app/services/review_service.py` (`ReviewDecisionRepository`, `compute_matching_state_fingerprint`, `compute_review_state_fingerprint`, `_replay_decisions`, `apply_decision`), `backend/app/api/review.py` (`get_reviewer_context`), `backend/tests/test_review_adversarial.py`, `frontend/src/state/ledgerStore.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Because the client holds and submits `existing_decisions` and both top-level `expected_*_fingerprint` fields are optional on `/decide`, a malicious caller could omit those guards or fabricate a brand-new, internally consistent decision history from scratch against the same `baseMatchingResponse` (or alter unhashed `supporting_signals_snapshot` entries on a standalone replay). Server-side persistence + authenticated sessions are required to close that threat model.

---

## Section 9: Financial Accuracy & Safety

### Q24. Why is a final payable balance deliberately withheld in v1.0?
- **Strong spoken answer (30–45s):**  
  Because computing a single "net payable = ₹28,000" on incomplete, disputed evidence is financially dangerous and legally misleading. In Synthetic Case 2, the invoice isn't even a valid GST tax invoice, the warehouse receipt explicitly disclaims final quantity and quality acceptance, Lot B's count is still pending, the `1,780` handwritten number is unsigned and undated, both UTRs are unconfirmed payer advices, and the ₹12,000 hold is explicitly provisional and unagreed. Subtracting unconfirmed advices and unagreed holds from an invoice would manufacture a false liability figure. ProofLedger deliberately withholds a settlement verdict until primary evidence resolves those gaps—and states that boundary verbatim in the report.
- **Technical follow-up explanation:**  
  Every schema (`matching.py`, `evidence_graph.py`, `reconciliation.py`, `review.py`) explicitly excludes net payable / balance due fields. `ReconciliationSummary.reconciliation_verdict_withheld_reason` (`reconciliation.py:516-522`) is rendered prominently in both `TransactionOverviewView` and `ReconciliationView`. Numeric comparisons are strictly factual `Decimal` deltas (e.g., `1850 - 2000 = -150` dispatched vs. received) with zero deduction or settlement math.
- **Relevant source files:**  
  `backend/app/models/reconciliation.py` (`ReconciliationSummary`), `backend/app/services/reconciliation_service.py`, `frontend/src/views/TransactionOverviewView.tsx`, `frontend/src/views/ReconciliationView.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Finance teams and CFOs will eventually want a conditional scenario breakdown (e.g., *"undisputed confirmed baseline vs. disputed exposure"* once a transaction has a complete, bank-confirmed evidence chain). Even then, any future figure must remain explicitly conditional and separated by evidence confidence tier.

### Q25. How do you distinguish payer-side payment advice from bank-confirmed settlement?
- **Strong spoken answer (30–45s):**  
  A buyer's payment advice saying "Successful" or "Processed" only proves the buyer's system *initiated* or logged a payout—it does not prove funds credited the supplier's bank account. ProofLedger enforces this distinction at **three** layers: first, Gemini extracts `evidence_source` and `is_bank_confirmed`, and a deterministic post-extraction guard automatically resets `is_bank_confirmed` to `false` if Gemini over-claims on payer advice. Second, normalisation classifies every record into `PaymentConfirmationClass` (`payer_advice_unconfirmed` vs. `bank_confirmed_settlement`). Third, the Evidence Graph and Reconciliation Engine keep unconfirmed advices strictly separated from `confirmed_bank_settlements` and raise a high-priority `supplier_bank_confirmation_required` question.
- **Technical follow-up explanation:**  
  - Layer 1: `gemini_service.py:513-536` deterministic guard resets `is_bank_confirmed=False` on `PAYER_PAYMENT_ADVICE` (and `PAYMENT_ADVICE` with `UNKNOWN` source) and logs a warning.
  - Layer 2: `classify_payment_confirmation()` (`normalisation_service.py:335-347`) grants `BANK_CONFIRMED_SETTLEMENT` **only** when `evidence_source` is `SUPPLIER_BANK_CONFIRMATION` or `BANK_STATEMENT` **and** `is_bank_confirmed is True`.
  - Layer 3: `reconciliation_service.py:1566-1576` re-verifies all three conditions (`BANK_CONFIRMED_SETTLEMENT` node kind, enum class, and `is_bank_confirmed is True`) before placing an item in `confirmed_bank_settlements`.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py`, `backend/app/services/normalisation_service.py`, `backend/app/services/evidence_graph_service.py`, `backend/app/services/reconciliation_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  If someone uploads a forged or misclassified PDF titled "Bank Confirmation," ProofLedger takes the uploaded document at face value because it has no live Account Aggregator or bank API feed integration yet.

### Q26. How do you distinguish provisional holds from approved deductions?
- **Strong spoken answer (30–45s):**  
  Buyers routinely email suppliers saying "We're holding ₹12,000 provisionally for shortage/damage" without issuing a GST debit note, quality report, or signed shortage claim. Treating that email as a valid deduction directly hurts an MSME's cash flow. ProofLedger captures `is_provisional`, `is_agreed_deduction`, and `missing_supporting_documents` during extraction, classifies the item deterministically via `classify_hold_agreement()`, separates `provisional_holds` from `approved_deductions` in both the Evidence Graph and Reconciliation Report, never subtracts holds from invoice totals, and opens a `provisional_hold_resolution` question listing the exact missing artefacts (debit note, quality report, signed final count, approved deduction calculation).
- **Technical follow-up explanation:**  
  `classify_hold_agreement()` (`normalisation_service.py:350-356`) assigns `PROVISIONAL_UNAGREED` whenever `is_provisional is True` OR `is_agreed_deduction is False`. `APPROVED_DEDUCTION` requires the strict conjunction `is_provisional is False and is_agreed_deduction is True`, which is re-checked in `_build_holds_summary()` (`reconciliation_service.py:1785-1790`). Anything ambiguous lands in `unspecified_or_disputed_holds`.
- **Relevant source files:**  
  `backend/app/models/documents.py` (`ProvisionalHold`), `backend/app/services/normalisation_service.py` (`classify_hold_agreement`), `backend/app/services/reconciliation_service.py` (`_build_holds_summary`).
- **Potential weakness or limitation to acknowledge:**  
  Approval classification depends on the source document's stated flags rather than verifying counterparty bilateral signatures or formal GST credit/debit note filings against GSTN.

---

## Section 10: Scalability, Limitations & Future Roadmap

### Q27. What would be required before production deployment?
- **Strong spoken answer (30–45s):**  
  ProofLedger v1.0 is a tested, demonstrable MVP—not production-ready yet. Before putting real MSME financial data on it, six things are essential: first, a relational database (PostgreSQL) implementing our `ReviewDecisionRepository` protocol with transactional optimistic locking and encrypted object storage for source PDFs; second, real authentication, RBAC, and tenant isolation wired into `get_reviewer_context()`; third, an asynchronous job queue for PDF extraction instead of synchronous HTTP calls; fourth, append-only decision revocation/superseding and inline extraction-correction workflows; fifth, CORS, rate limiting, observability, and audit-log retention; and sixth, evaluation against real-world noisy scanned MSME PDFs plus India-specific DPDP compliance and data-handling policies.
- **Technical follow-up explanation:**  
  The codebase was deliberately structured with clean seam boundaries so productionization doesn't require rewriting core logic: `ReviewDecisionRepository` (`review_service.py:103-120`), `get_reviewer_context()` (`api/review.py:35-41`), dependency-injected service providers in `app/api/*.py`, and `Settings` via `pydantic-settings` (`app/config.py`).
- **Relevant source files:**  
  `backend/app/services/review_service.py` (`ReviewDecisionRepository`), `backend/app/api/review.py` (`get_reviewer_context`), `backend/app/main.py`, `README.md`.
- **Potential weakness or limitation to acknowledge:**  
  No database migrations, background workers, TLS/CORS config, load testing, or security penetration testing exist in the repository today.

### Q28. How would this scale to thousands of suppliers and millions of documents?
- **Strong spoken answer (30–45s):**  
  Two completely different scaling paths apply because we separated AI perception from deterministic reconciliation. For **extraction** (the external API bottleneck), we would move from synchronous HTTP calls to an asynchronous worker queue with per-tenant rate limiting, content-hash deduplication so identical PDFs are never re-extracted, and object storage for sliced pages. For **matching and reconciliation**, quadratic complexity in v1.0 is specifically localized to Step 1's pairwise reference loop and Step 4's unmatched party-signal scan within a single stateless request (connected-component grouping is linear, and duplicate-UTR lookup is `O(1)` via hash map). At millions of documents, we would partition strictly by `(tenant_id, counterparty)` and index canonical references (`PO`, `invoice`, `challan`, `UTR`) in PostgreSQL B-tree indexes so exact matching and cross-batch duplicate-UTR checks become indexed lookups instead of in-memory pairwise scans.
- **Technical follow-up explanation:**  
  Exact verified complexity in v1.0 (for $N$ normalized docs, $R$ linkable refs/doc, $U$ unmatched docs, $P$ payments, $D$ prior decisions in one request):
  - **Extraction (`gemini_service.py`):** Synchronous per HTTP request with bounded `ThreadPoolExecutor(max_workers <= 3)`; capped at 15 MB, 30 pages, and 20 logical docs per PDF (`config.py`).
  - **Matching (`matching_service.py`):** Step 1 pairwise canonical/separator-drift loop (`lines 143-320`) is $O(N^2 \cdot R^2)$; Step 2 bridge quarantine is $O(N \cdot E)$; Step 3 connected-component DFS is linear $O(N + E_{\text{linked}})$; Step 4 unmatched party-signal scan is $O(U \cdot N)$.
  - **Reconciliation (`reconciliation_service.py`):** Linear in graph nodes/discrepancies; request-wide duplicate UTR detection uses a dict (`global_utr_registry`), which is $O(1)$ average lookup per payment ($O(P)$ total).
  - **Human Review Replay (`review_service.py`):** `_discover_pending_candidates()` is $O(U \cdot N)$ and runs once per prior decision inside `_replay_decisions()` (and `apply_decision()` runs replay twice: pre-append validation + post-append materialisation) → $O((D + 1) \cdot U \cdot N)$.
  - **At scale (Future / Not Yet Implemented):** Invert reference matching to PostgreSQL indexed reference tables, persist materialized graph/review state per `(tenant_id, counterparty)`, and run async extraction workers.
- **Relevant source files:**  
  `backend/app/config.py`, `backend/app/services/gemini_service.py`, `backend/app/services/matching_service.py`, `backend/app/services/review_service.py`, `backend/app/services/reconciliation_service.py`.
- **Potential weakness or limitation to acknowledge:**  
  We have not benchmarked throughput or latency under load. While the current in-memory stages handle typical multi-PDF case bundles comfortably, submitting thousands of documents or very long decision histories in a single stateless API request would hit quadratic pairwise matching and full-history replay bottlenecks.

### Q29. What happens if Gemini is rate-limited, returns 503, or is offline during a live workflow?
- **Strong spoken answer (30–45s):**  
  ProofLedger fails loudly and safely rather than silently dropping documents or fabricating fallback results. Inside `POST /documents/extract`, transient Gemini `503` errors are automatically retried **once** after a brief delay (`0.5s`), whereas `429` rate limits fail immediately to `HTTP 429` without hammering quota, and invalid model/schema responses return `HTTP 502` with atomic failure so a multi-page PDF never returns a silently truncated document list. On the frontend, if a user uploads 5 separate PDFs and 1 fails due to a transient Gemini error, the 4 succeeded extractions are preserved and the user can retry just the failed file—or run reconciliation on the 4 succeeded bundles. And if the backend itself is offline, the UI surfaces a clear offline banner with a manual Recheck button.
- **Technical follow-up explanation:**  
  - Backend: `_call_generate_content_with_retry()` (`gemini_service.py:598-645`) retries **only** `503`/`UNAVAILABLE` once (`max_attempts=2`, `gemini_retry_delay_seconds=0.5`); `_handle_api_error()` maps 401/403 → `GeminiAuthenticationError` (`502`), 429/`RESOURCE_EXHAUSTED` → `GeminiRateLimitError` (`429`, **no retry**), 404 → `GeminiModelError` (`502`), 503 → `GeminiUpstreamError` (`503`).
  - Frontend: `ProofLedgerApiError` (`client.ts:36-60`) classifies status codes cleanly; `uploadAndExtractFiles()` & `retryFailedFile()` (`ledgerStore.tsx:384-597`) isolate multi-PDF failures; `TopBar` + `UploadPipelineView` monitor `GET /health`.
- **Relevant source files:**  
  `backend/app/services/gemini_service.py`, `backend/app/api/documents.py`, `frontend/src/api/client.ts`, `frontend/src/state/ledgerStore.tsx`, `frontend/src/views/UploadPipelineView.tsx`.
- **Potential weakness or limitation to acknowledge:**  
  Within a *single* large multi-document PDF, atomic failure means if segment 18 of a 20-document bundle fails (for example, hitting an unretried `429` rate limit or a persistent `503` after the single retry), the entire bundle extraction fails and must be retried from the start—there is no per-segment checkpointing yet.

---

## Critical Technical Review (Sceptical Judge Assessment)

*The following candid review evaluates ProofLedger v1.0 through the lens of a critical technical judging panel.*

### Five Strongest Engineering Decisions

1. **Strict Separation of Probabilistic Perception (Gemini) and Deterministic Financial Logic:**  
   Restricting Gemini solely to Stage 1 segmentation and Stage 2 page-sliced transcription (`gemini_service.py`) while running normalisation, matching, graph building, reconciliation, and review entirely in deterministic Python with `Decimal` arithmetic (`to_safe_decimal`) eliminates downstream LLM hallucination and makes every financial comparison reproducible and offline-testable (101 backend pytest tests + 23 frontend Vitest tests verified passing, zero live API calls in CI).
2. **Physical Page Slicing + Mandatory Page-Remapped Provenance:**  
   Learning from single-shot extraction failure on multi-document PDFs and implementing `slice_pdf_pages()` + `remap_slice_page()` (`pdf_utils.py`) ensures each logical document is extracted in isolation and every downstream fact, discrepancy, and review decision retains an unbroken `ProvenanceRef` chain back to bundle, file, page, field path, and verbatim quote.
3. **Epistemic Rigor Encoded Directly in Type Schemas:**  
   Instead of relying on UI copy alone, critical financial safety invariants are encoded in Pydantic types and enums: `confirmed_linked` vs. `supplied_but_unlinked` vs. `not_supplied`; `direct_primary` vs. `reported_secondary` (preventing secondary email quotes from double-counting as warehouse receipts); `payer_advice_unconfirmed` vs. `bank_confirmed_settlement`; `provisional_unagreed` vs. `approved_deduction`; `supplied_not_tax_valid` vs. missing invoice; and literal `is_confirmed: Literal[False]` on candidate edges.
4. **Refusal to Force-Merge or Manufacture Payable Balances:**  
   Enforcing exact-reference-only auto-linking with party/PO/bridge conflict guards (`matching_service.py`), keeping separator-drift and party-only matches strictly as unconfirmed candidates, isolating unmatched documents inside `unresolved_evidence`, and explicitly withholding a final payable balance protects users from silent data corruption—demonstrating genuine domain maturity over flashy "auto-magic" AI demos.
5. **Adversarially Hardened Human-in-the-Loop Review with Clean Persistence/Auth Seams:**  
   Preserving the immutable automatic `baseMatchingResponse` separately from human-confirmed links, validating mandatory `prior_review_state_fingerprint` hash chains (`HTTP 422`) and `matching_state_fingerprint` / optional `expected_*_fingerprint` stale-state guards (`HTTP 409`), testing 10 adversarial scenarios (`test_review_adversarial.py`), and defining `ReviewDecisionRepository` + `get_reviewer_context()` gives the project a disciplined path to persistence and auth without rewriting core business logic.

---

### Five Potential Technical Weaknesses

1. **Stateless Execution & Unauthenticated Audit Trail (Not Tamper-Proof):**  
   All review state lives in browser memory (`ledgerStore.tsx`), reviewer identity defaults to `unrecorded`, top-level `expected_state_fingerprint` / `expected_matching_fingerprint` are optional on `/review/decide`, and `supporting_signals_snapshot`/`provenance` are outside the SHA-256 hash payload. While in-chain edits, missing `prior_review_state_fingerprint`, and stale replays are caught, a determined client could fabricate a fresh, self-consistent decision sequence from scratch against `baseMatchingResponse`. Judges focused on enterprise finance will challenge this immediately.
2. **No Recovery Path for Human Review Mistakes or Extraction Errors:**  
   Because review decisions are strictly immutable (`HTTP 409` on duplicate or opposite actions) and there is no compensating `REVOKE`/`SUPERSEDE` event yet, a reviewer who confirms the wrong candidate must reset the entire session. Similarly, if Gemini misreads a single digit on a noisy scan, there is no human-audited field-override mechanism to correct the extracted value while preserving the original raw extraction.
3. **Brittleness on Real-World Noisy MSME Documents (Unvalidated Outside Synthetic Fixtures):**  
   Three areas will feel rigid on messy real-world Indian MSME PDFs:
   - *Exact canonical description matching* (`reconciliation_service.py`) flags minor wording variations between PO and invoice descriptions (e.g., `"Hex Steel Fasteners Gr 8.8"` vs. `"Grade 8.8 hexagonal steel fasteners"`) as unmatched line items (and `Rs.` stays `iso_code=null` as an ambiguous symbol).
   - *Same-page multi-document PDFs* rely on `region_hint` prompting without geometric cropping, leaving cross-document bleed possible.
   - *Real scanned PDFs* (skewed stamps, poor mobile photos, regional text, complex GST tax breakdowns) have not yet been benchmarked systematically.
4. **In-Memory Pairwise Stages, Replay Cost & Synchronous Extraction Bottleneck:**  
   `POST /documents/extract` runs synchronously inside a single HTTP request (and fails atomically across all segments of a PDF with no per-segment checkpointing), `matching_service.py` Step 1 (`O(N² · R²)`) and Step 4 (`O(U · N)`) operate pairwise in memory per request, and `review_service.py` replays full decision history twice on `/decide` (`O((D + 1) · U · N)`). This is clean for an MVP bundle, but will not scale directly to thousands of documents in one call or concurrent multi-user sessions without async workers and database indexing.
5. **No External Verification Integrations & Development-Only Networking:**  
   ProofLedger operates purely on uploaded PDFs—it cannot verify GSTIN/e-invoice IRNs against GSTN, verify UTR settlement via Account Aggregator / bank statement APIs, or sync with Tally/Zoho Books. In addition, `backend/app/main.py` lacks `CORSMiddleware` (relying on Vite's `/api` proxy), and `frontend/` still carries 3 dev-only `npm audit` notices in the Vitest test runner (zero production runtime dependencies affected, but worth knowing if a judge asks).

---

### Three Claims We Must Avoid Making

1. **DO NOT claim the audit trail is "tamper-proof" or "production-ready / enterprise-ready."**  
   *What to say instead:* "In stateless v1.0, mandatory `prior_review_state_fingerprint` chaining (`HTTP 422`) and `matching_state_fingerprint` / `expected_*_fingerprint` checks (`HTTP 409`) detect in-chain edits, truncation, and stale-state conflicts, and we've built clean `ReviewDecisionRepository` and `get_reviewer_context()` extension points—but true tamper-evidence, non-repudiation, and multi-user locking require server-side database persistence and authentication in the next milestone."
2. **DO NOT claim "zero hallucinations" or "100% extraction accuracy" (or quote invented accuracy/latency percentages).**  
   *What to say instead:* "We eliminate *downstream* AI hallucination by running all matching, graph construction, reconciliation, and review deterministically in Python—and we contain extraction risk via physical page slicing, schema validation, deterministic payment-advice guards, and click-through page-level provenance so humans can verify every figure against the source PDF."
3. **DO NOT claim ProofLedger calculates "exact payable amounts," replaces accounting software, or verifies bank/GST settlement live.**  
   *What to say instead:* "ProofLedger is an upstream evidence intelligence layer. It deliberately withholds final payable verdicts when evidence is incomplete or disputed, distinguishes payer advices from bank confirmations and non-tax invoices from valid GST tax invoices, and gives MSMEs a traceable checklist of discrepancies and missing proof."

---

### Three Highest-Impact Post-Hackathon Improvements

1. **Server-Side Persistence + Authentication + Append-Only Decision Revocation (`REVOKE`/`SUPERSEDE`):**  
   Implement `ReviewDecisionRepository` in PostgreSQL with transactional optimistic locking, wire JWT/OAuth identity into `get_reviewer_context()`, store uploaded PDFs in encrypted object storage (enabling persistent PDF preview across sessions), and add an append-only compensating `REVOKE` event so reviewers can safely correct mistakes without erasing audit history.
2. **Async Extraction Pipeline + Human-Audited Field Overrides & Bounding-Box Provenance:**  
   Move `POST /documents/extract` onto an asynchronous job queue with per-segment checkpointing/retries and content-hash deduplication; add a human-audited field-correction layer (preserving raw Gemini output alongside human-verified overrides with audit metadata); and upgrade `ProvenanceDrawer` with visual bounding-box highlights on scanned PDF pages.
3. **Real-World Indian MSME Evaluation Benchmark + Accounting/Bank Bridges:**  
   Build a real-world anonymized evaluation suite of noisy Indian MSME PDFs (scanned challans, multi-item GST invoices with CGST/SGST/IGST/HSN, WhatsApp-forwarded advices), add controlled SKU/line-item mapping review for non-identical PO/invoice descriptions, and connect upstream/downstream rails (bank statement / Account Aggregator UTR verification, GST e-invoice checks, and Tally/Zoho Books export).

---

## Five High-Risk Judge Questions to Rehearse

*These five probes directly target the sharpest real weaknesses in the current v1.0 prototype. Rehearse delivering each answer calmly, honestly, and in under 35 seconds.*

### Rehearsal 1: *"Your system is stateless and unauthenticated—isn't your SHA-256 audit chain security theatre if the client holds the history?"*
> **Spoken answer:**  
> "We explicitly don't claim the stateless v1.0 audit chain is tamper-proof. Today, mandatory `prior_review_state_fingerprint` chaining catches in-chain edits or truncation, and `expected_state_fingerprint` catches stale-state overwrites—and we've verified 10 adversarial cases in pytest. A malicious client holding the base matching payload could still craft a fresh history from scratch, which is why we separated `ReviewDecisionRepository` as a Python `Protocol` and `get_reviewer_context()` as a FastAPI dependency—so dropping in PostgreSQL and real auth closes that gap without rewriting review logic."

### Rehearsal 2: *"What if a finance clerk accidentally confirms the wrong delivery challan—how do they undo it?"*
> **Spoken answer:**  
> "First, the UI requires a two-step confirmation and blocks double submissions to prevent misclicks. If a wrong link is confirmed anyway, v1.0 decisions are strictly immutable—reversing via API returns `HTTP 409`—so it stays visibly tagged `HUMAN_CONFIRMED` separate from automatic links. Right now in our stateless prototype, fixing it means resetting the session; our very first post-hackathon feature is an append-only `REVOKE`/`SUPERSEDE` event so errors can be corrected without erasing audit history."

### Rehearsal 3: *"What happens when Gemini misreads a blurry scanned invoice number or quantity—doesn't your deterministic engine just reconcile garbage?"*
> **Spoken answer:**  
> "Yes—deterministic downstream rules can only be as accurate as the extracted facts, and we haven't benchmarked real-world noisy MSME scans yet. That's why we physically slice PDFs per document, validate schemas and page bounds strictly, enforce deterministic guards on payer payment advice, and attach page-level verbatim quotes to every figure so a human can spot a misread immediately in the Source Inspector. Adding an audited human field-override workflow is high on our post-hackathon roadmap."

### Rehearsal 4: *"In real Indian MSME trade, PO descriptions rarely match invoice descriptions character-for-character and `Rs.` is everywhere—won't your strict rules flood users with false exceptions?"*
> **Spoken answer:**  
> "Fair point—we deliberately chose high precision over silent false merges for v1.0. Exact description matching and treating `Rs.` as ambiguous prevent silent mis-linking or currency guessing, which is far worse in financial reconciliation than flagging an item for review. In production, the right path isn't silent fuzzy auto-merging—it's adding a tenant locale policy (like India-domestic `Rs.` → `INR`) and a human-confirmed SKU/line-item mapping step using the exact same review pattern."

### Rehearsal 5: *"If I'm an MSME owner, I just want to know how much the buyer owes me. Why won't ProofLedger tell me a final balance?"*
> **Spoken answer:**  
> "Because on disputed, incomplete evidence, a single payable number is a guess disguised as accounting truth. In Synthetic Case 2, the invoice isn't a valid GST tax invoice, Lot B's count is pending, the handwritten 1,780 is unsigned, the two UTRs have no bank confirmation, and the ₹12,000 hold is explicitly provisional. Subtracting unverified claims manufactures a wrong liability. ProofLedger gives the MSME the exact, source-cited proof checklist needed to close those gaps first—before posting a final number to Tally or Zoho Books."

