/**
 * Four independent epistemic status dimensions for ProofLedger 2.0.
 *
 * IMPORTANT ARCHITECTURAL RULE:
 * These are intentionally separate dimensions — never collapsed into one
 * universal status enum. Different assertions inside the same document can
 * hold different evidence states simultaneously.
 *
 * Presentation-layer definitions only: preserves all existing backend enums
 * and validation safeguards untouched.
 */

import type {
  InvoiceTaxValidityStatus,
  LinkOrigin,
  PaymentConfirmationClass,
} from "./contracts";

export type DocumentProcessingState =
  | "uploaded"
  | "extraction_pending"
  | "extracted"
  | "extraction_failed"
  | "duplicate_detected";

export type AssertionEvidenceState =
  | "extracted"
  | "source_verified"
  | "corroborated"
  | "disputed"
  | "superseded"
  | "unverified";

export type RelationshipState =
  | "automatically_linked"
  | "human_confirmed"
  | "rejected"
  | "pending_review";

export type PaymentLifecycleState =
  | "invoice_issued"
  | "invoice_acknowledged"
  | "approved"
  | "payment_initiated"
  | "payment_advice_supplied"
  | "bank_credit_verified"
  | "failed_or_reversed";

export type StatusTone = "positive" | "teal" | "caution" | "critical" | "info" | "muted";

export interface StatusDisplayMeta {
  label: string;
  tone: StatusTone;
  description: string;
}

export const DOCUMENT_PROCESSING_META: Record<DocumentProcessingState, StatusDisplayMeta> = {
  uploaded: {
    label: "Uploaded",
    tone: "muted",
    description: "File selected in the current browser session.",
  },
  extraction_pending: {
    label: "Extraction Pending",
    tone: "info",
    description: "Queued for structured extraction.",
  },
  extracted: {
    label: "Extracted",
    tone: "positive",
    description: "Structured facts extracted with source page references.",
  },
  extraction_failed: {
    label: "Extraction Failed",
    tone: "critical",
    description: "Document extraction did not complete; retry or inspect error.",
  },
  duplicate_detected: {
    label: "Duplicate Detected",
    tone: "caution",
    description: "Matches an already-loaded document in this session.",
  },
};

export const ASSERTION_EVIDENCE_META: Record<AssertionEvidenceState, StatusDisplayMeta> = {
  extracted: {
    label: "Extracted",
    tone: "muted",
    description: "Transcribed from source document; not yet independently verified.",
  },
  source_verified: {
    label: "Source Verified",
    tone: "positive",
    description: "Backed directly by a primary source document and citation.",
  },
  corroborated: {
    label: "Corroborated",
    tone: "positive",
    description: "Consistent across two or more independent primary sources.",
  },
  disputed: {
    label: "Disputed",
    tone: "critical",
    description: "Contradicted by another record or explicitly provisional/unagreed.",
  },
  superseded: {
    label: "Superseded",
    tone: "muted",
    description: "Replaced by a newer verified version; kept for audit trail.",
  },
  unverified: {
    label: "Unverified",
    tone: "caution",
    description: "Unsigned, undated, secondary, or otherwise unconfirmed assertion.",
  },
};

export const RELATIONSHIP_STATE_META: Record<RelationshipState, StatusDisplayMeta> = {
  automatically_linked: {
    label: "Automatically Linked",
    tone: "positive",
    description: "Linked by exact canonical explicit reference on both documents.",
  },
  human_confirmed: {
    label: "Human Confirmed",
    tone: "teal",
    description: "Linked via an explicit audited human review decision.",
  },
  rejected: {
    label: "Rejected",
    tone: "muted",
    description: "Dismissed by human review and retained in audit history.",
  },
  pending_review: {
    label: "Pending Review",
    tone: "caution",
    description: "Unconfirmed candidate relationship awaiting explicit human decision.",
  },
};

export const PAYMENT_LIFECYCLE_META: Record<PaymentLifecycleState, StatusDisplayMeta> = {
  invoice_issued: {
    label: "Invoice Issued",
    tone: "muted",
    description: "Invoice document supplied by supplier.",
  },
  invoice_acknowledged: {
    label: "Invoice Acknowledged",
    tone: "info",
    description: "Buyer acknowledged receipt of invoice.",
  },
  approved: {
    label: "Approved",
    tone: "positive",
    description: "Payment approval explicitly confirmed.",
  },
  payment_initiated: {
    label: "Payment Initiated",
    tone: "info",
    description: "Buyer portal shows payout initiated.",
  },
  payment_advice_supplied: {
    label: "Payment Advice Supplied",
    tone: "caution",
    description: "Payer-side advice supplied; does not confirm supplier bank credit.",
  },
  bank_credit_verified: {
    label: "Bank Credit Verified",
    tone: "positive",
    description: "Confirmed by independent supplier bank statement or credit notice.",
  },
  failed_or_reversed: {
    label: "Failed or Reversed",
    tone: "critical",
    description: "Payment failed, bounced, or was reversed.",
  },
};

export function mapLinkOriginToRelationshipState(origin: LinkOrigin): RelationshipState {
  if (origin === "automatic_explicit_reference") return "automatically_linked";
  if (origin === "human_confirmed") return "human_confirmed";
  return "pending_review";
}

export function mapPaymentConfirmationToLifecycleState(
  confirmationClass: PaymentConfirmationClass,
): PaymentLifecycleState {
  if (confirmationClass === "bank_confirmed_settlement") return "bank_credit_verified";
  if (confirmationClass === "payer_advice_unconfirmed") return "payment_advice_supplied";
  return "payment_initiated";
}

export function mapTaxValidityToAssertionState(
  status: InvoiceTaxValidityStatus,
): AssertionEvidenceState {
  if (status === "valid_tax_invoice") return "source_verified";
  if (status === "supplied_not_tax_valid") return "disputed";
  return "unverified";
}
