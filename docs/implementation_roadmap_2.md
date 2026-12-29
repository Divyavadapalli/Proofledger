# ProofLedger 2.0 — Phased Implementation Roadmap

> **Date:** 2026-12-29  
> **Principle:** Preserve every working v1.0 backend invariant and test (`104/104` pytest passing). Ship small, testable milestones — do **not** rewrite the core pipeline.

---

## Prioritised Backlog Summary

### A. Existing Issues / Gaps to Fix First
1. **Deploy-blocking (from `final_predeployment_audit.md`):** Verify `frontend` `npm ci && npm test && npm run typecheck && npm run build`; verify both Docker builds; pass `--build-arg VITE_API_BASE_URL=<backend-url>` on Cloud Run deploy.
2. **UX/Formatting:** Indian currency formatting (`₹1,50,000` via `en-IN` helper instead of `INR 150000.0`).
3. **Resilience:** Explicit HTTP timeout on `genai.Client` (`gemini_service.py`) and `AbortController` timeout in `frontend/src/api/client.ts`.
4. **Docs drift:** Clarify `gemini-3.5-flash` (Demo Fixture capture) vs. `gemini-helium` (live event model).

### B. Existing Features to Improve (High ROI, Low Risk)
- Consolidate 23 `EpistemicBadge` variants into 7 canonical UI states (keeping backend enums intact).
- Progressive disclosure for `ProvenanceChip` and `HumanReviewView` (hide raw `cand:...` and `sha256:...` behind collapsed "Audit Metadata").
- Slim merged header banner (Demo Fixture + Stateless Notice).
- Add lightweight hash/URL routing (`#/transactions/:id`) for Back/Forward navigation.

### C. New Capabilities Worth Building
- **P0:** Transaction Storyline (A), Unified Conflict Detector (B), Evidence-to-Action Engine (C), Payment Lifecycle Tracker (E), 7-State UI Taxonomy (I).
- **P1:** Dispute Evidence Pack Export (F), Template-First Buyer Communication Studio (D), Duplicate Upload & Revision Candidate Detection (H).
- **P2 (Post-Persistence):** Multi-delivery & consolidated payment allocation (G), append-only `REVOKE`/`SUPERSEDE` review decisions.

### D. Features to Reject / Postpone
- **Reject:** Automated payable-balance/settlement calculation, fuzzy auto-merging, autonomous email sending.
- **Postpone:** Live GSTN / Account Aggregator / Tally / Zoho connectors, pixel-level PDF bounding boxes, multi-tenant RBAC (until after PostgreSQL persistence & real MSME pilot).

---

## Small Implementation Milestones

### Phase 0 — Finish Hackathon Cloud Run Baseline (Milestone 3–4 from `plan.md`)
- Run `frontend` `npm ci && npm test && npm run typecheck && npm run build` and both Docker builds.
- Deploy two-service Cloud Run (`proofledger-backend` + `proofledger-frontend`) with Secret Manager, `PROOFLEDGER_ENVIRONMENT=production`, exact `PROOFLEDGER_CORS_ORIGINS`, `VITE_API_BASE_URL`, `--min-instances=0`, `--max-instances=2`, and budget alert.
- **Acceptance Criteria:** Deployed Demo Fixture + 1 Live Upload (`gemini-helium`) pass E2E checklist.
- **Regression:** Existing `104` backend tests + frontend suite stay green.

### Phase 1 — UX Clarity & Indian Formatting Foundation (**Complete — Verified 2026-12-29**)
- [x] Add `formatCurrency` / `formatIndianNumber` (decimal-safe, zero silent rounding) and unit tests (`formatCurrency.test.ts`).
- [x] Implement **4 independent status dimensions** (`DocumentProcessingState`, `AssertionEvidenceState`, `RelationshipState`, `PaymentLifecycleState`) in `statusDimensions.ts` (replacing the draft 7-state single enum per review feedback).
- [x] Quiet `ProvenanceChip` labels and collapse raw `candidate_id` / `sha256:` hashes in `ProvenanceDrawer`, `HumanReviewView`, and `ActivityView`.
- [x] 4-destination nav (`Home`, `Transactions`, `Evidence`, `Activity`) + lightweight zero-dependency hash routing (`#/transactions/{summary|compare|conflicts}`) + Transaction Workspace sub-tabs.
- [x] **Verified:** Backend `104 passed`, Frontend `tsc` clean, `vite build` clean, Vitest `7 files / 28 tests passed`.
- *Deferred to visual QA / Phase 2:* Manual desktop/mobile screenshot check; full consolidation of `EpistemicBadge` visual tones alongside the Transaction Storyline & Action Panel.

