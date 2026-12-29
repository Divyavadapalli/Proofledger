# ProofLedger 2.0 — Product Discovery & Strategic Blueprint

> **Date:** 2026-12-29  
> **Scope:** Discovery and redesign planning only. Zero application source code modified.  
> **Epistemic Discipline:** Every statement below distinguishes **Verified Fact** (found in codebase or completed Case 2 tests), **Product Hypothesis** (domain belief needing real MSME validation), and **Proposed Capability** (not yet implemented).

---

## 1. Existing Product Baseline & Complete Data Flow

### Verified Data Flow (Traceable in Source Code)
```text
PDF Upload (frontend/src/views/UploadPipelineView.tsx)
  → POST /documents/extract (backend/app/api/documents.py, gemini_service.py, pdf_utils.py)
      [Source of truth: in-memory PDF bytes → Stage 1 RawPdfSegmentation → Stage 2 DocumentExtractionPayload v2.0]
  → POST /documents/match (normalisation_service.py, matching_service.py)
      [Source of truth: immutable baseMatchingResponse stored in ledgerStore.tsx]
  → POST /documents/evidence-graph (evidence_graph_service.py)
      [Source of truth: TransactionEvidenceGraph v1.0, regenerated on every review decision]
  → POST /documents/reconcile (reconciliation_service.py)
      [Source of truth: ReconciliationReport v1.0, regenerated on every review decision]
  → POST /documents/review/queue & /review/decide (review_service.py, api/review.py)
      [Source of truth: baseMatchingResponse + caller-supplied decisionHistory replayed via SHA-256 chain]
  → Presentation (frontend/src/App.tsx + 5 views + ProvenanceDrawer.tsx)
      [Single client state store: frontend/src/state/ledgerStore.tsx — zero backend persistence]
```

### Source of Truth Matrix (v1.0)
| State | Authoritative Owner | Lifespan |
| --- | --- | --- |
| Raw PDF binaries & preview URLs | Browser `ledgerStore.tsx` (`uploadedFiles[].objectUrl`) | Tab session |
| Base automatic match (`MatchingResponse`) | Browser `ledgerStore.tsx` (`baseMatchingResponse`, immutable) | Tab session |
| Human review decisions (`ReviewDecisionRecord[]`) | Browser `ledgerStore.tsx` (`decisionHistory`), re-validated per request by `review_service.py` | Tab session |
| Evidence Graph & Reconciliation Report | Backend deterministic output (`updatedMatchingResponse` → graph → report) | Derived per request |
| Duplicate UTR registry | `reconciliation_service.py` (`global_utr_registry` dict) | Single HTTP request |
| Reviewer identity | `api/review.py` (`get_reviewer_context()` → `identity_source="unrecorded"`) | Stubbed |

---

## 2. Case 2 Analysis — What Works & What Is Confusing or Incomplete

### Verified Working Behaviour (Code + Manual/Live Tests)
- PO (`MAS/PO/26-1187`) and Invoice (`DFC/INV/26-204`) both extracted as `₹150,000` / `2,000` units and auto-linked via exact PO reference.
- Invoice non-tax disclaimer (`supplied_not_tax_valid`) preserved separately from invoice presence (`confirmed_linked`).
- Delivery (`DFC/DC/26-091`): `2,000` dispatched, `1,850` physically received, `20` damaged, Lot A `1,200` counted, Lot B `800` pending, unsigned/undated handwritten `1,780` flagged `unverified_handwritten`.
- Payment advices (`MAS-UTR-261210-441` `₹60,000` and `MAS-UTR-261215-908` `₹50,000`) remain `payer_advice_unconfirmed` (`is_bank_confirmed: false`).
- Buyer email provisional hold (`₹12,000 INR`) remains `provisional_unagreed` (`is_agreed_deduction: false`).
- Missing evidence correctly lists valid tax invoice, supplier bank confirmation, approved deduction calculation, debit note, quality report, signed final count, and signed shortage claim.
- Human confirmation/rejection works, rejected candidates stay suppressed on queue reload, baseline stays immutable, and **no final payable amount is calculated**.

