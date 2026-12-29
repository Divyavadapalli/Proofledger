# ProofLedger 2.0 — Phase 1 Progress Log

> **Last Updated:** 2026-12-29  
> **Phase:** Phase 1 — UX and Design Foundation (Complete; stopped before Phase 2)

## 1. Git & Baseline
- **Git Status:** `master` branch with **no commits yet** (`??` untracked working tree). No branch created or commits made in order to preserve all existing user work.
- **Baseline Tests Captured Before Edits:**
  - Frontend Vitest: `6 passed (6), 23 passed (23)`.
  - Backend pytest (prior Milestone 2): `104 passed`.

## 2. Files Created & Modified (Phase 1)
- **Created:**
  - `frontend/src/types/statusDimensions.ts` — 4 **independent** status dimensions (`DocumentProcessingState`, `AssertionEvidenceState`, `RelationshipState`, `PaymentLifecycleState`) + pure presentation mappers (zero backend changes).
  - `frontend/src/utils/formatCurrency.ts` — decimal-safe Indian lakh/crore formatter (`₹1,50,000`, `₹60,000`, `₹12,000`, preserves meaningful decimals, never silently rounds or guesses ambiguous symbols like `Rs.`/`$`).
  - `frontend/src/utils/formatCurrency.test.ts` — 5 unit tests covering INR grouping, decimals, negatives, nulls, and ambiguous symbols.
  - `frontend/src/views/ActivityView.tsx` — new **Activity** destination consolidating decision history, link-origin counts, session uploads, and collapsed technical fingerprints.
  - `docs/progress.md` — this log.
- **Modified:**
  - `frontend/src/index.css` — restrained neutral design tokens (`--pl-canvas`, `--pl-surface`, `--pl-border`, `--pl-ink`), font smoothing, clean `<details>` summary reset.
  - `frontend/src/components/TopBar.tsx` — upgraded to **4 primary destinations** (`Home`, `Transactions`, `Evidence`, `Activity`) keeping `WorkbenchView` backward-compatible.
  - `frontend/src/App.tsx` — added lightweight zero-dependency hash routing (`#/home`, `#/transactions/{summary|compare|conflicts}`, `#/evidence`, `#/activity`) and Transaction Workspace sub-tabs.
  - `frontend/src/components/ProvenanceChip.tsx` — quiet compact pill (`p.3 · doc_3`) with full technical metadata preserved in tooltip, `aria-label`, and drawer.
  - `frontend/src/components/ProvenanceDrawer.tsx` — raw IDs (`bundle_id`, `document_id`, `original_document_id`, `field_path`) collapsed inside **Technical & audit details** `<details>`.
  - `frontend/src/views/HumanReviewView.tsx` — collapsed raw `candidate_id` and `sha256:` state fingerprints inside `<details>` while keeping all safety warnings, supporting signals, two-step confirmation, and `HTTP 409` recovery prominent.
  - `frontend/src/views/ReconciliationView.tsx` — switched `formatAmount` to shared `formatCurrency`.
  - `frontend/src/App.edgecases.test.tsx` — updated test harness and nav button selector for the new `Home`/`Evidence` destinations.
  - `docs/implementation_roadmap_2.md` — marked Phase 1 complete.

## 3. Verification Results (Actual Runs)
- **Backend pytest (`backend\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`):** **`104 passed in 26.56s`**.
- **Frontend typecheck (`npm run typecheck`):** **Passed** (0 errors).
- **Frontend production build (`npm run build`):** **Passed** (`dist/assets/index-BC5AbplD.js`, `375.34 kB`, gzip `99.19 kB`).
- **Frontend tests (`npm test`):** **`7 passed (7), 28 passed (28)`** (23 existing + 5 new `formatCurrency` tests).

## 4. Deviations & Remaining Notes
- **Architectural Refinement Honored:** Did **not** collapse statuses into a single 7-state enum; implemented 4 independent dimensions in `statusDimensions.ts`.
- **Blueprint Conflict Note:** Kept existing `EpistemicBadge.tsx` preset map intact (avoiding breaking `Stage2Components.test.tsx` assertions and preserving every epistemic warning) while adopting the 4-dimension model in `ActivityView` and preparing for Phase 2 workspace consolidation.
- **Not Captured Here:** Visual before/after browser screenshots were not captured in this terminal session; recommend a quick visual pass in `npm run dev` on desktop & mobile widths before starting Phase 2.
- **Remaining:** Phase 0 Cloud Run deployment checks (Docker daemon start + deploy) and Phase 2 (Transaction Storyline, Payment Lifecycle Tracker, Unified Conflict & Action Engine) — **waiting for approval**.
