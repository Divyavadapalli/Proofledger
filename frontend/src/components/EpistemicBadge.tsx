/**
 * Shared epistemic status pill component for ProofLedger.
 *
 * Uses explicit text labels + subtle visual indicators (never color alone)
 * to preserve strict distinctions across availability, link origins, tax validity,
 * payment confirmation, hold agreement, and evidence origin.
 */

export type EpistemicTone =
  | "confirmed"
  | "human_confirmed"
  | "unlinked"
  | "missing"
  | "warning"
  | "secondary"
  | "neutral"
  | "demo";

const TONE_STYLES: Record<EpistemicTone, { pill: string; dot: string }> = {
  confirmed: {
    pill: "bg-emerald-50 text-emerald-800 ring-1 ring-inset ring-emerald-200",
    dot: "bg-emerald-600",
  },
  human_confirmed: {
    pill: "bg-teal-50 text-teal-800 ring-1 ring-inset ring-teal-200",
    dot: "bg-teal-600",
  },
  unlinked: {
    pill: "bg-amber-50 text-amber-900 ring-1 ring-inset ring-amber-200",
    dot: "bg-amber-500",
  },
  missing: {
    pill: "bg-rose-50 text-rose-800 ring-1 ring-inset ring-rose-200",
    dot: "bg-rose-600",
  },
  warning: {
    pill: "bg-orange-50 text-orange-900 ring-1 ring-inset ring-orange-200",
    dot: "bg-orange-500",
  },
  secondary: {
    pill: "bg-indigo-50 text-indigo-800 ring-1 ring-inset ring-indigo-200",
    dot: "bg-indigo-500",
  },
  neutral: {
    pill: "bg-stone-100 text-slate-700 ring-1 ring-inset ring-stone-200",
    dot: "bg-slate-400",
  },
  demo: {
    pill: "bg-sky-50 text-sky-900 ring-1 ring-inset ring-sky-300",
    dot: "bg-sky-600",
  },
};

export type KnownEpistemicState =
  | "confirmed_linked"
  | "supplied_but_unlinked"
  | "not_supplied"
  | "automatic_explicit_reference"
  | "human_confirmed"
  | "candidate_unconfirmed"
  | "conflicting_unconfirmed"
  | "matched"
  | "unmatched"
  | "valid_tax_invoice"
  | "supplied_not_tax_valid"
  | "tax_validity_unconfirmed"
  | "no_invoice_supplied"
  | "bank_confirmed_settlement"
  | "payer_advice_unconfirmed"
  | "email_reference_unconfirmed"
  | "provisional_unagreed"
  | "approved_deduction"
  | "direct_primary"
  | "reported_secondary"
  | "unverified_handwritten"
  | "live_upload"
  | "demo_fixture";

const KNOWN_STATE_META: Record<
  KnownEpistemicState,
  { label: string; tone: EpistemicTone; title: string }
