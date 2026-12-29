import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ProofLedgerApiClient } from "../api/client";
import { LedgerProvider } from "../state/ledgerStore";
import type {
  MatchingResponse,
  ProvenanceRef,
  ReconciliationReport,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";
import { ReconciliationView } from "./ReconciliationView";

afterEach(() => {
  cleanup();
});

const PROV: ProvenanceRef = {
  bundle_id: "bundle_1",
  source_filename: "case.pdf",
  document_id: "bundle_1:doc_1",
  original_document_id: "doc_1",
  source_pages: [1],
  field_path: "transaction.line_items[0]",
  source_text: "2,000 units @ 75.00",
};

function makeReport(poCurrency: string | null, invCurrency: string | null): ReconciliationReport {
  return {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 2,
    summary: {
      transaction_case_count: 1,
      confirmed_document_count: 2,
      unmatched_document_count: 0,
      transaction_discrepancy_count: 0,
      unresolved_evidence_discrepancy_count: 0,
      unresolved_question_count: 0,
      missing_evidence_requirement_count: 0,
      available_unlinked_evidence_count: 0,
      confirmed_bank_settlement_count: 0,
      unconfirmed_payment_advice_count: 0,
      duplicate_utr_count: 0,
      provisional_hold_count: 0,
      approved_deduction_count: 0,
      reconciliation_verdict_withheld_reason: "Evidence-only summary.",
    },
    transaction_cases: [
      {
        case_id: "case:txn_1",
        transaction_id: "txn_1",
        status: "evidence_aligned",
        is_complete_evidence_chain: false,
        anchor_references: [],
        confirmed_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
        commercial_comparison: {
          purchase_order_document_ids: ["bundle_1:doc_1"],
          invoice_document_ids: ["bundle_1:doc_2"],
          invoice_assessment: {
            invoice_document_supplied: true,
            invoice_availability_status: "confirmed_linked",
            confirmed_invoice_document_ids: ["bundle_1:doc_2"],
            available_unlinked_invoice_document_ids: [],
            tax_validity_status: "valid_tax_invoice",
            valid_tax_invoice_requirement_satisfied: true,
            non_tax_disclaimers: [],
            disclaimer_provenance: [],
            reason: "Valid tax invoice supplied.",
            provenance: [PROV],
          },
          ordered_totals: [
            {
              evidence_node_id: "ev:po",
              document_id: "bundle_1:doc_1",
              document_type: "purchase_order",
              subtotal: "150000.0",
              tax_amount: null,
              tax_note: "before GST",
              total_amount: "150000.0",
              currency_raw: poCurrency,
              currency_iso: poCurrency === "INR" ? "INR" : null,
              is_valid_tax_invoice: null,
              disclaimers: [],
              confidence: "direct_confirmed_linked",
              epistemic_status: "recorded",
              provenance: [PROV],
            },
          ],
          invoiced_totals: [
            {
              evidence_node_id: "ev:inv",
              document_id: "bundle_1:doc_2",
              document_type: "tax_invoice",
              subtotal: "150000.0",
              tax_amount: null,
              tax_note: null,
              total_amount: "150000.0",
              currency_raw: invCurrency,
              currency_iso: invCurrency === "INR" ? "INR" : null,
              is_valid_tax_invoice: true,
              disclaimers: [],
              confidence: "direct_confirmed_linked",
              epistemic_status: "recorded",
              provenance: [PROV],
            },
          ],
          ordered_quantity_total: "2000.0",
          ordered_quantity_unit: "units",
          invoiced_quantity_total: "2000.0",
          invoiced_quantity_unit: "units",
          line_item_comparisons: [
            {
              comparison_id: "cmp:1",
              match_basis: "exact_canonical_description",
              po_line: {
                evidence_node_id: "ev:po_l1",
                document_id: "bundle_1:doc_1",
                document_type: "purchase_order",
                item_description: "Hex Steel Fasteners",
                quantity: "2000.0",
                unit_raw: "units",
                unit_canonical: "unit",
                unit_price: "75.50",
                line_total: "151000.0",
                lot_reference: null,
                confidence: "direct_confirmed_linked",
                epistemic_status: "recorded",
                provenance: [PROV],
              },
              invoice_line: {
                evidence_node_id: "ev:inv_l1",
                document_id: "bundle_1:doc_2",
                document_type: "tax_invoice",
                item_description: "Hex Steel Fasteners",
                quantity: "2000.0",
                unit_raw: "units",
                unit_canonical: "unit",
                unit_price: "75.505",
                line_total: "151010.0",
                lot_reference: null,
                confidence: "direct_confirmed_linked",
                epistemic_status: "recorded",
                provenance: [PROV],
              },
              description_exact_match: true,
              quantity_matches: true,
              unit_matches: true,
              unit_price_matches: false,
              line_total_matches: false,
              differences: ["unit_price"],
              provenance: [PROV],
            },
          ],
          discrepancies: [],
          provenance: [PROV],
        },
        delivery_comparison: {
          confirmed_delivery_records: [],
          dispatched_quantity_total: null,
          physically_received_quantity_total: null,
          damaged_quantity_total: null,
          quality_acceptance_evidenced: false,
          final_quantity_acceptance_evidenced: false,
          discrepancies: [],
        },
        payment_evidence: {
          confirmed_bank_settlements: [],
          unconfirmed_payment_advices: [],
          duplicate_utr_entries: [],
          reported_secondary_payments: [],
          distinct_utr_references: [],
          bank_confirmation_status: "none_present",
        },
        holds_and_deductions: {
          provisional_holds: [],
          approved_deductions: [],
          unspecified_or_disputed_holds: [],
        },
        reported_secondary_evidence: [],
        evidence_availability: [],
        missing_evidence_requirements: [],
        available_unlinked_evidence: [],
        discrepancies: [],
        unresolved_questions: [],
        provenance: [PROV],
      },
    ],
    unresolved_evidence: {
      unmatched_documents: [],
      delivery_records: [],
      payment_evidence: {
        confirmed_bank_settlements: [],
        unconfirmed_payment_advices: [],
        duplicate_utr_entries: [],
        reported_secondary_payments: [],
        distinct_utr_references: [],
        bank_confirmation_status: "none_present",
      },
      holds_and_deductions: {
        provisional_holds: [],
        approved_deductions: [],
        unspecified_or_disputed_holds: [],
      },
      reported_secondary_evidence: [],
      discrepancies: [],
      missing_evidence_requirements: [],
      unresolved_questions: [],
    },
    global_duplicate_utrs: [],
    all_missing_evidence_requirements: [],
    warnings: [],
  };
}

function renderWithReport(report: ReconciliationReport) {
  const emptyMatching: MatchingResponse = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 2,
    normalized_documents: [],
    transaction_groups: [],
    unmatched_documents: [],
    ambiguous_matches: [],
    conflicts: [],
    warnings: [],
  };
  const emptyGraph: TransactionEvidenceGraph = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 2,
    summary: {
      transaction_count: 1,
      document_count: 2,
      matched_document_count: 2,
      unmatched_document_count: 0,
      evidence_node_count: 2,
      direct_evidence_node_count: 2,
      reported_secondary_evidence_node_count: 0,
      contradiction_and_uncertainty_count: 0,
      missing_evidence_requirement_count: 0,
      available_unlinked_evidence_count: 0,
      confirmed_edge_count: 2,
      candidate_edge_count: 0,
    },
    transaction_nodes: [],
    document_nodes: [],
    unmatched_document_node_ids: [],
    evidence_nodes: [],
    contradiction_and_uncertainty_nodes: [],
    missing_evidence_requirements: [],
    available_unlinked_evidence: [],
    confirmed_edges: [],
    candidate_edges: [],
    warnings: [],
  };
  const emptyQueue: ReviewQueueResponse = {
    schema_version: "1.0",
    matching_state_fingerprint: "sha256:m",
    review_state_fingerprint: "sha256:r",
    summary: {
      unmatched_document_count: 0,
      pending_candidate_count: 0,
      rejected_candidate_count: 0,
      automatic_confirmed_link_count: 0,
      human_confirmed_link_count: 0,
      total_decision_count: 0,
    },
    unmatched_documents: [],
    pending_candidates: [],
    rejected_candidates: [],
    automatic_confirmed_links: [],
    human_confirmed_links: [],
    decision_history: [],
    warnings: [],
  };

  const api: ProofLedgerApiClient = {
    checkHealth: vi.fn().mockResolvedValue({ status: "ok", service: "PL", version: "0.1.0", environment: "test" }),
    extractDocument: vi.fn(),
    matchDocuments: vi.fn().mockResolvedValue(emptyMatching),
    buildEvidenceGraph: vi.fn().mockResolvedValue(emptyGraph),
    reconcileEvidenceGraph: vi.fn().mockResolvedValue(report),
    getReviewQueue: vi.fn().mockResolvedValue(emptyQueue),
    submitReviewDecision: vi.fn(),
  };

  return render(
    <LedgerProvider apiClient={api} autoCheckHealth={false}>
      <Loader />
      <ReconciliationView onOpenReview={vi.fn()} />
    </LedgerProvider>,
  );
}

import { useEffect } from "react";
import { useLedger } from "../state/ledgerStore";
import { SYNTHETIC_CASE_2_FIXTURE } from "../fixtures/syntheticCase2";

function Loader() {
  const { loadDemoFixture } = useLedger();
  useEffect(() => {
    void loadDemoFixture(SYNTHETIC_CASE_2_FIXTURE);
  }, [loadDemoFixture]);
  return null;
}

describe("ReconciliationView line-item currency and quantity formatting", () => {
  it("formats unit prices with explicit INR currency and preserves decimal precision", async () => {
    renderWithReport(makeReport("INR", "INR"));
    expect(await screen.findByText("2,000 @ ₹75.50")).toBeTruthy();
    expect(screen.getByText("2,000 @ ₹75.505")).toBeTruthy();
  });

  it("never assumes INR when document currency is missing or ambiguous", async () => {
    renderWithReport(makeReport(null, "Rs."));
    expect(await screen.findByText("2,000 @ 75.50")).toBeTruthy();
    expect(screen.getByText("2,000 @ Rs. 75.505")).toBeTruthy();
  });
});
