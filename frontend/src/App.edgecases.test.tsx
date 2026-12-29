import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProofLedgerApiError, type ProofLedgerApiClient } from "./api/client";
import { ProvenanceDrawer } from "./components/ProvenanceDrawer";
import { TopBar, type WorkbenchView } from "./components/TopBar";
import { SYNTHETIC_CASE_2_EXTRACTION } from "./fixtures/syntheticCase2";
import { LedgerProvider, useLedger } from "./state/ledgerStore";
import type {
  MatchingResponse,
  ReconciliationReport,
  ReviewDecisionRecord,
  ReviewDecisionResponse,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "./types/contracts";
import { HumanReviewView } from "./views/HumanReviewView";
import { UploadPipelineView } from "./views/UploadPipelineView";

afterEach(() => {
  cleanup();
});

function createMinimalBackendFixtures() {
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
      evidence_node_count: 5,
      direct_evidence_node_count: 5,
      reported_secondary_evidence_node_count: 0,
      contradiction_and_uncertainty_count: 1,
      missing_evidence_requirement_count: 1,
      available_unlinked_evidence_count: 1,
      confirmed_edge_count: 4,
      candidate_edge_count: 1,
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
  const report: ReconciliationReport = {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    summary: {
      transaction_case_count: 1,
      confirmed_document_count: 2,
      unmatched_document_count: 3,
      transaction_discrepancy_count: 1,
      unresolved_evidence_discrepancy_count: 0,
      unresolved_question_count: 1,
      missing_evidence_requirement_count: 1,
      available_unlinked_evidence_count: 1,
      confirmed_bank_settlement_count: 0,
      unconfirmed_payment_advice_count: 2,
      duplicate_utr_count: 0,
      provisional_hold_count: 1,
      approved_deduction_count: 0,
      reconciliation_verdict_withheld_reason: "Evidence-only summary.",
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
  const decisionRec: ReviewDecisionRecord = {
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
    rationale: null,
    reviewer: {
      reviewer_id: null,
      display_name: null,
      role: null,
      identity_source: "unrecorded",
    },
    decided_at: "2026-12-16T12:00:00Z",
    matching_state_fingerprint: "sha256:m1",
    prior_review_state_fingerprint: "sha256:r0",
    supporting_signals_snapshot: [],
    provenance: [],
  };
  const queueInitial: ReviewQueueResponse = {
    schema_version: "1.0",
    matching_state_fingerprint: "sha256:m1",
    review_state_fingerprint: "sha256:r0",
    summary: {
      unmatched_document_count: 3,
      automatic_confirmed_link_count: 1,
      human_confirmed_link_count: 0,
      pending_candidate_count: 1,
      rejected_candidate_count: 0,
      total_decision_count: 0,
    },
    unmatched_documents: [],
    automatic_confirmed_links: [],
    human_confirmed_links: [],
    pending_candidates: [
      {
        candidate_id: "cand:doc_to_txn:bundle_1:doc_3->txn_1",
        status: "pending",
        link_origin: "candidate_unconfirmed",
        is_confirmed: false,
        auto_merged: false,
        grants_transaction_membership: false,
        source_document_id: "bundle_1:doc_3",
        source_original_document_id: "doc_3",
        source_bundle_id: "bundle_1",
        source_filename: "synthetic_transaction_case_2.pdf",
        source_document_type: "delivery_challan_and_warehouse_receipt",
        source_pages: [3],
        target_type: "transaction",
        target_id: "txn_1",
        target_document_ids: ["bundle_1:doc_1", "bundle_1:doc_2"],
        target_bundle_ids: ["bundle_1"],
        target_filenames: ["synthetic_transaction_case_2.pdf"],
        target_pages: [1, 2],
        match_rule: "party_signal_only",
        confidence: "low_party_signal_only",
        reason: "Matching buyer/supplier only.",
        supporting_signals: [
          {
            category: "party",
            signal_code: "matching_buyer_name",
            description: "Matching buyer name.",
            source_value: "Meridian",
            target_value: "Meridian",
            provenance: [],
          },
        ],
        signal_categories_present: ["party"],
        provenance: [],
      },
    ],
    rejected_candidates: [],
    decision_history: [],
    warnings: [],
  };
  const decisionResp: ReviewDecisionResponse = {
    schema_version: "1.0",
    applied_decision: decisionRec,
    affected_transaction_ids: ["txn_1"],
    matching_state_fingerprint: "sha256:m1",
    review_state_fingerprint: "sha256:r1",
    review_queue: {
      ...queueInitial,
      review_state_fingerprint: "sha256:r1",
      summary: {
        ...queueInitial.summary,
        human_confirmed_link_count: 1,
        pending_candidate_count: 0,
        total_decision_count: 1,
      },
      pending_candidates: [],
      decision_history: [decisionRec],
    },
    decision_history: [decisionRec],
    updated_matching: matching,
    evidence_graph: graph,
    reconciliation_report: report,
  };

  return { matching, graph, report, queueInitial, decisionResp };
}

function EdgeCaseAppHarness({ initialView = "home" }: { initialView?: WorkbenchView }) {
  const [view, setView] = useState<WorkbenchView>(initialView);
  const { decisionHistory } = useLedger();
  return (
    <div>
      <TopBar activeView={view} onSelectView={setView} />
      <span data-testid="history-count">{decisionHistory.length}</span>
      {(view === "home" || view === "upload") && (
        <UploadPipelineView onOpenOverview={() => setView("transactions")} />
      )}
      {(view === "evidence" || view === "review") && (
        <HumanReviewView onOpenReconciliation={() => setView("transactions")} />
      )}
      <ProvenanceDrawer />
    </div>
  );
}

describe("Stage 4 Edge Cases", () => {
  it("detects backend offline state and recovers cleanly via Recheck button", async () => {
    const checkHealthMock = vi
      .fn()
      .mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: null,
          kind: "network",
          detail: "Unable to reach ProofLedger backend (Failed to fetch).",
          endpoint: "/health",
        }),
      )
      .mockResolvedValueOnce({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      });

    const api: ProofLedgerApiClient = {
      checkHealth: checkHealthMock,
      extractDocument: vi.fn(),
      matchDocuments: vi.fn(),
      buildEvidenceGraph: vi.fn(),
      reconcileEvidenceGraph: vi.fn(),
      getReviewQueue: vi.fn(),
      submitReviewDecision: vi.fn(),
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={true}>
        <EdgeCaseAppHarness />
      </LedgerProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("API Offline")).toBeTruthy();
    });
    expect(screen.getByText(/ProofLedger Backend Unreachable/i)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Select PDF Files" }) as HTMLButtonElement).disabled).toBe(true);
    expect(
      (screen.getByRole("button", { name: /Run Synthetic Case 2 Fixture/i }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    // Click Recheck -> recovers cleanly
    fireEvent.click(screen.getByRole("button", { name: "Recheck" }));
    await waitFor(() => {
      expect(screen.getByText(/API Online/i)).toBeTruthy();
    });
    expect(screen.queryByText(/ProofLedger Backend Unreachable/i)).toBeNull();
    expect((screen.getByRole("button", { name: "Select PDF Files" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("rejects empty, non-PDF, and oversized (>15 MB) files before upload and surfaces server 400 errors", async () => {
    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: 400,
          kind: "bad_request",
          detail: "Uploaded file is not a valid PDF document.",
          endpoint: "/documents/extract",
        }),
      ),
      matchDocuments: vi.fn(),
      buildEvidenceGraph: vi.fn(),
      reconcileEvidenceGraph: vi.fn(),
      getReviewQueue: vi.fn(),
      submitReviewDecision: vi.fn(),
    };

    render(
      <LedgerProvider apiClient={api} autoCheckHealth={true}>
        <EdgeCaseAppHarness />
      </LedgerProvider>,
    );
    await waitFor(() => expect(screen.getByText(/API Online/i)).toBeTruthy());

    const input = document.getElementById("proofledger-pdf-upload") as HTMLInputElement;
    const emptyPdf = new File([], "empty.pdf", { type: "application/pdf" });
    const txtFile = new File(["plain text"], "doc.txt", { type: "text/plain" });
    const hugePdf = new File(["x"], "too_big.pdf", { type: "application/pdf" });
    Object.defineProperty(hugePdf, "size", { value: 16 * 1024 * 1024 });
    const corruptPdf = new File(["not-pdf-header"], "corrupt.pdf", { type: "application/pdf" });

    fireEvent.change(input, { target: { files: [emptyPdf, txtFile, hugePdf, corruptPdf] } });

    await waitFor(() => {
      expect(
        screen.getAllByText(/Uploaded file is not a valid PDF document\./i).length,
      ).toBeGreaterThanOrEqual(2);
    });
    expect(screen.getByText(/"empty\.pdf" rejected: file is empty\./i)).toBeTruthy();
    expect(screen.getByText(/"doc\.txt" rejected: only \.pdf files are supported\./i)).toBeTruthy();
    expect(screen.getByText(/"too_big\.pdf" rejected: exceeds the 15 MB upload limit\./i)).toBeTruthy();
    expect(api.extractDocument).toHaveBeenCalledTimes(1);
  });

  it("guards session reset with unsaved-history confirmation and cleanly separates Demo vs Live modes", async () => {
    const f = createMinimalBackendFixtures();
    const api: ProofLedgerApiClient = {
      checkHealth: vi.fn().mockResolvedValue({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "test",
      }),
      extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
      matchDocuments: vi.fn().mockResolvedValue(f.matching),
      buildEvidenceGraph: vi.fn().mockResolvedValue(f.graph),
      reconcileEvidenceGraph: vi.fn().mockResolvedValue(f.report),
      getReviewQueue: vi.fn().mockResolvedValue(f.queueInitial),
      submitReviewDecision: vi.fn().mockResolvedValue(f.decisionResp),
    };

    const confirmSpy = vi.spyOn(window, "confirm");
    try {
      render(
        <LedgerProvider apiClient={api} autoCheckHealth={true}>
          <EdgeCaseAppHarness />
        </LedgerProvider>,
      );
      await waitFor(() => expect(screen.getByText(/API Online/i)).toBeTruthy());

      // 1. Load Demo Fixture -> visibly badged Demo Fixture
      fireEvent.click(screen.getByRole("button", { name: /Run Synthetic Case 2 Fixture/i }));
      await waitFor(() => expect(screen.getByText(/DEMO FIXTURE ACTIVE:/i)).toBeTruthy());

      // 2. Confirm a decision in Evidence (Human Review) so unsaved review history exists
      fireEvent.click(screen.getByRole("button", { name: /Evidence/i }));
      fireEvent.click(screen.getByRole("button", { name: "Confirm Link" }));
      fireEvent.click(screen.getByRole("button", { name: "Confirm & Apply Link" }));
      await waitFor(() => expect(screen.getByTestId("history-count").textContent).toBe("1"));

      // 3. Click Reset Session -> cancel keeps decision history intact
      confirmSpy.mockReturnValueOnce(false);
      fireEvent.click(screen.getByRole("button", { name: "Reset Session" }));
      expect(confirmSpy).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId("history-count").textContent).toBe("1");

      // 4. Click Reset Session -> confirm resets session & clears Demo Fixture banner
      confirmSpy.mockReturnValueOnce(true);
      fireEvent.click(screen.getByRole("button", { name: "Reset Session" }));
      await waitFor(() => expect(screen.getByTestId("history-count").textContent).toBe("0"));
      expect(screen.queryByText(/DEMO FIXTURE ACTIVE:/i)).toBeNull();

      // 5. Upload Live PDF -> switches visibly to Live Upload badge without Demo Fixture banner
      const input = document.getElementById("proofledger-pdf-upload") as HTMLInputElement;
      const livePdf = new File(["%PDF-1.4\n"], "real_invoice.pdf", { type: "application/pdf" });
      fireEvent.change(input, { target: { files: [livePdf] } });
      await waitFor(() => expect(api.extractDocument).toHaveBeenCalledTimes(1));
      expect(screen.getAllByText("Live Upload").length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/DEMO FIXTURE ACTIVE:/i)).toBeNull();
    } finally {
      confirmSpy.mockRestore();
    }
  });
});
