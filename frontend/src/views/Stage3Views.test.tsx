import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProofLedgerApiError, type ProofLedgerApiClient } from "../api/client";
import { ProvenanceDrawer } from "../components/ProvenanceDrawer";
import { TopBar, type WorkbenchView } from "../components/TopBar";
import { SYNTHETIC_CASE_2_EXTRACTION } from "../fixtures/syntheticCase2";
import { LedgerProvider, useLedger } from "../state/ledgerStore";
import type {
  DeliveryEvidenceRecord,
  MatchingResponse,
  ProvenanceRef,
  ReconciliationReport,
  ReviewDecisionRecord,
  ReviewDecisionResponse,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";
import { DiscrepanciesView } from "./DiscrepanciesView";
import { HumanReviewView } from "./HumanReviewView";
import { ReconciliationView } from "./ReconciliationView";

afterEach(() => {
  cleanup();
});

function prov(
  docId: string,
  origId: string,
  page: number,
  fieldPath = "document",
  text: string | null = null,
): ProvenanceRef {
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

function buildDeliveryRecord(matchStatus: "matched" | "unmatched"): DeliveryEvidenceRecord {
  return {
    document_id: "bundle_1:doc_3",
    bundle_id: "bundle_1",
    source_filename: "synthetic_transaction_case_2.pdf",
    page_numbers: [3],
    match_status: matchStatus,
    challan_reference: "DFC/DC/26-091",
    dispatch_date: "2026-12-07",
    receipt_date: "2026-12-08",
    dispatched_quantity: "2000",
    physically_received_quantity: "1850",
    damaged_quantity: "20",
    quality_acceptance_status: "disclaimed_by_receipt_clause",
    final_quantity_acceptance_status: "disclaimed_by_receipt_clause",
    acceptance_scope_clause:
      "Signature confirms package receipt only, not final quantity or quality acceptance.",
    lots: [
      {
        evidence_node_id: "ev:lotA",
        document_id: "bundle_1:doc_3",
        lot_name: "Lot A",
        dispatched_quantity: "1200",
        received_quantity: "1200",
        is_count_pending: false,
        status_note: "Counted at 1,200 units",
        epistemic_status: "recorded",
        provenance: [prov("bundle_1:doc_3", "doc_3", 3, "delivery.lots[0]", "Lot A 1,200")],
      },
      {
        evidence_node_id: "ev:lotB",
        document_id: "bundle_1:doc_3",
        lot_name: "Lot B",
        dispatched_quantity: "800",
        received_quantity: null,
        is_count_pending: true,
        status_note: "Count pending due to damaged packaging",
        epistemic_status: "pending",
        provenance: [prov("bundle_1:doc_3", "doc_3", 3, "delivery.lots[1]", "Lot B pending")],
      },
    ],
    unverified_quantities: [
      {
        uncertainty_node_id: "unc:hw1",
        document_id: "bundle_1:doc_3",
        stated_value: "1,780",
        numeric_value: "1780",
        description: "Unsigned and undated handwritten annotation: final count 1,780.",
        is_signed: false,
        is_dated: false,
        is_binding: false,
        confidence: "unverified_handwritten",
        epistemic_status: "unverified_handwritten",
        provenance: [
          prov("bundle_1:doc_3", "doc_3", 3, "uncertainties[3]", "final count 1,780"),
        ],
      },
    ],
    missing_supporting_documents: ["quality report", "signed shortage claim"],
    confidence: matchStatus === "matched" ? "direct_confirmed_linked" : "direct_unlinked",
    epistemic_status: "package_receipt_only",
    provenance: [prov("bundle_1:doc_3", "doc_3", 3, "delivery", "DFC/DC/26-091")],
  };
}

function buildScenario(opts: { deliveryConfirmed?: boolean; emailRejected?: boolean } = {}) {
  const deliveryConfirmed = opts.deliveryConfirmed ?? false;
  const emailRejected = opts.emailRejected ?? false;

  const baseMatching: MatchingResponse = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    normalized_documents: [],
    transaction_groups: [],
    unmatched_documents: [],
    ambiguous_matches: [],
    conflicts: [],
    warnings: ["original_base_matching"],
  };

  const graph: TransactionEvidenceGraph = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    summary: {
      transaction_count: 1,
      document_count: 5,
      matched_document_count: deliveryConfirmed ? 3 : 2,
      unmatched_document_count: deliveryConfirmed ? 2 : 3,
      evidence_node_count: 10,
      direct_evidence_node_count: 9,
      reported_secondary_evidence_node_count: 1,
      contradiction_and_uncertainty_count: 5,
      missing_evidence_requirement_count: 2,
      available_unlinked_evidence_count: deliveryConfirmed ? 1 : 2,
      confirmed_edge_count: 12,
      candidate_edge_count: 3,
    },
    transaction_nodes: [],
    document_nodes: [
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
        field_provenance: [
          {
            field_path: "document_metadata.document_disclaimers[0]",
            source_page: 2,
            source_text: "GST excluded. Synthetic test artefact, not a valid tax invoice.",
            confidence: 1.0,
          },
        ],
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
        match_status: deliveryConfirmed ? "matched" : "unmatched",
        transaction_id: deliveryConfirmed ? "txn_1" : null,
        unmatched_reason: deliveryConfirmed
          ? null
          : "No explicit PO or invoice reference present on challan DFC/DC/26-091.",
        primary_reference: "challan:DFC/DC/26-091",
        explicit_references: ["challan:DFC/DC/26-091"],
        shares_page_with_other_documents: false,
        region_hint: null,
        provenance: prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN"),
        field_provenance: [
          {
            field_path: "delivery.physically_received_quantity",
            source_page: 3,
            source_text: "1,850 physically received recorded by warehouse",
            confidence: 1.0,
          },
        ],
      },
    ],
    unmatched_document_node_ids: deliveryConfirmed ? [] : ["node:doc:bundle_1:doc_3"],
    evidence_nodes: [],
    contradiction_and_uncertainty_nodes: [],
    missing_evidence_requirements: [
      {
        requirement_id: "req:1",
        category: "valid_tax_invoice",
        availability_status: "not_supplied",
        description:
          "Invoice document ['bundle_1:doc_2'] is supplied and linked, but explicitly states it is not a valid tax invoice.",
        scope: "transaction",
        target_node_id: "node:txn:txn_1",
        transaction_id: "txn_1",
        related_document_ids: ["bundle_1:doc_2"],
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
    available_unlinked_evidence: deliveryConfirmed
      ? [
          {
            item_id: "unlinked:2",
            category: "payment_evidence",
            availability_status: "supplied_but_unlinked",
            target_transaction_node_id: "node:txn:txn_1",
            transaction_id: "txn_1",
            available_document_ids: ["bundle_1:doc_4"],
            description: "Payment advice bundle_1:doc_4 exists but is unlinked.",
            provenance: [prov("bundle_1:doc_4", "doc_4", 4, "document", "PAYMENT ADVICE")],
          },
        ]
      : [
          {
            item_id: "unlinked:1",
            category: "delivery_receipt",
            availability_status: "supplied_but_unlinked",
            target_transaction_node_id: "node:txn:txn_1",
            transaction_id: "txn_1",
            available_document_ids: ["bundle_1:doc_3"],
            description: "Delivery challan bundle_1:doc_3 exists but is unlinked.",
            provenance: [prov("bundle_1:doc_3", "doc_3", 3, "document", "DELIVERY CHALLAN")],
          },
        ],
    confirmed_edges: [],
    candidate_edges: [],
    warnings: [],
  };

  const dlvRecord = buildDeliveryRecord(deliveryConfirmed ? "matched" : "unmatched");

  const report: ReconciliationReport = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    summary: {
      transaction_case_count: 1,
      confirmed_document_count: deliveryConfirmed ? 3 : 2,
      unmatched_document_count: deliveryConfirmed ? 2 : 3,
      transaction_discrepancy_count: deliveryConfirmed ? 2 : 1,
      unresolved_evidence_discrepancy_count: deliveryConfirmed ? 0 : 1,
      unresolved_question_count: 2,
      missing_evidence_requirement_count: 1,
      available_unlinked_evidence_count: graph.available_unlinked_evidence.length,
      confirmed_bank_settlement_count: 0,
      unconfirmed_payment_advice_count: 2,
      duplicate_utr_count: 0,
      provisional_hold_count: 1,
      approved_deduction_count: 0,
      reconciliation_verdict_withheld_reason:
        "No payable amount, balance, or legal/accounting settlement verdict is computed.",
    },
    transaction_cases: [
      {
        case_id: "case:txn_1",
        transaction_id: "txn_1",
        status: "discrepancies_identified",
        is_complete_evidence_chain: false,
        anchor_references: ["purchase_order:MAS/PO/26-1187"],
        confirmed_document_ids: deliveryConfirmed
          ? ["bundle_1:doc_1", "bundle_1:doc_2", "bundle_1:doc_3"]
          : ["bundle_1:doc_1", "bundle_1:doc_2"],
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
            non_tax_disclaimers: [
              "GST excluded. Synthetic test artefact, not a valid tax invoice.",
            ],
            disclaimer_provenance: [
              prov(
                "bundle_1:doc_2",
                "doc_2",
                2,
                "document_metadata.document_disclaimers[0]",
                "GST excluded. Synthetic test artefact, not a valid tax invoice.",
              ),
            ],
            reason:
              "Invoice document ['bundle_1:doc_2'] is supplied and linked, but is not a valid tax invoice.",
            provenance: [prov("bundle_1:doc_2", "doc_2", 2)],
          },
          ordered_totals: [
            {
              evidence_node_id: "ev:po_tot",
              document_id: "bundle_1:doc_1",
              document_type: "purchase_order",
              subtotal: "150000",
              tax_amount: null,
              tax_note: "before GST",
              total_amount: "150000",
              currency_raw: "INR",
              currency_iso: "INR",
              is_valid_tax_invoice: null,
              disclaimers: [],
              confidence: "direct_confirmed_linked",
              epistemic_status: "recorded",
              provenance: [prov("bundle_1:doc_1", "doc_1", 1, "transaction.total_amount", "INR 150,000")],
            },
          ],
          invoiced_totals: [
            {
              evidence_node_id: "ev:inv_tot",
              document_id: "bundle_1:doc_2",
              document_type: "supplier_invoice",
              subtotal: "150000",
              tax_amount: null,
              tax_note: "Excluded",
              total_amount: "150000",
              currency_raw: "INR",
              currency_iso: "INR",
              is_valid_tax_invoice: false,
              disclaimers: ["GST excluded. Synthetic test artefact, not a valid tax invoice."],
              confidence: "direct_confirmed_linked",
              epistemic_status: "recorded",
              provenance: [prov("bundle_1:doc_2", "doc_2", 2, "transaction.total_amount", "INR 150,000")],
            },
          ],
          ordered_quantity_total: "2000",
          ordered_quantity_unit: "units",
          invoiced_quantity_total: "2000",
          invoiced_quantity_unit: "units",
          line_item_comparisons: [],
          discrepancies: [],
          provenance: [prov("bundle_1:doc_1", "doc_1", 1)],
        },
        delivery_comparison: {
          confirmed_delivery_records: deliveryConfirmed ? [dlvRecord] : [],
          dispatched_quantity_total: deliveryConfirmed ? "2000" : null,
          physically_received_quantity_total: deliveryConfirmed ? "1850" : null,
          damaged_quantity_total: deliveryConfirmed ? "20" : null,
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
        available_unlinked_evidence: graph.available_unlinked_evidence,
        missing_evidence_requirements: graph.missing_evidence_requirements,
        discrepancies: [
          {
            discrepancy_id: "disc:1",
            category: "non_tax_invoice_disclaimer",
            scope: "transaction",
            transaction_id: "txn_1",
            document_ids: ["bundle_1:doc_2"],
            description: "Linked invoice explicitly states it is not a valid tax invoice.",
            expected_or_primary_value: null,
            observed_or_comparing_value: null,
            delta_value: null,
            confidence: "direct_confirmed_linked",
            epistemic_status: "non_tax_document_disclaimer",
            resolved: false,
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
          ...(deliveryConfirmed
            ? [
                {
                  discrepancy_id: "disc:2",
                  category: "ordered_vs_received_mismatch" as const,
                  scope: "transaction" as const,
                  transaction_id: "txn_1",
                  document_ids: ["bundle_1:doc_1", "bundle_1:doc_3"],
                  description:
                    "Ordered quantity (2000) differs from confirmed physically recorded received quantity (1850).",
                  expected_or_primary_value: "2000",
                  observed_or_comparing_value: "1850",
                  delta_value: "-150",
                  confidence: "direct_confirmed_linked" as const,
                  epistemic_status: "observed_quantity_difference",
                  resolved: false as const,
                  provenance: [
                    prov(
                      "bundle_1:doc_3",
                      "doc_3",
                      3,
                      "delivery.physically_received_quantity",
                      "1,850 physically received recorded by warehouse",
                    ),
                  ],
                },
              ]
            : []),
        ],
        unresolved_questions: [
          {
            question_id: "q:1",
            category: "valid_tax_invoice_required",
            priority: "high",
            scope: "transaction",
            transaction_id: "txn_1",
            related_document_ids: ["bundle_1:doc_2"],
            question: "Has a valid GST tax invoice been issued for txn_1?",
            reason: "Linked invoice states GST excluded and not a valid tax invoice.",
            required_evidence: ["valid_tax_invoice"],
            provenance: [prov("bundle_1:doc_2", "doc_2", 2, "document_metadata.document_disclaimers[0]")],
          },
        ],
        provenance: [prov("bundle_1:doc_1", "doc_1", 1)],
      },
    ],
    unresolved_evidence: {
      unmatched_documents: [
        ...(deliveryConfirmed
          ? []
          : [
              {
                document_id: "bundle_1:doc_3",
                bundle_id: "bundle_1",
                source_filename: "synthetic_transaction_case_2.pdf",
                document_type: "delivery_challan_and_warehouse_receipt" as const,
                page_numbers: [3],
                unmatched_reason: "No PO or invoice reference.",
                explicit_references: ["challan:DFC/DC/26-091"],
                candidate_transaction_ids: ["txn_1"],
                candidate_supporting_signals: ["matching_buyer_name"],
                provenance: prov("bundle_1:doc_3", "doc_3", 3),
              },
            ]),
        {
          document_id: "bundle_1:doc_4",
          bundle_id: "bundle_1",
          source_filename: "synthetic_transaction_case_2.pdf",
          document_type: "payment_advice",
          page_numbers: [4],
          unmatched_reason: "Only UTRs present; no PO or invoice reference.",
          explicit_references: ["payment_utr:MAS-UTR-261210-441"],
          candidate_transaction_ids: ["txn_1"],
          candidate_supporting_signals: ["matching_buyer_name"],
          provenance: prov("bundle_1:doc_4", "doc_4", 4),
        },
        {
          document_id: "bundle_1:doc_5",
          bundle_id: "bundle_1",
          source_filename: "synthetic_transaction_case_2.pdf",
          document_type: "buyer_email",
          page_numbers: [5],
          unmatched_reason: "No explicit references.",
          explicit_references: [],
          candidate_transaction_ids: ["txn_1"],
          candidate_supporting_signals: ["matching_buyer_name"],
          provenance: prov("bundle_1:doc_5", "doc_5", 5),
        },
      ],
      delivery_records: deliveryConfirmed ? [] : [dlvRecord],
      payment_evidence: {
        confirmed_bank_settlements: [],
        unconfirmed_payment_advices: [
          {
            evidence_node_id: "ev:payA",
            document_id: "bundle_1:doc_4",
            match_status: "unmatched",
            payment_label: "Payment A",
            payment_reference_raw: "MAS-UTR-261210-441",
            payment_reference_canonical: "MAS-UTR-261210-441",
            payment_date: "2026-12-10",
            amount: "60000",
            currency_raw: "INR",
            currency_iso: "INR",
            stated_status: "Successful",
            evidence_source: "payer_payment_advice",
            confirmation_class: "payer_advice_unconfirmed",
            is_bank_confirmed: false,
            confirmation_note: "Payer-side advice record only; no supplier bank confirmation.",
            is_duplicate_utr: false,
            duplicate_of_evidence_node_id: null,
            duplicate_of_document_id: null,
            duplicate_of_transaction_id: null,
            confidence: "unconfirmed_payer_advice",
            epistemic_status: "unconfirmed_payer_advice",
            provenance: [prov("bundle_1:doc_4", "doc_4", 4, "payments[0]", "MAS-UTR-261210-441")],
          },
        ],
        duplicate_utr_entries: [],
        reported_secondary_payments: [],
        distinct_utr_references: ["MAS-UTR-261210-441"],
        bank_confirmation_status: "unconfirmed_advice_only",
      },
      holds_and_deductions: {
        provisional_holds: [
          {
            evidence_node_id: "ev:hold1",
            document_id: "bundle_1:doc_5",
            match_status: "unmatched",
            amount: "12000",
            currency_raw: "INR",
            currency_iso: "INR",
            reason: "Provisional hold for shortage and damage — not an agreed deduction.",
            agreement_status: "provisional_unagreed",
            is_provisional: true,
            is_agreed_deduction: false,
            missing_supporting_documents: ["signed final count", "debit note"],
            confidence: "provisional_unagreed",
            epistemic_status: "provisional_unagreed",
            provenance: [prov("bundle_1:doc_5", "doc_5", 5, "communication.provisional_holds[0]", "INR 12,000 hold")],
          },
        ],
        approved_deductions: [],
        unspecified_or_disputed_holds: [],
      },
      reported_secondary_evidence: [
        {
          evidence_node_id: "ev:sec1",
          document_id: "bundle_1:doc_5",
          kind: "reported_delivery_evidence",
          label: "Buyer email restates warehouse receipt count of 1,850 units",
          reported_source_note:
            "Secondary correspondence restating warehouse receipt figure; not independent primary receipt evidence.",
          attributes: { physically_received_quantity: "1850" },
          confidence: "reported_secondary",
          epistemic_status: "reported_secondary_reference",
          provenance: [prov("bundle_1:doc_5", "doc_5", 5, "delivery.physically_received_quantity", "1,850")],
        },
      ],
      discrepancies: deliveryConfirmed
        ? []
        : [
            {
              discrepancy_id: "disc:2",
              category: "dispatch_vs_receipt_shortage",
              scope: "unresolved_evidence",
              transaction_id: null,
              document_ids: ["bundle_1:doc_3"],
              description: "Dispatched quantity (2000) exceeds physically received quantity (1850).",
              expected_or_primary_value: "2000",
              observed_or_comparing_value: "1850",
              delta_value: "-150",
              confidence: "direct_unlinked",
              epistemic_status: "observed_quantity_difference",
              resolved: false,
              provenance: [
                prov(
                  "bundle_1:doc_3",
                  "doc_3",
                  3,
                  "delivery.physically_received_quantity",
                  "1,850 physically received recorded by warehouse",
                ),
              ],
            },
          ],
      missing_evidence_requirements: [],
      unresolved_questions: [],
    },
    global_duplicate_utrs: [],
    all_missing_evidence_requirements: graph.missing_evidence_requirements,
    warnings: [],
  };

  const confirmDecision: ReviewDecisionRecord = {
    decision_id: "revdec:1",
    candidate_id: "cand:doc_to_txn:bundle_1:doc_3->txn_1",
    action: "confirm",
    source_document_id: "bundle_1:doc_3",
    source_original_document_id: "doc_3",
    source_bundle_id: "bundle_1",
    source_filename: "synthetic_transaction_case_2.pdf",
    source_pages: [3],
    target_type: "transaction",
    target_id: "txn_1",
    target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
    resulting_transaction_id: "txn_1",
    rationale: "Confirmed challan date matches PO shipment.",
    reviewer: {
      reviewer_id: null,
      display_name: null,
      role: null,
      identity_source: "unrecorded",
    },
    decided_at: "2026-12-16T12:00:00Z",
    matching_state_fingerprint: "sha256:match_base",
    prior_review_state_fingerprint: "sha256:rev_0",
    supporting_signals_snapshot: [],
    provenance: [prov("bundle_1:doc_3", "doc_3", 3)],
  };

  const rejectDecision: ReviewDecisionRecord = {
    decision_id: deliveryConfirmed ? "revdec:2" : "revdec:1",
    candidate_id: "cand:doc_to_txn:bundle_1:doc_5->txn_1",
    action: "reject",
    source_document_id: "bundle_1:doc_5",
    source_original_document_id: "doc_5",
    source_bundle_id: "bundle_1",
    source_filename: "synthetic_transaction_case_2.pdf",
    source_pages: [5],
    target_type: "transaction",
    target_id: "txn_1",
    target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
    resulting_transaction_id: null,
    rationale: "Email belongs to separate dispute.",
    reviewer: {
      reviewer_id: null,
      display_name: null,
      role: null,
      identity_source: "unrecorded",
    },
    decided_at: "2026-12-16T12:05:00Z",
    matching_state_fingerprint: "sha256:match_base",
    prior_review_state_fingerprint: deliveryConfirmed ? "sha256:rev_1" : "sha256:rev_0",
    supporting_signals_snapshot: [],
    provenance: [prov("bundle_1:doc_5", "doc_5", 5)],
  };

  const history: ReviewDecisionRecord[] = [
    ...(deliveryConfirmed ? [confirmDecision] : []),
    ...(emailRejected ? [rejectDecision] : []),
  ];

  const queue: ReviewQueueResponse = {
    schema_version: "1.0",
    matching_state_fingerprint: "sha256:match_base",
    review_state_fingerprint:
      history.length === 0 ? "sha256:rev_0" : history.length === 1 ? "sha256:rev_1" : "sha256:rev_2",
    summary: {
      unmatched_document_count: deliveryConfirmed ? 2 : 3,
      automatic_confirmed_link_count: 1,
      human_confirmed_link_count: deliveryConfirmed ? 1 : 0,
      pending_candidate_count: (deliveryConfirmed ? 0 : 1) + (emailRejected ? 0 : 1),
      rejected_candidate_count: emailRejected ? 1 : 0,
      total_decision_count: history.length,
    },
    unmatched_documents: [],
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
        rationale: "Exact PO reference MAS/PO/26-1187.",
        review_decision_id: null,
        decided_at: null,
        reviewer: null,
        provenance: [prov("bundle_1:doc_1", "doc_1", 1, "document_metadata.document_reference")],
      },
    ],
    human_confirmed_links: deliveryConfirmed
      ? [
          {
            link_id: "hlink:1",
            link_origin: "human_confirmed",
            is_confirmed: true,
            transaction_id: "txn_1",
            source_document_id: "bundle_1:doc_3",
            source_original_document_id: "doc_3",
            source_bundle_id: "bundle_1",
            source_filename: "synthetic_transaction_case_2.pdf",
            source_pages: [3],
            target_document_id: "bundle_1:doc_1",
            target_original_document_id: "doc_1",
            target_bundle_id: "bundle_1",
            target_filename: "synthetic_transaction_case_2.pdf",
            target_pages: [1],
            match_rule: "human_review_confirmed",
            matched_reference_type: null,
            matched_value: null,
            confidence: "human_confirmed",
            rationale: "Confirmed challan date matches PO shipment.",
            review_decision_id: "revdec:1",
            decided_at: "2026-12-16T12:00:00Z",
            reviewer: confirmDecision.reviewer,
            provenance: [prov("bundle_1:doc_3", "doc_3", 3)],
          },
        ]
      : [],
    pending_candidates: [
      ...(deliveryConfirmed
        ? []
        : [
            {
              candidate_id: "cand:doc_to_txn:bundle_1:doc_3->txn_1",
              status: "pending" as const,
              link_origin: "candidate_unconfirmed" as const,
              is_confirmed: false as const,
              auto_merged: false as const,
              grants_transaction_membership: false as const,
              source_document_id: "bundle_1:doc_3",
              source_original_document_id: "doc_3",
              source_bundle_id: "bundle_1",
              source_filename: "synthetic_transaction_case_2.pdf",
              source_document_type: "delivery_challan_and_warehouse_receipt" as const,
              source_pages: [3],
              target_type: "transaction" as const,
              target_id: "txn_1",
              target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
              target_bundle_ids: ["bundle_1"],
              target_filenames: ["synthetic_transaction_case_2.pdf"],
              target_pages: [1, 2],
              match_rule: "party_signal_only" as const,
              confidence: "low_party_signal_only" as const,
              reason: "Matching buyer/supplier and dispatched quantity without shared PO reference.",
              supporting_signals: [
                {
                  category: "quantity" as const,
                  signal_code: "matching_stated_quantity",
                  description: "dispatched_quantity (2000) matches purchase_order_line_quantity (2000).",
                  source_value: "2000",
                  target_value: "2000",
                  provenance: [
                    prov("bundle_1:doc_3", "doc_3", 3, "delivery.physically_received_quantity", "1,850"),
                  ],
                },
              ],
              signal_categories_present: ["quantity" as const],
              provenance: [prov("bundle_1:doc_3", "doc_3", 3)],
            },
          ]),
      ...(emailRejected
        ? []
        : [
            {
              candidate_id: "cand:doc_to_txn:bundle_1:doc_5->txn_1",
              status: "pending" as const,
              link_origin: "candidate_unconfirmed" as const,
              is_confirmed: false as const,
              auto_merged: false as const,
              grants_transaction_membership: false as const,
              source_document_id: "bundle_1:doc_5",
              source_original_document_id: "doc_5",
              source_bundle_id: "bundle_1",
              source_filename: "synthetic_transaction_case_2.pdf",
              source_document_type: "buyer_email" as const,
              source_pages: [5],
              target_type: "transaction" as const,
              target_id: "txn_1",
              target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
              target_bundle_ids: ["bundle_1"],
              target_filenames: ["synthetic_transaction_case_2.pdf"],
              target_pages: [1, 2],
              match_rule: "party_signal_only" as const,
              confidence: "low_party_signal_only" as const,
              reason: "Matching buyer/supplier only; no explicit references.",
              supporting_signals: [
                {
                  category: "party" as const,
                  signal_code: "matching_buyer_name",
                  description: "Matching buyer name Meridian Auto Systems Private Limited.",
                  source_value: "Meridian Auto Systems Private Limited",
                  target_value: "Meridian Auto Systems Private Limited",
                  provenance: [prov("bundle_1:doc_5", "doc_5", 5, "parties.buyer_name")],
                },
              ],
              signal_categories_present: ["party" as const],
              provenance: [prov("bundle_1:doc_5", "doc_5", 5)],
            },
          ]),
    ],
    rejected_candidates: emailRejected
      ? [
          {
            candidate_id: "cand:doc_to_txn:bundle_1:doc_5->txn_1",
            status: "rejected",
            decision_id: rejectDecision.decision_id,
            source_document_id: "bundle_1:doc_5",
            source_original_document_id: "doc_5",
            source_bundle_id: "bundle_1",
            source_filename: "synthetic_transaction_case_2.pdf",
            source_pages: [5],
            target_type: "transaction",
            target_id: "txn_1",
            target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
            rationale: rejectDecision.rationale,
            reviewer: rejectDecision.reviewer,
            decided_at: rejectDecision.decided_at,
            supporting_signals_snapshot: [],
            provenance: [prov("bundle_1:doc_5", "doc_5", 5)],
          },
        ]
      : [],
    decision_history: history,
    warnings: [],
  };

  return { baseMatching, graph, report, queue, confirmDecision, rejectDecision };
}

