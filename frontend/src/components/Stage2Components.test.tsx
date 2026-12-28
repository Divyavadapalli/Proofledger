import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ProofLedgerApiClient } from "../api/client";
import { SYNTHETIC_CASE_2_EXTRACTION } from "../fixtures/syntheticCase2";
import { LedgerProvider, useLedger } from "../state/ledgerStore";
import type {
  MatchingResponse,
  ProvenanceRef,
  ReconciliationReport,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";
import { EpistemicBadge } from "./EpistemicBadge";
import { ProvenanceChip } from "./ProvenanceChip";
import { ProvenanceDrawer } from "./ProvenanceDrawer";
import { TopBar } from "./TopBar";

afterEach(() => {
  cleanup();
});

const SAMPLE_PROV: ProvenanceRef = {
  bundle_id: "bundle_1",
  source_filename: "synthetic_transaction_case_2.pdf",
  document_id: "bundle_1:doc_2",
  original_document_id: "doc_2",
  source_pages: [2],
  field_path: "document_metadata.document_disclaimers[0]",
  source_text: "GST excluded. Synthetic test artefact, not a valid tax invoice.",
};

function createStubGraphWithDoc2(): TransactionEvidenceGraph {
  return {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 2,
    summary: {
      transaction_count: 1,
      document_count: 2,
      matched_document_count: 2,
      unmatched_document_count: 0,
      evidence_node_count: 4,
      direct_evidence_node_count: 4,
      reported_secondary_evidence_node_count: 0,
      contradiction_and_uncertainty_count: 1,
      missing_evidence_requirement_count: 1,
      available_unlinked_evidence_count: 0,
      confirmed_edge_count: 4,
      candidate_edge_count: 0,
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
        provenance: { ...SAMPLE_PROV, field_path: "document", source_text: "SUPPLIER INVOICE" },
        field_provenance: [
          {
            field_path: "document_metadata.document_reference",
            source_page: 2,
            source_text: "DFC/INV/26-204",
            confidence: 1.0,
          },
          {
            field_path: "document_metadata.document_disclaimers[0]",
            source_page: 2,
            source_text: "GST excluded. Synthetic test artefact, not a valid tax invoice.",
            confidence: 1.0,
          },
        ],
      },
    ],
    unmatched_document_node_ids: [],
    evidence_nodes: [],
    contradiction_and_uncertainty_nodes: [],
    missing_evidence_requirements: [],
    available_unlinked_evidence: [],
    confirmed_edges: [],
    candidate_edges: [],
    warnings: [],
  };
}