### Friction Points Identified in Current v1.0 Output & UI
1. **No chronological narrative:** Users must mentally piece together dates across 5 separate documents/cards to understand the sequence of events (*PO → Invoice → Dispatch → Receipt → Payment Advice → Hold Email*).
2. **Repeated findings across screens:** The same missing artefact or discrepancy (e.g., `quality_report`, `non-tax invoice`, `unconfirmed UTR`) appears in `TransactionOverviewView`, `ReconciliationView`, *and* `DiscrepanciesView` with duplicated `ProvenanceChip`s and caveats.
3. **Technical jargon exposed directly to suppliers:** Raw strings (`cand:doc_to_txn:bundle_1:doc_3->txn_1`, `delivery.physically_received_quantity`, `sha256:...` fingerprints) sit front-and-center in `HumanReviewView` and `ProvenanceChip`.
4. **No Indian currency formatting:** `ReconciliationView.tsx:31` formats as `INR 150000.0` rather than `₹1,50,000`.
5. **No clear "next action" or owner:** ProofLedger tells a supplier *what is missing*, but not *who owns it* (buyer accounts, warehouse, supplier bank) or how to draft a concise evidence-backed follow-up message.
6. **No exportable dispute record:** Suppliers cannot export a single clean summary packet for a buyer, Chartered Accountant, or formal dispute filing.
7. **Unverified model/fixture mismatch:** Demo Fixture JSON captures `gemini-3.5-flash` while Milestone 1 live verification ran `gemini-helium`.
8. **Single-case thinking:** Current UI presents `txn_1` well, but does not yet surface multi-delivery / consolidated payment allocation clarity or duplicate-upload/revision awareness.

---

## 3. Product Strategy: Financial Dispute Intelligence

### Verdict: **Yes — Evolve into Financial Dispute Intelligence (Upstream of Accounting)**
ProofLedger should **not** compete with Tally or Zoho Books as a ledger of record, nor become a generic "Chat with PDF" tool. Its defensible moat is turning fragmented, messy commercial proof into a **chronological, source-cited dispute-preparation workspace** without ever fabricating verdicts.

### Core Operational Problems of Indian MSME Suppliers
*(Labeled honestly by evidence status)*

| Operational Problem | Evidence Status | Notes |
| --- | --- | --- |
| Fragmented documents across PDFs/emails/WhatsApp | **Verified in domain & Case 2** | Directly modeled in Case 2 (`PO`, `Invoice`, `Challan`, `Payment Advice`, `Email`). |
| Unconfirmed payer-side payment advice vs. bank credit | **Verified in domain & Case 2** | Buyers send "Successful" screenshots before supplier bank settlement. |
| Provisional holds / unapproved deductions | **Verified in domain & Case 2** | Email holds without debit notes or quality reports erode supplier cash flow. |
| Partial / disputed deliveries & unsigned counts | **Verified in domain & Case 2** | Lot B pending, damaged units, unsigned handwritten `1,780`. |
| Delayed & short payments, missing GRNs | **Product Hypothesis** | High prevalence in Indian B2B manufacturing/trading; needs real MSME interviews to quantify. |
| Multiple deliveries / invoices vs. one consolidated payment | **Product Hypothesis** | Common in repeat-buyer MSME relationships; causes payment allocation ambiguity. |
| Revised / cancelled invoices & duplicate uploads | **Product Hypothesis** | Frequent around GST corrections; currently only exact duplicate primary refs are flagged (`ConflictType.DUPLICATE_DOCUMENT_REFERENCE`). |
| Difficulty assembling dispute packs (CA / MSME Samadhaan) | **Product Hypothesis** | High-value wedge; needs validation with 5–10 MSME suppliers & CAs. |

### Target Users & Value Proposition
- **Primary User:** Accounts Receivable owner, finance manager, or proprietor at an Indian MSME supplier (handling 20–500 B2B invoices/month with repeat buyers).
- **Secondary Users:** Chartered Accountant / external auditor (reviewing dispute readiness), Buyer AP contact (receiving structured evidence-backed clarification packs).
- **Core Journey:** `Upload Bundle` → `Understand What Happened (30s)` → `Resolve Ambiguous Links` → `Inspect Contradictions & Missing Proof` → `Request Missing Evidence / Export Dispute Pack`.
- **Value Proposition:** *"Know exactly what happened, what you can prove, what is still unverified, and what to ask the buyer next—without guessing balances or digging through five PDFs."*

---

## 4. Feature Discovery & Prioritisation