function Stage3Harness({
  initialView,
}: {
  initialView: WorkbenchView;
}) {
  const { loadDemoFixture } = useLedger();
  const [view, setView] = useState<WorkbenchView>(initialView);
  return (
    <div>
      <TopBar activeView={view} onSelectView={setView} />
      <button type="button" onClick={() => void loadDemoFixture()}>
        Load Case 2
      </button>
      {view === "reconciliation" && (
        <ReconciliationView onOpenReview={() => setView("review")} />
      )}
      {view === "discrepancies" && (
        <DiscrepanciesView onOpenReview={() => setView("review")} />
      )}
      {view === "review" && (
        <HumanReviewView onOpenReconciliation={() => setView("reconciliation")} />
      )}
      <ProvenanceDrawer />
    </div>
  );
}

describe("Stage 3 Views & Human Review Integration", () => {
  it("renders ReconciliationView separating confirmed vs unresolved evidence, tax validity, holds, and provenance", async () => {
    const initial = buildScenario();
    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
      matchDocuments: vi.fn().mockResolvedValue(initial.baseMatching),
      buildEvidenceGraph: vi.fn().mockResolvedValue(initial.graph),
      reconcileEvidenceGraph: vi.fn().mockResolvedValue(initial.report),
      getReviewQueue: vi.fn().mockResolvedValue(initial.queue),
      submitReviewDecision: vi.fn(),
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={false}>
        <Stage3Harness initialView="reconciliation" />
      </LedgerProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Load Case 2" }));
    await waitFor(() => {
      expect(screen.getByText(/Invoice Document Supplied/i)).toBeTruthy();
    });

    // Epistemic distinctions preserved in confirmed section
    const confirmedSection = screen.getByRole("region", {
      name: "Confirmed transaction reconciliation",
    });
    expect(within(confirmedSection).getByText("Supplied — Not Tax Valid")).toBeTruthy();
    expect(within(confirmedSection).getByText("Valid Tax Invoice Not Satisfied")).toBeTruthy();
    expect(
      within(confirmedSection).getByText(/No delivery challan or warehouse receipt is confirmed linked/i),
    ).toBeTruthy();

    // Unresolved section keeps unmatched delivery, unconfirmed payment advice, provisional hold, and secondary evidence separate
    const unresSection = screen.getByRole("region", { name: "Unresolved and unlinked evidence" });
    expect(within(unresSection).getByText("DFC/DC/26-091")).toBeTruthy();
    expect(within(unresSection).getByText("Handwritten — Unverified")).toBeTruthy();
    expect(within(unresSection).getByText("Count Pending")).toBeTruthy();
    expect(within(unresSection).getByText("Payer Advice — Unconfirmed")).toBeTruthy();
    expect(within(unresSection).getByText("MAS-UTR-261210-441")).toBeTruthy();
    expect(within(unresSection).getByText("Provisional Hold — Unagreed")).toBeTruthy();
    expect(within(unresSection).getByText("Reported Secondary")).toBeTruthy();

    // Clicking disclaimer provenance opens ProvenanceDrawer
    fireEvent.click(
      within(confirmedSection).getByRole("button", {
        name: /Inspect source provenance for bundle_1:doc_2, p\.2, document_metadata\.document_disclaimers\[0\]/i,
      }),
    );
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText("SUPPLIER INVOICE")).toBeTruthy();
  });

  it("filters DiscrepanciesView by scope, separates unlinked vs missing evidence, and navigates provenance", async () => {
    const initial = buildScenario();
    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
      matchDocuments: vi.fn().mockResolvedValue(initial.baseMatching),
      buildEvidenceGraph: vi.fn().mockResolvedValue(initial.graph),
      reconcileEvidenceGraph: vi.fn().mockResolvedValue(initial.report),
      getReviewQueue: vi.fn().mockResolvedValue(initial.queue),
      submitReviewDecision: vi.fn(),
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={false}>
        <Stage3Harness initialView="discrepancies" />
      </LedgerProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Load Case 2" }));
    await waitFor(() => {
      expect(screen.getByText(/Identified Discrepancies \(2 of 2\)/i)).toBeTruthy();
    });

    // Filter strictly to Confirmed Transaction scope -> shows 1 of 2
    fireEvent.change(screen.getByLabelText("Filter discrepancies by scope"), {
      target: { value: "transaction" },
    });
    expect(screen.getByText(/Identified Discrepancies \(1 of 2\)/i)).toBeTruthy();

    // Supplied-but-unlinked vs truly missing kept strictly separate
    const unlinkedBox = screen.getByRole("region", { name: "Supplied but unlinked evidence" });
    const missingBox = screen.getByRole("region", { name: "Truly missing evidence requirements" });
    expect(within(unlinkedBox).getByText("Delivery Receipt")).toBeTruthy();
    expect(within(missingBox).getByText("Valid Tax Invoice")).toBeTruthy();

    // Provenance navigation from discrepancy
    fireEvent.click(
      screen.getAllByRole("button", {
        name: /Inspect source provenance for bundle_1:doc_2, p\.2, document_metadata\.document_disclaimers\[0\]/i,
      })[0]!,
    );
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("requires explicit confirmation, prevents duplicate submission, regenerates reconciliation on confirm, and preserves rejection in audit trail", async () => {
    const initial = buildScenario();
    const afterConfirm = buildScenario({ deliveryConfirmed: true });
    const afterReject = buildScenario({ deliveryConfirmed: true, emailRejected: true });

    let resolveConfirm!: (value: ReviewDecisionResponse) => void;
    const confirmPromise = new Promise<ReviewDecisionResponse>((resolve) => {
      resolveConfirm = resolve;
    });

    const submitMock = vi
      .fn()
      .mockReturnValueOnce(confirmPromise)
      .mockResolvedValueOnce({
        schema_version: "1.0",
        applied_decision: afterReject.rejectDecision,
        affected_transaction_ids: [],
        matching_state_fingerprint: afterReject.queue.matching_state_fingerprint,
        review_state_fingerprint: afterReject.queue.review_state_fingerprint,
        review_queue: afterReject.queue,
        decision_history: afterReject.queue.decision_history,
        updated_matching: { ...initial.baseMatching, warnings: ["updated_after_reject"] },
        evidence_graph: afterReject.graph,
        reconciliation_report: afterReject.report,
      } satisfies ReviewDecisionResponse);

    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
      matchDocuments: vi.fn().mockResolvedValue(initial.baseMatching),
      buildEvidenceGraph: vi.fn().mockResolvedValue(initial.graph),
      reconcileEvidenceGraph: vi.fn().mockResolvedValue(initial.report),
      getReviewQueue: vi.fn().mockResolvedValue(initial.queue),
      submitReviewDecision: submitMock,
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={false}>
        <Stage3Harness initialView="review" />
      </LedgerProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Load Case 2" }));
    await waitFor(() => {
      expect(
        screen.getByRole("article", { name: "Candidate cand:doc_to_txn:bundle_1:doc_3->txn_1" }),
      ).toBeTruthy();
    });

    const dlvCard = screen.getByRole("article", {
      name: "Candidate cand:doc_to_txn:bundle_1:doc_3->txn_1",
    });

    // Clicking Confirm Link MUST require explicit confirmation first (no immediate API call)
    fireEvent.click(within(dlvCard).getByRole("button", { name: "Confirm Link" }));
    expect(submitMock).not.toHaveBeenCalled();
    expect(within(dlvCard).getByRole("button", { name: "Confirm & Apply Link" })).toBeTruthy();

    // Cancel aborts cleanly
    fireEvent.click(within(dlvCard).getByRole("button", { name: "Cancel" }));
    expect(submitMock).not.toHaveBeenCalled();

    // Enter rationale, re-open confirm, and click Confirm & Apply Link twice rapidly
    fireEvent.change(within(dlvCard).getByLabelText(/Reviewer Rationale/i), {
      target: { value: "Confirmed challan date matches PO shipment." },
    });
    fireEvent.click(within(dlvCard).getByRole("button", { name: "Confirm Link" }));
    const applyBtn = within(dlvCard).getByRole("button", { name: "Confirm & Apply Link" });
    fireEvent.click(applyBtn);
    fireEvent.click(applyBtn);

    // Duplicate click prevented while in flight
    expect(submitMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Submitting Decision..." })).toBeTruthy();

    // Resolve backend regeneration response
    resolveConfirm({
      schema_version: "1.0",
      applied_decision: afterConfirm.confirmDecision,
      affected_transaction_ids: ["txn_1"],
      matching_state_fingerprint: afterConfirm.queue.matching_state_fingerprint,
      review_state_fingerprint: afterConfirm.queue.review_state_fingerprint,
      review_queue: afterConfirm.queue,
      decision_history: afterConfirm.queue.decision_history,
      updated_matching: { ...initial.baseMatching, warnings: ["updated_after_confirm"] },
      evidence_graph: afterConfirm.graph,
      reconciliation_report: afterConfirm.report,
    });

    await waitFor(() => {
      expect(screen.getByText(/Confirmed link \(cand:doc_to_txn:bundle_1:doc_3->txn_1\)/i)).toBeTruthy();
    });

    // Reject remaining doc_5 candidate -> suppressed from pending & preserved in Rejected + Audit History
    const emlCard = screen.getByRole("article", {
      name: "Candidate cand:doc_to_txn:bundle_1:doc_5->txn_1",
    });
    fireEvent.click(within(emlCard).getByRole("button", { name: "Reject Candidate" }));
    fireEvent.click(within(emlCard).getByRole("button", { name: "Confirm Rejection" }));

    await waitFor(() => {
      expect(screen.getByText(/No pending candidate links remain/i)).toBeTruthy();
    });

    // Second decision replayed against the ORIGINAL baseMatching (NOT updated_matching)!
    expect(submitMock).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        matching_response: initial.baseMatching,
        existing_decisions: afterConfirm.queue.decision_history,
        expected_state_fingerprint: "sha256:rev_1",
      }),
    );

    const rejSection = screen.getByRole("region", { name: "Rejected candidates" });
    expect(within(rejSection).getByText("cand:doc_to_txn:bundle_1:doc_5->txn_1")).toBeTruthy();

    // Switch to ReconciliationView -> regenerated report shows confirmed delivery DFC/DC/26-091!
    fireEvent.click(screen.getByRole("button", { name: /Inspect Updated Reconciliation/i }));
    const confirmedRec = screen.getByRole("region", {
      name: "Confirmed transaction reconciliation",
    });
    expect(within(confirmedRec).getByText("DFC/DC/26-091")).toBeTruthy();
    expect(within(confirmedRec).getByText(/Dispatched: 2,000/i)).toBeTruthy();
    expect(within(confirmedRec).getByText(/Received: 1,850/i)).toBeTruthy();
  });

  it("handles HTTP 409 stale-state conflicts gracefully and reloads queue against original baseMatchingResponse", async () => {
    const initial = buildScenario();
    const refreshedQueue: ReviewQueueResponse = {
      ...initial.queue,
      review_state_fingerprint: "sha256:rev_fresh",
    };

    const getQueueMock = vi
      .fn()
      .mockResolvedValueOnce(initial.queue)
      .mockResolvedValueOnce(refreshedQueue);

    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
      matchDocuments: vi.fn().mockResolvedValue(initial.baseMatching),
      buildEvidenceGraph: vi.fn().mockResolvedValue(initial.graph),
      reconcileEvidenceGraph: vi.fn().mockResolvedValue(initial.report),
      getReviewQueue: getQueueMock,
      submitReviewDecision: vi.fn().mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: 409,
          kind: "conflict",
          detail: "Stale review state: expected_state_fingerprint does not match current state.",
          endpoint: "/documents/review/decide",
        }),
      ),
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={false}>
        <Stage3Harness initialView="review" />
      </LedgerProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Load Case 2" }));
    await waitFor(() => {
      expect(
        screen.getByRole("article", { name: "Candidate cand:doc_to_txn:bundle_1:doc_3->txn_1" }),
      ).toBeTruthy();
    });

    // Clicking provenance chip inside candidate signal opens ProvenanceDrawer cleanly
    const dlvCard = screen.getByRole("article", {
      name: "Candidate cand:doc_to_txn:bundle_1:doc_3->txn_1",
    });
    fireEvent.click(
      within(dlvCard).getByRole("button", {
        name: /Inspect source provenance for bundle_1:doc_3, p\.3, delivery\.physically_received_quantity/i,
      }),
    );
    expect(screen.getByRole("dialog")).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    // Trigger stale 409 on confirm
    fireEvent.click(within(dlvCard).getByRole("button", { name: "Confirm Link" }));
    fireEvent.click(within(dlvCard).getByRole("button", { name: "Confirm & Apply Link" }));

    await waitFor(() => {
      expect(screen.getByText(/Stale Review State Conflict \(HTTP 409\)/i)).toBeTruthy();
    });

    // Clicking Reload Review Queue resyncs using the ORIGINAL baseMatchingResponse
    fireEvent.click(screen.getByRole("button", { name: "Reload Review Queue" }));

    await waitFor(() => {
      expect(screen.queryByText(/Stale Review State Conflict/i)).toBeNull();
    });
    expect(getQueueMock).toHaveBeenNthCalledWith(2, {
      matching_response: initial.baseMatching,
      existing_decisions: [],
    });
  });
});
