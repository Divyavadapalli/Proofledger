# ProofLedger 2.0 — UX & Visual Redesign Blueprint

> **Date:** 2026-12-29  
> **Design Inspiration:** Linear (calm keyboard-first speed & crisp hierarchy), Stripe (trustworthy tabular financial typography & progressive disclosure), Ramp (action-oriented exception triage).  
> **Goal:** Make a real Indian MSME supplier understand any transaction in **under 30 seconds** without hiding epistemic integrity or technical proof.

---

## 1. Component-by-Component Audit of Existing v1.0 UI

| Existing Component | What Works Well | Friction / Redesign Needed |
| --- | --- | --- |
| `TopBar.tsx` | Clear API health dot, Demo Fixture badge, Reset confirmation | Developer-oriented numbered pipeline tabs (`1. Upload` → `5. Human Review`), sticky header + Demo banner + Stateless banner stack tall before content starts. |
| `EpistemicBadge.tsx` | Explicit text + dot (never color alone), strong tooltips | **23 states across 8 tones** causes badge fatigue. Consolidate visually to 7 canonical assertion states (plus quiet inline meta tags). |
| `ProvenanceChip.tsx` | Universal click-to-inspect pattern, accessible `aria-label` | Renders noisy `font-mono` strings (`file.pdf · doc_3 · p.3 · delivery.physically_received_quantity`). Convert to quiet source pills (`Challan · p.3`). |
| `ProvenanceDrawer.tsx` | Slide-over sheet, Escape key, live PDF `#page=N` preview | Clean pattern — keep! Upgrade quote highlighting, add keyboard `J`/`K` prev/next citation navigation, show raw internal IDs in a collapsible "Technical Details" footer. |
| `UploadPipelineView.tsx` | Drag-and-drop, per-file partial failure retry, Demo Fixture button | Clean; reframe as a lightweight modal/drawer or `Evidence` intake zone once transactions exist rather than the permanent home screen. |
| `TransactionOverviewView.tsx` | Honest non-verdict notice, 3-way availability matrix, unmatched separation | Card density is high; amounts lack Indian formatting (`₹1,50,000`). Needs a 30-second executive header + Storyline + "Needs Your Attention" summary. |
| `ReconciliationView.tsx` | Complete backend coverage (`978` lines), global duplicate UTR block | Too long vertically; mixes commercial, delivery, payment, holds, and unresolved items in one scrolling page. Format money as `₹1,50,000` (`en-IN`). |
| `DiscrepanciesView.tsx` | Good scope/category filters, separates unlinked vs missing | Repeats items already shown in Overview & Reconciliation; lacks clear **Owner** & **Next Action** columns. |
| `HumanReviewView.tsx` | Strong two-step confirm, `inFlightGuardRef`, `409` recovery | Exposes raw `cand:doc_to_txn:bundle_1:doc_3->txn_1` and `sha256:...` fingerprints prominently. Hide IDs/hashes behind a collapsible "Audit Metadata" toggle; keep two-step safety! |

---

## 2. Simplified Information Architecture (4 Primary Destinations)

Replace the 5-step pipeline nav with **4 calm workspace destinations** (plus persistent `⌘K` / upload button):

| Destination | Purpose | What Lives Here |
| --- | --- | --- |
| **Home** | 10-second triage inbox | Upload dropzone / Demo Fixture button (when empty), attention counts (`Unconfirmed Links`, `Missing Proof`, `Disputes`), recent transactions needing action. |
| **Transactions** | Core workspace list & detail | Filterable table of confirmed & incomplete transactions (`Party`, `PO Ref`, `Value (₹)`, `Status`, `Open Actions`, `Updated`). Clicking opens the **Transaction Workspace**. |
| **Evidence** | Source document vault & matching queue | All uploaded PDFs/bundles, duplicate upload flags, unmatched/unlinked documents, and pending **Human Review** candidates with one-click side-by-side comparison. |
| **Activity** | Immutable audit & session timeline | Chronological log of uploads, automatic matches, human confirm/reject decisions, exports, and session/persistence status (with technical fingerprints collapsed by default). |

*Header Hygiene:* Merge the **Demo Fixture** indicator and **Stateless Session** notice into a single slim dismissible/expandable top strip (`32px` max) so the main workspace starts immediately above the fold.

---

## 3. Ideal Transaction Workspace — Understand in Under 30 Seconds

A clean **2-column calm layout** (`max-w-7xl`, generous whitespace, `border-stone-200`, `bg-white` cards on `bg-stone-50/70` canvas):