| # | Feature | User Problem | How It Works (Deterministic Core) | Required Data / Backend | Frontend | Deps / Risks | Complexity | Priority |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **A** | **Transaction Storyline** | Suppliers can't reconstruct event sequence from 5 PDFs | Build chronological list of `StorylineEvent`s from normalized docs (PO date, invoice date, dispatch, receipt, payment advice date, email sent date, human review decision). Flag undated/ambiguous dates in separate "Undated" group (never guess order). | Existing `NormalizedDocument` + `ReviewDecisionRecord` dates; new `storyline_service.py` or endpoint/field | Vertical calm timeline in Transaction Workspace with expandable source quote | Risk: ambiguous `05/06/2026` dates → keep explicitly "Date ambiguous" | **S** (1–2 days) | **P0** |
| **B** | **Evidence Conflict Detector** | Contradictions are buried inside separate cards | Unify existing `MatchConflict`, `Discrepancy`, `UncertaintyNote`, and cross-doc numeric/date/party/tax differences into one deduplicated `ConflictItem[]` grouped by severity & domain (`Quantity`, `Tax`, `Payment`, `Hold`, `Reference`). | Existing `matching_service.py`, `evidence_graph_service.py`, `reconciliation_service.py` | Clean Conflicts panel inside Transaction Workspace (no duplicate chips) | Risk: over-reporting minor wording diffs → keep exact canonical rules | **S** (1–2 days) | **P0** |
| **C** | **Evidence-to-Action Engine** | Missing proof is listed without owner or completion condition | Deterministically map each open discrepancy / missing requirement / unconfirmed payment to a deduplicated `ActionItem` (`action_id`, `owner`: Buyer AP / Warehouse / Supplier Bank / Supplier Finance, `required_artefact`, `blocking_reason`, `completion_condition`, `status`: Open / Waiting / Satisfied). | Existing `missing_evidence_requirements` + `unresolved_questions` | Action checklist with owner filter & status pill | Risk: legal advice creep → phrase strictly as factual evidence requests | **S–M** (2 days) | **P0** |
| **E** | **Payment Lifecycle Tracker** | Suppliers confuse "advice received" with "money received" | Track each payment record across explicit epistemic stages: `Invoice Issued` → `Acknowledged` → `Approved` → `Payment Initiated` → `Advice Supplied` → `Bank Credit Verified`. Mark unverified stages `Not Verified` (never infer progress). | Extend `PaymentEvidenceSummary` with stage array derived strictly from present docs | Horizontal/compact stepper per payment inside Transaction Workspace | Risk: implying bank credit when only advice exists → strict enum guards | **S** (1–2 days) | **P0** |
| **F** | **Dispute Evidence Pack (Export)** | Suppliers manually assemble screenshots/PDFs for buyers/CAs | Generate downloadable, deterministic JSON + print-ready HTML/PDF summary (transaction summary, storyline, confirmed vs. human-confirmed links, contradictions, missing proof checklist, audit history, non-verdict disclaimer). | Server endpoint or client print-view consuming existing backend schemas | "Export Evidence Pack" modal/print view | Risk: stale export if unsaved edits exist → stamp `review_state_fingerprint` & timestamp | **M** (2–3 days) | **P1** |
| **D** | **Buyer Communication Studio** | Writing polite, firm, fact-only follow-ups takes time | Generate **template-driven deterministic** drafts (optionally polished by Gemini *strictly* from verified `ActionItem` + `ProvenanceRef` facts, read-only diff preview, mandatory human review before copy/send). Zero auto-send. | Verified `ActionItem[]` + `ConflictItem[]`; optional `/communications/draft` | Slide-over Draft Composer with inline fact citations & "Copy Draft" | Risk: LLM inventing legal threats/balances → strict grounding + template fallback | **M** (2–3 days) | **P1** |
| **H** | **Duplicate & Revision Detection** | Duplicate PDFs, revised/cancelled invoices corrupt totals | SHA-256 content-hash check on uploaded PDFs (duplicate upload detection); detect invoice ref suffixes/revisions (`-R1`, `REV`, `cancelled`) and duplicate primary refs as explicit `superseded`/`duplicate` **candidates** (never auto-delete). | Upload SHA-256 hash + normalisation rule extensions | Duplicate upload toast + `Superseded Candidate` badge | Risk: false positive revision grouping → human confirms supersession | **M** (3–4 days) | **P1** |
| **I** | **Unified Evidence State Model** | 23 badge states create cognitive overload | Consolidate UI-facing assertion states to 7 canonical labels: `Extracted`, `Source-Verified`, `Corroborated`, `Human-Confirmed`, `Disputed`, `Superseded`, `Rejected` (while preserving strict backend epistemic enums underneath). | Backend mapping helper; keep existing enums intact for backward compatibility | Clean 7-state badge taxonomy in `EpistemicBadge.tsx` | Risk: losing nuance (`payer advice` vs `disputed`) → keep concise subtitle/tooltip | **S** (1–2 days) | **P0** |
| **G** | **Multi-Delivery & Payment Allocation** | 1 PO → multiple challans/invoices, 1 payment → multiple invoices | Explicit allocation graph nodes (`AllocationLink`: `allocated_amount`, `allocation_source`: explicit remittance vs. human-confirmed, `unallocated_remainder`). Never auto-allocate by FIFO/amount guess. | New persistence schema + allocation matcher + `reconciliation_service` update | Allocation table inside Transaction Workspace | High complexity without DB persistence & real test corpus | **L** (1–2 wks) | **P2** *(after DB)* |