function createStubApi(): ProofLedgerApiClient {
  const matching: MatchingResponse = {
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
  const report: ReconciliationReport = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 2,
    summary: {
      transaction_case_count: 1,
      confirmed_document_count: 2,
      unmatched_document_count: 0,
      transaction_discrepancy_count: 1,
      unresolved_evidence_discrepancy_count: 0,
      unresolved_question_count: 1,
      missing_evidence_requirement_count: 1,
      available_unlinked_evidence_count: 0,
      confirmed_bank_settlement_count: 0,
      unconfirmed_payment_advice_count: 0,
      duplicate_utr_count: 0,
      provisional_hold_count: 0,
      approved_deduction_count: 0,
      reconciliation_verdict_withheld_reason: "Evidence-only summary; no payable computed.",
    },
    transaction_cases: [],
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
  const queue: ReviewQueueResponse = {
    schema_version: "1.0",
    matching_state_fingerprint: "sha256:m1",
    review_state_fingerprint: "sha256:r0",
    summary: {
      unmatched_document_count: 0,
      automatic_confirmed_link_count: 1,
      human_confirmed_link_count: 0,
      pending_candidate_count: 0,
      rejected_candidate_count: 0,
      total_decision_count: 0,
    },
    unmatched_documents: [],
    automatic_confirmed_links: [],
    human_confirmed_links: [],
    pending_candidates: [],
    rejected_candidates: [],
    decision_history: [],
    warnings: [],
  };

  return {
    checkHealth: vi.fn().mockResolvedValue({
      status: "ok",
      service: "ProofLedger API",
      version: "0.1.0",
      environment: "test",
    }),
    extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
    matchDocuments: vi.fn().mockResolvedValue(matching),
    buildEvidenceGraph: vi.fn().mockResolvedValue(createStubGraphWithDoc2()),
    reconcileEvidenceGraph: vi.fn().mockResolvedValue(report),
    getReviewQueue: vi.fn().mockResolvedValue(queue),
    submitReviewDecision: vi.fn(),
  };
}

describe("Stage 2 Shared Components", () => {
  it("renders distinct EpistemicBadge labels for availability, link origins, and verification states", () => {
    render(
      <div>
        <EpistemicBadge state="confirmed_linked" />
        <EpistemicBadge state="supplied_but_unlinked" />
        <EpistemicBadge state="not_supplied" />
        <EpistemicBadge state="automatic_explicit_reference" />
        <EpistemicBadge state="human_confirmed" />
        <EpistemicBadge state="candidate_unconfirmed" />
        <EpistemicBadge state="supplied_not_tax_valid" />
        <EpistemicBadge state="payer_advice_unconfirmed" />
        <EpistemicBadge state="provisional_unagreed" />
      </div>,
    );

    expect(screen.getByText("Confirmed Linked")).toBeTruthy();
    expect(screen.getByText("Supplied — Unlinked")).toBeTruthy();
    expect(screen.getByText("Not Supplied")).toBeTruthy();
    expect(screen.getByText("Automatic Explicit Reference")).toBeTruthy();
    expect(screen.getByText("Human Confirmed")).toBeTruthy();
    expect(screen.getByText("Unconfirmed Candidate")).toBeTruthy();
    expect(screen.getByText("Supplied — Not Tax Valid")).toBeTruthy();
    expect(screen.getByText("Payer Advice — Unconfirmed")).toBeTruthy();
    expect(screen.getByText("Provisional Hold — Unagreed")).toBeTruthy();
  });

  it("opens ProvenanceDrawer from ProvenanceChip with field provenance and honest Demo Fixture preview notice", async () => {
    const api = createStubApi();

    function Harness() {
      const { loadDemoFixture } = useLedger();
      return (
        <div>
          <TopBar activeView="upload" onSelectView={() => {}} />
          <button type="button" onClick={() => void loadDemoFixture()}>
            Trigger Demo
          </button>
          <ProvenanceChip provenance={SAMPLE_PROV} />
          <ProvenanceDrawer />
        </div>
      );
    }

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={true}>
        <Harness />
      </LedgerProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText(/API Online/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Trigger Demo" }));
    await waitFor(() => {
      expect(screen.getByText(/DEMO FIXTURE ACTIVE/i)).toBeTruthy();
    });

    // Click ProvenanceChip -> opens accessible dialog with exact provenance & demo notice
    fireEvent.click(
      screen.getByRole("button", { name: /Inspect source provenance for bundle_1:doc_2/i }),
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeTruthy();
    expect(screen.getByText("SUPPLIER INVOICE")).toBeTruthy();
    expect(screen.getByText("DFC/INV/26-204")).toBeTruthy();
    expect(
      screen.getAllByText(/GST excluded\. Synthetic test artefact, not a valid tax invoice\./i)
        .length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/No binary PDF file was uploaded in this browser session/i)).toBeTruthy();

    // Pressing Escape closes the drawer cleanly
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("renders embedded PDF iframe page preview in ProvenanceDrawer for Live Uploaded PDFs", async () => {
    const api = createStubApi();
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn().mockReturnValue("blob:proofledger-test");
    URL.revokeObjectURL = vi.fn();

    function LiveUploadHarness() {
      const { uploadAndExtractFiles } = useLedger();
      const file = new File(["%PDF-1.4\n"], "synthetic_transaction_case_2.pdf", {
        type: "application/pdf",
      });
      return (
        <div>
          <button type="button" onClick={() => void uploadAndExtractFiles([file])}>
            Upload Live PDF
          </button>
          <ProvenanceChip provenance={SAMPLE_PROV} />
          <ProvenanceDrawer />
        </div>
      );
    }

    try {
      render(
        <LedgerProvider apiClient={api} autoCheckHealth={false}>
          <LiveUploadHarness />
        </LedgerProvider>,
      );

      fireEvent.click(screen.getByRole("button", { name: "Upload Live PDF" }));
      await waitFor(() => {
        expect(api.getReviewQueue).toHaveBeenCalledTimes(1);
      });

      fireEvent.click(
        screen.getByRole("button", { name: /Inspect source provenance for bundle_1:doc_2/i }),
      );

      const iframe = screen.getByTitle(
        "PDF preview for synthetic_transaction_case_2.pdf page 2",
      ) as HTMLIFrameElement;
      expect(iframe.getAttribute("src")).toBe("blob:proofledger-test#page=2");
    } finally {
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });
});
