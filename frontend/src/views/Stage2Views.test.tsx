import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProofLedgerApiError, type ProofLedgerApiClient } from "../api/client";
import { ProvenanceDrawer } from "../components/ProvenanceDrawer";
import { TopBar, type WorkbenchView } from "../components/TopBar";
import { SYNTHETIC_CASE_2_EXTRACTION } from "../fixtures/syntheticCase2";
import { LedgerProvider } from "../state/ledgerStore";
import type {
  MatchingResponse,
  ProvenanceRef,
  ReconciliationReport,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";
import { TransactionOverviewView } from "./TransactionOverviewView";
import { UploadPipelineView } from "./UploadPipelineView";

afterEach(() => {
  cleanup();
});

function prov(docId: string, origId: string, page: number, fieldPath = "document", text: string | null = null): ProvenanceRef {
  return {
    bundle_id: "bundle_1",
    source_filename: "synthetic_transaction_case_2.pdf",
    document_id: docId,
    original_document_id: origId,
    source_pages: [page],
    field_path: fieldPath,
    source_text: text,
  };
}

function createRealisticCase2BackendResponses(): {
  matching: MatchingResponse;
  graph: TransactionEvidenceGraph;
  report: ReconciliationReport;
  queue: ReviewQueueResponse;
} {
  const matching: MatchingResponse = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    normalized_documents: [],
    transaction_groups: [],
    unmatched_documents: [],
    ambiguous_matches: [],
    conflicts: [],
    warnings: [],
  };

  const graph: TransactionEvidenceGraph = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    summary: {
      transaction_count: 1,
      document_count: 5,
      matched_document_count: 2,
      unmatched_document_count: 3,
      evidence_node_count: 10,
      direct_evidence_node_count: 9,
      reported_secondary_evidence_node_count: 1,
      contradiction_and_uncertainty_count: 5,
      missing_evidence_requirement_count: 8,
      available_unlinked_evidence_count: 2,
      confirmed_edge_count: 14,
      candidate_edge_count: 6,
    },
    transaction_nodes: [
      {
        node_id: "node:txn:txn_1",
        transaction_id: "txn_1",
        is_complete_evidence_chain: false,
        anchor_references: ["purchase_order:MAS/PO/26-1187"],
        confirmed_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
        document_roles: {
          purchase_orders: ["bundle_1:doc_1"],
          invoices: ["bundle_1:doc_2"],
        },
        evidence_availability: [
          {
            category: "purchase_order",
            status: "confirmed_linked",
            confirmed_document_ids: ["bundle_1:doc_1"],
            available_unlinked_document_ids: [],
            reason: "Confirmed explicitly linked evidence present via ['bundle_1:doc_1'].",
            provenance: [prov("bundle_1:doc_1", "doc_1", 1, "document", "PURCHASE ORDER")],
          },
          {
            category: "invoice",
            status: "confirmed_linked",
            confirmed_document_ids: ["bundle_1:doc_2"],
            available_unlinked_document_ids: [],
            reason: "Confirmed explicitly linked evidence present via ['bundle_1:doc_2'].",
            provenance: [prov("bundle_1:doc_2", "doc_2", 2, "document", "SUPPLIER INVOICE")],
          },
          {
            category: "valid_tax_invoice",
            status: "not_supplied",
            confirmed_document_ids: [],
            available_unlinked_document_ids: [],
            reason:
              "Invoice document(s) ['bundle_1:doc_2'] are supplied and linked to txn_1, but none satisfies valid tax invoice status.",
            provenance: [
              prov(
                "bundle_1:doc_2",
                "doc_2",
                2,
                "document_metadata.document_disclaimers[0]",
                "GST excluded. Synthetic test artefact, not a valid tax invoice.",
              ),
            ],
          },
          {
            category: "delivery_receipt",
            status: "supplied_but_unlinked",
            confirmed_document_ids: [],
            available_unlinked_document_ids: ["bundle_1:doc_3"],
            reason:
              "Supplied in input via unmatched document(s) ['bundle_1:doc_3'], but not explicitly linked to txn_1.",
            provenance: [prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN")],
          },
          {
            category: "payment_evidence",
            status: "supplied_but_unlinked",
            confirmed_document_ids: [],
            available_unlinked_document_ids: ["bundle_1:doc_4"],
            reason:
              "Supplied in input via unmatched document(s) ['bundle_1:doc_4'], but not explicitly linked to txn_1.",
            provenance: [prov("bundle_1:doc_4", "doc_4", 4, "document", "PAYMENT ADVICE")],
          },
          {
            category: "supplier_bank_confirmation",
            status: "not_supplied",
            confirmed_document_ids: [],
            available_unlinked_document_ids: [],
            reason: "No 'supplier_bank_confirmation' evidence was supplied in the input for txn_1.",
            provenance: [prov("bundle_1:doc_1", "doc_1", 1, "document", "PURCHASE ORDER")],
          },
        ],
        provenance: [prov("bundle_1:doc_1", "doc_1", 1, "document_metadata.document_reference", "MAS/PO/26-1187")],
      },
    ],
    document_nodes: [
      {
        node_id: "node:doc:bundle_1:doc_1",
        document_id: "bundle_1:doc_1",
        original_document_id: "doc_1",
        bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        document_type: "purchase_order",
        document_type_label: "PURCHASE ORDER",
        page_numbers: [1],
        match_status: "matched",
        transaction_id: "txn_1",
        unmatched_reason: null,
        primary_reference: "purchase_order:MAS/PO/26-1187",
        explicit_references: ["purchase_order:MAS/PO/26-1187"],
        shares_page_with_other_documents: false,
        region_hint: null,
        provenance: prov("bundle_1:doc_1", "doc_1", 1, "document", "PURCHASE ORDER"),
        field_provenance: [],
      },
      {
        node_id: "node:doc:bundle_1:doc_2",
        document_id: "bundle_1:doc_2",
        original_document_id: "doc_2",
        bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        document_type: "supplier_invoice",
        document_type_label: "SUPPLIER INVOICE",
        page_numbers: [2],
        match_status: "matched",
        transaction_id: "txn_1",
        unmatched_reason: null,
        primary_reference: "invoice:DFC/INV/26-204",
        explicit_references: ["invoice:DFC/INV/26-204", "purchase_order:MAS/PO/26-1187"],
        shares_page_with_other_documents: false,
        region_hint: null,
        provenance: prov("bundle_1:doc_2", "doc_2", 2, "document", "SUPPLIER INVOICE"),
        field_provenance: [],
      },
      {
        node_id: "node:doc:bundle_1:doc_3",
        document_id: "bundle_1:doc_3",
        original_document_id: "doc_3",
        bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        document_type: "delivery_challan_and_warehouse_receipt",
        document_type_label: "DELIVERY CHALLAN AND WAREHOUSE RECEIPT",
        page_numbers: [3],
        match_status: "unmatched",
        transaction_id: null,
        unmatched_reason: "Explicit reference DFC/DC/26-091 did not match any other document.",
        primary_reference: "challan:DFC/DC/26-091",
        explicit_references: ["challan:DFC/DC/26-091"],
        shares_page_with_other_documents: false,
        region_hint: null,
        provenance: prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN"),
        field_provenance: [],
      },
    ],
    unmatched_document_node_ids: ["node:doc:bundle_1:doc_3"],
    evidence_nodes: [],
    contradiction_and_uncertainty_nodes: [],
    missing_evidence_requirements: [
      {
        requirement_id: "req:1",
        category: "valid_tax_invoice",
        availability_status: "not_supplied",
        description:
          "Invoice document(s) ['bundle_1:doc_2'] are supplied and linked to txn_1, but explicitly state they are not valid tax invoices.",
        scope: "transaction",
        target_node_id: "node:txn:txn_1",
        transaction_id: "txn_1",
        related_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
        provenance: [
          prov(
            "bundle_1:doc_2",
            "doc_2",
            2,
            "document_metadata.document_disclaimers[0]",
            "GST excluded. Synthetic test artefact, not a valid tax invoice.",
          ),
        ],
      },
    ],
    available_unlinked_evidence: [
      {
        item_id: "unlinked:1",
        category: "delivery_receipt",
        availability_status: "supplied_but_unlinked",
        target_transaction_node_id: "node:txn:txn_1",
        transaction_id: "txn_1",
        available_document_ids: ["bundle_1:doc_3"],
        description:
          "Evidence for 'delivery_receipt' is supplied via unmatched document(s) ['bundle_1:doc_3'].",
        provenance: [prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN")],
      },
    ],
    confirmed_edges: [],
    candidate_edges: [],
    warnings: [],
  };

  const report: ReconciliationReport = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    summary: {
      transaction_case_count: 1,
      confirmed_document_count: 2,
      unmatched_document_count: 3,
      transaction_discrepancy_count: 1,
      unresolved_evidence_discrepancy_count: 4,
      unresolved_question_count: 8,
      missing_evidence_requirement_count: 8,
      available_unlinked_evidence_count: 2,
      confirmed_bank_settlement_count: 0,
      unconfirmed_payment_advice_count: 2,
      duplicate_utr_count: 0,
      provisional_hold_count: 1,
      approved_deduction_count: 0,
      reconciliation_verdict_withheld_reason:
        "Evidence-Based Reconciliation Engine v1.0 reports traceable evidence comparisons only; no payable amount or settlement verdict is computed.",
    },
    transaction_cases: [
      {
        case_id: "case:txn_1",
        transaction_id: "txn_1",
        status: "discrepancies_identified",
        is_complete_evidence_chain: false,
        anchor_references: ["purchase_order:MAS/PO/26-1187"],
        confirmed_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
        commercial_comparison: {
          purchase_order_document_ids: ["bundle_1:doc_1"],
          invoice_document_ids: ["bundle_1:doc_2"],
          invoice_assessment: {
            invoice_document_supplied: true,
            invoice_availability_status: "confirmed_linked",
            confirmed_invoice_document_ids: ["bundle_1:doc_2"],
            available_unlinked_invoice_document_ids: [],
            tax_validity_status: "supplied_not_tax_valid",
            valid_tax_invoice_requirement_satisfied: false,
            non_tax_disclaimers: ["GST excluded. Synthetic test artefact, not a valid tax invoice."],
            disclaimer_provenance: [
              prov(
                "bundle_1:doc_2",
                "doc_2",
                2,
                "document_metadata.document_disclaimers[0]",
                "GST excluded. Synthetic test artefact, not a valid tax invoice.",
              ),
            ],
            reason: "Invoice document supplied but explicitly states it is not a valid tax invoice.",
            provenance: [prov("bundle_1:doc_2", "doc_2", 2)],
          },
          ordered_totals: [],
          invoiced_totals: [],
          ordered_quantity_total: "2000",
          ordered_quantity_unit: "units",
          invoiced_quantity_total: "2000",
          invoiced_quantity_unit: "units",
          line_item_comparisons: [],
          discrepancies: [],
          provenance: [],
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
        evidence_availability: graph.transaction_nodes[0]!.evidence_availability,
        available_unlinked_evidence: graph.available_unlinked_evidence,
        missing_evidence_requirements: graph.missing_evidence_requirements,
        discrepancies: [],
        unresolved_questions: [],
        provenance: [],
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
    all_missing_evidence_requirements: graph.missing_evidence_requirements,
    warnings: [],
  };

  const queue: ReviewQueueResponse = {
    schema_version: "1.0",
    matching_state_fingerprint: "sha256:m_case2",
    review_state_fingerprint: "sha256:r_case2",
    summary: {
      unmatched_document_count: 3,
      automatic_confirmed_link_count: 1,
      human_confirmed_link_count: 0,
      pending_candidate_count: 6,
      rejected_candidate_count: 0,
      total_decision_count: 0,
    },
    unmatched_documents: [
      {
        document_id: "bundle_1:doc_3",
        original_document_id: "doc_3",
        bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        document_type: "delivery_challan_and_warehouse_receipt",
        document_type_label: "DELIVERY CHALLAN AND WAREHOUSE RECEIPT",
        page_numbers: [3],
        unmatched_reason: "Explicit reference DFC/DC/26-091 did not match any other document.",
        explicit_references: ["challan:DFC/DC/26-091"],
        pending_candidate_ids: ["cand:doc_to_txn:bundle_1:doc_3->txn_1"],
        rejected_candidate_ids: [],
        provenance: prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN"),
        field_provenance: [],
      },
    ],
    automatic_confirmed_links: [
      {
        link_id: "link:1",
        link_origin: "automatic_explicit_reference",
        is_confirmed: true,
        transaction_id: "txn_1",
        source_document_id: "bundle_1:doc_1",
        source_original_document_id: "doc_1",
        source_bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        source_pages: [1],
        target_document_id: "bundle_1:doc_2",
        target_original_document_id: "doc_2",
        target_bundle_id: "bundle_1",
        target_filename: "synthetic_transaction_case_2.pdf",
        target_pages: [2],
        match_rule: "exact_po_reference",
        matched_reference_type: "purchase_order",
        matched_value: "MAS/PO/26-1187",
        confidence: "high_explicit_reference",
        rationale: "Exact PO reference MAS/PO/26-1187 links doc_1 and doc_2.",
        review_decision_id: null,
        decided_at: null,
        reviewer: null,
        provenance: [prov("bundle_1:doc_1", "doc_1", 1, "document_metadata.document_reference", "MAS/PO/26-1187")],
      },
    ],
    human_confirmed_links: [],
    pending_candidates: [],
    rejected_candidates: [],
    decision_history: [],
    warnings: [],
  };

  return { matching, graph, report, queue };
}

function createApiMock(): ProofLedgerApiClient {
  const data = createRealisticCase2BackendResponses();
  return {
    checkHealth: vi.fn().mockResolvedValue({
      status: "ok",
      service: "ProofLedger API",
      version: "0.1.0",
      environment: "test",
    }),
    extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
    matchDocuments: vi.fn().mockResolvedValue(data.matching),
    buildEvidenceGraph: vi.fn().mockResolvedValue(data.graph),
    reconcileEvidenceGraph: vi.fn().mockResolvedValue(data.report),
    getReviewQueue: vi.fn().mockResolvedValue(data.queue),
    submitReviewDecision: vi.fn(),
  };
}

describe("Stage 2 Views (UploadPipelineView & TransactionOverviewView)", () => {
  it("handles multi-PDF partial failure, preserves succeeded extractions, and retries individual failed file", async () => {
    const api = createApiMock();
    const okBundle = { ...SYNTHETIC_CASE_2_EXTRACTION, filename: "po_and_inv.pdf" };
    const retryBundle = { ...SYNTHETIC_CASE_2_EXTRACTION, filename: "challan.pdf" };

    (api.extractDocument as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(okBundle)
      .mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: 503,
          kind: "upstream_error",
          detail: "Gemini temporarily overloaded.",
          endpoint: "/documents/extract",
        }),
      )
      .mockResolvedValueOnce(retryBundle);

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={true}>
        <UploadPipelineView onOpenOverview={() => {}} />
      </LedgerProvider>,
    );

    await waitFor(() => {
      expect(api.checkHealth).toHaveBeenCalledTimes(1);
    });

    const input = document.getElementById("proofledger-pdf-upload") as HTMLInputElement;
    const f1 = new File(["%PDF-1.4\n"], "po_and_inv.pdf", { type: "application/pdf" });
    const f2 = new File(["%PDF-1.4\n"], "challan.pdf", { type: "application/pdf" });
    const fInvalid = new File(["hello"], "notes.txt", { type: "text/plain" });

    fireEvent.change(input, { target: { files: [f1, f2, fInvalid] } });

    // Invalid file caught client-side; partial failure preserves f1 and offers retry for f2
    await waitFor(() => {
      expect(screen.getByText(/Partial PDF Extraction Failure/i)).toBeTruthy();
    });
    expect(screen.getByText(/"notes\.txt" rejected: only \.pdf files are supported\./i)).toBeTruthy();
    expect(screen.getByText("po_and_inv.pdf")).toBeTruthy();
    expect(screen.getByText("challan.pdf")).toBeTruthy();
    expect(screen.getByText(/HTTP 503: Gemini temporarily overloaded\./i)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Continue with 1 Succeeded File/i })).toBeTruthy();

    // Retry ONLY the failed challan.pdf -> pipeline completes cleanly with both bundles
    fireEvent.click(screen.getByRole("button", { name: "Retry extraction for challan.pdf" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Open Transaction Overview/i })).toBeTruthy();
    });
    expect(api.matchDocuments).toHaveBeenCalledWith([okBundle, retryBundle]);
  });

  it("renders TransactionOverviewView with availability matrix, link origins, unmatched docs, and clickable provenance", async () => {
    const api = createApiMock();
    let currentView: WorkbenchView = "upload";

    function WorkbenchHarness() {
      return (
        <LedgerProvider apiClient={api} autoCheckHealth={true}>
          <TopBar activeView={currentView} onSelectView={(v) => (currentView = v)} />
          <UploadPipelineView onOpenOverview={() => (currentView = "overview")} />
          <TransactionOverviewView onBackToUpload={() => (currentView = "upload")} />
          <ProvenanceDrawer />
        </LedgerProvider>
      );
    }

    render(<WorkbenchHarness />);

    await waitFor(() => {
      expect(screen.getByText(/API Online/i)).toBeTruthy();
    });

    // Trigger Demo Fixture -> executes against live backend mock endpoints
    fireEvent.click(screen.getByRole("button", { name: /Run Synthetic Case 2 Fixture/i }));

    await waitFor(() => {
      expect(screen.getByRole("article", { name: "Transaction txn_1" })).toBeTruthy();
    });

    // Demo fixture visibly labelled
    expect(screen.getByText(/DEMO FIXTURE ACTIVE:/i)).toBeTruthy();

    // Non-verdict notice preserved verbatim (zero payable/balance calculations)
    expect(screen.getByText(/no payable amount or settlement verdict is computed/i)).toBeTruthy();

    // Transaction card distinguishes Confirmed Linked, Supplied — Unlinked, and Not Supplied
    const txnCard = screen.getByRole("article", { name: "Transaction txn_1" });
    expect(within(txnCard).getAllByText("Purchase Order").length).toBeGreaterThanOrEqual(2);
    expect(within(txnCard).getByText("Invoice")).toBeTruthy();
    expect(within(txnCard).getAllByText("Valid Tax Invoice").length).toBeGreaterThanOrEqual(2);
    expect(within(txnCard).getAllByText("Confirmed Linked").length).toBeGreaterThanOrEqual(2);
    expect(within(txnCard).getAllByText("Supplied — Unlinked").length).toBeGreaterThanOrEqual(2);
    expect(within(txnCard).getAllByText("Not Supplied").length).toBeGreaterThanOrEqual(2);

    // Automatic explicit-reference link separated from human-confirmed links
    expect(within(txnCard).getByText(/Automatic Explicit-Reference Links \(1\)/i)).toBeTruthy();
    expect(within(txnCard).getByText(/Human-Confirmed Links \(0\)/i)).toBeTruthy();
    expect(within(txnCard).getByText("MAS/PO/26-1187")).toBeTruthy();

    // Unmatched document stays outside transaction card with unconfirmed candidate badge
    const unmatchedCard = screen.getByRole("article", {
      name: "Unmatched document bundle_1:doc_3",
    });
    expect(within(unmatchedCard).getByText("DELIVERY CHALLAN AND WAREHOUSE RECEIPT")).toBeTruthy();
    expect(within(unmatchedCard).getByText("1 Unconfirmed Candidate")).toBeTruthy();

    // Clicking provenance chip on unmatched card opens ProvenanceDrawer for bundle_1:doc_3
    fireEvent.click(
      within(unmatchedCard).getByRole("button", {
        name: /Inspect source provenance for bundle_1:doc_3/i,
      }),
    );
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("DELIVERY CHALLAN AND WAREHOUSE RECEIPT")).toBeTruthy();
    expect(within(dialog).getByText(/Explicit reference DFC\/DC\/26-091/i)).toBeTruthy();
  });
});