```text
┌──────────────────────────────────────────────────────────────────────┐
│ ← Transactions   Meridian Auto Systems  ·  PO MAS/PO/26-1187         │
│ [Disputed]  [Demo Fixture]             [Copy Follow-Up] [Export Pack]│
├──────────────────────────────────────────────────────────────────────┤
│ SUMMARY STRIP (30-second scan — zero fabricated payable balance)     │
│ PO / Invoice      Delivery           Payment Evidence   Provisional  │
│ ₹1,50,000         1,850 / 2,000      ₹1,10,000          ₹12,000 Hold │
│ Non-tax invoice   20 dmg · Lot B ?   Unconfirmed advice Not agreed   │
├────────────────────────────────────────┬─────────────────────────────┤
│ PRIMARY TABS (inside workspace)        │ RIGHT RAIL: ACTION & PROOF  │
│ [Overview] [Storyline] [Compare]       │                             │
│ [Conflicts] [Documents]                │ Needs Action (4)            │
│                                        │ • Confirm Delivery Challan  │
│ Overview shows:                        │   [Review Candidate →]      │
│ 1. Compact Transaction Storyline       │ • Request Valid Tax Invoice │
│ 2. Payment Lifecycle Stepper           │   Owner: Supplier Finance   │
│ 3. Top 3 Conflicts (plain English)     │ • Verify ₹1.1L Bank Credit  │
│ 4. Unmatched docs clearly separated    │   Owner: Supplier Bank      │
│                                        │ • Request QA Report (20 dmg)│
│ *Clicking ANY value/row opens the      │   Owner: Buyer Warehouse    │
│  slide-over Source Inspector Drawer*   │                             │
│                                        │ [No payable balance note]   │
└────────────────────────────────────────┴─────────────────────────────┘
```

### Progressive Disclosure Rules
- **Layer 1 (Default — Supplier Scan):** Plain-English labels (`Delivery Challan · p.3`), Indian currency formatting (`₹1,50,000` via `Intl.NumberFormat("en-IN")`), 1 primary status pill per row.
- **Layer 2 (Click / Expand):** Verbatim quote, field comparison table, exact supporting signals, non-binding disclaimers, raw extracted value vs. canonical value.
- **Layer 3 (Collapsed "Technical & Audit Details"):** `bundle_id`, `candidate_id` (`cand:doc_to_txn:...`), `field_path`, `sha256:` matching & review state fingerprints.

---

## 4. Visual System & Interaction Standards

- **Typography:** Clean sans-serif UI (`Inter` or system UI stack) + `tabular-nums` on **every** amount, quantity, and date column; reserve monospace strictly for reference numbers (`MAS/PO/26-1187`) and collapsed Layer 3 audit IDs.
- **Color Palette (Restrained Financial Neutrality):**
  - Canvas: `#FAFAF9` (`stone-50`), Surface: `#FFFFFF`, Hairline border: `#E7E5E4` (`stone-200`), Primary text: `#0F172A` (`slate-900`), Secondary text: `#475569` (`slate-600`).
  - Semantic accents used **sparingly** (dot + tinted pill, never saturated full-width cards):
    - Verified / Source-Verified / Corroborated: Emerald (`#047857`)
    - Human-Confirmed: Teal (`#0F766E`)
    - Unconfirmed / Provisional / Pending Action: Amber (`#B45309`)
    - Disputed / Missing Required / Conflict: Rose (`#BE123C`)
    - Reported Secondary / Email Reference: Slate/Indigo (`#4338CA`)
    - Superseded / Rejected: Muted Stone (`#64748B`)
- **7 Canonical UI Assertion States (mapping existing backend enums):**
  1. `Extracted` — newly parsed, unreviewed
  2. `Source-Verified` — primary doc with exact ref/source
  3. `Corroborated` — confirmed across ≥2 independent primary sources
  4. `Human-Confirmed` — linked by audited human decision
  5. `Disputed` — conflict, unverified handwritten note, or provisional hold
  6. `Superseded` — replaced by a newer human-confirmed revision
  7. `Rejected` — dismissed candidate kept in audit history
- **States & Feedback:**
  - *Empty states:* Calm illustration-free cards with one primary CTA (`Upload PDFs` or `Try Synthetic Case 2`).
  - *Loading states:* Skeleton rows + live stage indicator during Gemini extraction.
  - *Errors:* Actionable plain-English copy (distinguishing `429` quota wait, `409` stale queue with **Reload**, `415` non-PDF).
  - *Accessibility & Keyboard:* Visible `focus-visible` rings, `aria-live="polite"` status updates, `Esc` closes drawers, `J`/`K` navigates conflicts/citations, full contrast ≥ 4.5:1, responsive single-column collapse below `1024px` (right rail moves below summary strip on tablet/mobile).
- **Routing:** Add lightweight URL/hash routing (`#/transactions/txn_1?tab=storyline`) so Back/Forward and deep links work cleanly inside the SPA without changing Nginx fallback rules.