> = {
  confirmed_linked: {
    label: "Confirmed Linked",
    tone: "confirmed",
    title: "Evidence is supplied and confirmed linked to this transaction.",
  },
  supplied_but_unlinked: {
    label: "Supplied — Unlinked",
    tone: "unlinked",
    title: "Document exists in the input but has no confirmed link to this transaction.",
  },
  not_supplied: {
    label: "Not Supplied",
    tone: "missing",
    title: "No primary document satisfying this requirement was supplied in the input.",
  },
  automatic_explicit_reference: {
    label: "Automatic Explicit Reference",
    tone: "confirmed",
    title: "Linked automatically via an exact canonical reference printed on both documents.",
  },
  human_confirmed: {
    label: "Human Confirmed",
    tone: "human_confirmed",
    title: "Linked explicitly via an audited human review decision.",
  },
  candidate_unconfirmed: {
    label: "Unconfirmed Candidate",
    tone: "unlinked",
    title: "Non-binding candidate relationship; does not grant transaction membership.",
  },
  conflicting_unconfirmed: {
    label: "Conflicting — Unconfirmed",
    tone: "missing",
    title: "Blocked by conflicting explicit references or party details.",
  },
  matched: {
    label: "Matched",
    tone: "confirmed",
    title: "Document belongs to a confirmed transaction group.",
  },
  unmatched: {
    label: "Unmatched",
    tone: "unlinked",
    title: "Document is not linked to any confirmed transaction group.",
  },
  valid_tax_invoice: {
    label: "Valid Tax Invoice",
    tone: "confirmed",
    title: "Confirmed tax invoice without non-tax disclaimers.",
  },
  supplied_not_tax_valid: {
    label: "Supplied — Not Tax Valid",
    tone: "warning",
    title: "Invoice document is supplied and linked, but explicitly states it is not a valid tax invoice.",
  },
  tax_validity_unconfirmed: {
    label: "Tax Validity Unconfirmed",
    tone: "unlinked",
    title: "Invoice document is supplied, but tax-invoice validity is not confirmed.",
  },
  no_invoice_supplied: {
    label: "No Invoice Supplied",
    tone: "missing",
    title: "No invoice document was supplied in the input.",
  },
  bank_confirmed_settlement: {
    label: "Bank Confirmed",
    tone: "confirmed",
    title: "Backed by independent supplier bank credit confirmation.",
  },
  payer_advice_unconfirmed: {
    label: "Payer Advice — Unconfirmed",
    tone: "warning",
    title: "Payer-side payment advice only; does not confirm credit in the supplier bank account.",
  },
  email_reference_unconfirmed: {
    label: "Email Reference — Unconfirmed",
    tone: "secondary",
    title: "Payment mentioned in correspondence only; unconfirmed.",
  },
  provisional_unagreed: {
    label: "Provisional Hold — Unagreed",
    tone: "warning",
    title: "Explicitly provisional hold; not an agreed deduction.",
  },
  approved_deduction: {
    label: "Approved Deduction",
    tone: "confirmed",
    title: "Explicitly agreed deduction.",
  },
  direct_primary: {
    label: "Direct Primary Evidence",
    tone: "confirmed",
    title: "Recorded directly in a primary source document.",
  },
  reported_secondary: {
    label: "Reported Secondary",
    tone: "secondary",
    title: "Restated by a secondary document; not counted as independent primary evidence.",
  },
  unverified_handwritten: {
    label: "Handwritten — Unverified",
    tone: "warning",
    title: "Unsigned or undated handwritten annotation preserved strictly as unverified.",
  },
  live_upload: {
    label: "Live Upload",
    tone: "confirmed",
    title: "Processed from PDFs uploaded in this session via POST /documents/extract.",
  },
  demo_fixture: {
    label: "Demo Fixture",
    tone: "demo",
    title: "Pre-extracted Synthetic Case 2 fixture processed live through deterministic backend endpoints.",
  },
};

export interface EpistemicBadgeProps {
  state?: KnownEpistemicState;
  label?: string;
  tone?: EpistemicTone;
  title?: string;
  size?: "sm" | "xs";
}

export function EpistemicBadge({
  state,
  label,
  tone,
  title,
  size = "xs",
}: EpistemicBadgeProps) {
  const preset = state ? KNOWN_STATE_META[state] : null;
  const resolvedLabel = label ?? preset?.label ?? state ?? "Status";
  const resolvedTone: EpistemicTone = tone ?? preset?.tone ?? "neutral";
  const resolvedTitle = title ?? preset?.title ?? resolvedLabel;
  const styles = TONE_STYLES[resolvedTone];

  return (
    <span
      title={resolvedTitle}
      className={`inline-flex items-center gap-1.5 rounded-full font-medium whitespace-nowrap ${
        size === "sm" ? "px-2.5 py-1 text-xs" : "px-2 py-0.5 text-[11px]"
      } ${styles.pill}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${styles.dot}`} />
      <span>{resolvedLabel}</span>
    </span>
  );
}