### Phase 2 — Dispute Intelligence Core (P0, 4–5 days, Deterministic Backend + UI)
- **Milestone 2.1 — Transaction Storyline (`storyline_service.py`):** Chronological events with undated/ambiguous dates grouped separately.
- **Milestone 2.2 — Payment Lifecycle Tracker:** Derived stages (`Issued` → `Acknowledged` → `Approved` → `Initiated` → `Advice Supplied` → `Bank Credit Verified`) strictly from verified document enums.
- **Milestone 2.3 — Unified Conflict Detector & Evidence-to-Action Engine:** Deduplicated `ConflictItem[]` + `ActionItem[]` with owner (`Buyer AP` / `Warehouse` / `Supplier Bank` / `Supplier Finance`) and completion condition.
- **Milestone 2.4 — New Transaction Workspace Layout:** 2-column summary + right action rail + tabs (`Overview`, `Storyline`, `Compare`, `Conflicts`, `Documents`).
- **Acceptance Criteria:**
  - Case 2 produces ordered storyline without guessing ambiguous dates.
  - Payment advices stop at `Advice Supplied` (`Bank Credit Verified` = `Not Verified`).
  - Provisional `₹12,000` hold generates an `ActionItem` requiring debit note/approval, never a deduction.
  - Zero LLM calls added; zero payable-balance math.
- **Regression:** New offline pytest suites (`test_storyline.py`, `test_actions.py`, `test_payment_lifecycle.py`) + existing `104` tests pass.

### Phase 3 — Export, Follow-Up & Duplicate/Revision Guards (P1, 4–6 days)
- **Milestone 3.1 — Dispute Evidence Pack Export:** Deterministic JSON + print-ready HTML/PDF view stamped with `review_state_fingerprint` & non-verdict disclaimer.
- **Milestone 3.2 — Buyer Communication Studio:** Template-first deterministic drafts grounded strictly in `ActionItem[]` + inline citation appendix; human edits & copies (zero auto-send; optional Gemini polish guarded by numeric-fact parity check).
- **Milestone 3.3 — Duplicate Upload & Revision Detection:** SHA-256 PDF hash duplicate warning + revision/cancelled invoice candidate detection (requiring human confirmation to mark `Superseded`).
- **Acceptance Criteria:** Exporting Case 2 includes all confirmed/human-confirmed links, contradictions, missing proof, and audit history; uploading the same PDF twice triggers duplicate warning; revised invoice never deletes original.
- **Regression:** Pytest coverage for duplicate SHA-256 hash, cancelled/revised invoice candidates, and numeric-fact guard on drafted messages.

### Phase 4 — Persistence, Auth & Real-World Validation (Production v2, 1–2 weeks)
- Implement `ReviewDecisionRepository` in **Cloud SQL (PostgreSQL)** with transactional optimistic locking.
- Store PDFs in **Google Cloud Storage** with signed URLs (enabling persistent `ProvenanceDrawer` previews across sessions).
- Wire JWT/OAuth into `get_reviewer_context()` + tenant isolation.
- Add append-only `REVOKE`/`SUPERSEDE` review event + cross-batch duplicate UTR indexing.
- Collect & benchmark 10–20 anonymized real Indian MSME PDF bundles before building **P2 Multi-Delivery & Payment Allocation**.
- **Acceptance Criteria:** Decisions & PDFs survive refresh/restart; cross-batch duplicate UTRs caught; real-world OCR error rates measured honestly.