### Explicitly Rejected / Postponed Ideas
- **Reject:** Automated payable-balance calculation or legal verdict generation (violates ProofLedger's core trust contract).
- **Reject:** Auto-merging documents by fuzzy party/amount/date similarity.
- **Reject:** Autonomous email sending to buyers (reputational/financial liability).
- **Postpone:** Live GSTN / Account Aggregator / Tally / Zoho Books connectors, pixel-level OCR bounding boxes, and multi-tenant RBAC until after PostgreSQL persistence & pilot validation.

---

## 5. AI vs. Deterministic Engineering Boundaries (2.0)

| Capability | Gemini Responsibility | Deterministic Python Responsibility | Requires Human Approval? | Uncertainty & Citation Handling | When Gemini Is Unavailable |
| --- | --- | --- | --- | --- | --- |
| PDF Segmentation & Extraction (Existing) | Detect doc boundaries, transcribe facts/caveats/quotes | Bounds validation, page slicing, `remap_slice_page`, `is_bank_confirmed=False` guard | Only for ambiguous links / spotting OCR errors | `source_page`, verbatim `source_text`, `warnings[]` | Fails cleanly (`502`/`429`/`503`); Demo Fixture works offline |
| Storyline (A) & Conflict Detector (B) | **None** | Chronological sorting, exact canonical comparison, deduplication | No (factual view) | Undated/ambiguous dates grouped separately; citations preserved | Works 100% offline |
| Evidence-to-Action (C) & Payment Lifecycle (E) | **None** | Rule-based mapping from gaps/discrepancies to owner & stage | No (marking external doc received requires upload/review) | Strict `Not Verified` stage labels | Works 100% offline |
| Duplicate & Revision Detection (H) | Extract `cancelled`/`revised` notice text if printed | SHA-256 file hash, ref matching, candidate flagging | **Yes** — human confirms supersession | Original document never deleted | SHA-256 & ref checks work offline |
| Buyer Communication Studio (D) | Optional prose polish *strictly* over supplied fact JSON | Deterministic template draft + post-check forbidding extra numbers/amounts not in input JSON | **Yes** — human edits & copies (never auto-sends) | Inline citation appendix listing exact doc/page refs | Deterministic template draft always available |
| Multi-Delivery / Payment Allocation (G) | Extract explicit remittance allocation tables | Sum checks (`Decimal`), unallocated delta display, conflict guards | **Yes** — any non-explicit allocation | Unallocated amounts stay explicitly unallocated | Works 100% offline |

**Zero-Hallucination Rule:** No AI-generated interpretation may ever mutate `MatchingResponse`, `TransactionEvidenceGraph`, `ReconciliationReport`, or `PaymentLifecycle` without deterministic validation and (where ambiguous) explicit human confirmation.

---

## 6. Key Risks & Trade-Offs
- **Stateless vs. Persistent:** Building P2 allocation or cross-batch duplicate detection before PostgreSQL creates throwaway code. Keep P0/P1 strictly compatible with stateless v1.0, then add DB persistence at the `ReviewDecisionRepository` seam.
- **Over-simplifying UI vs. Epistemic Rigor:** Hiding raw IDs/fingerprints in progressive disclosure must **not** obscure `Unconfirmed`, `Provisional`, or `Not Tax Valid` warnings.
- **Real-world MSME corpus gap:** Synthetic Case 2 validates the pipeline cleanly, but real scanned/handwritten Indian MSME PDFs are much messier; pilot with 5–10 anonymized real bundles before committing to complex allocation heuristics.
