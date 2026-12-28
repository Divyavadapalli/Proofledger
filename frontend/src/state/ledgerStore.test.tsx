import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ProofLedgerApiError, type ProofLedgerApiClient } from "../api/client";
import {
  SYNTHETIC_CASE_2_EXTRACTION,
  SYNTHETIC_CASE_2_FIXTURE,
} from "../fixtures/syntheticCase2";
import {
  LedgerProvider,
  STATELESS_SESSION_NOTICE,
  useLedger,
} from "./ledgerStore";
import type {
  MatchingResponse,
  ReconciliationReport,
  ReviewDecisionRecord,
  ReviewDecisionResponse,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";

function createStubMatching(tag: string): MatchingResponse {
  return {
    schema_version: "1.0",
    input_bundle_count: 1,
    input_document_count: 5,
    normalized_documents: [],
    transaction_groups: [],
    unmatched_documents: [],
    ambiguous_matches: [],
    conflicts: [],
    warnings: [tag],
  };
}

function createStubGraph(): TransactionEvidenceGraph {
  return {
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
      confirmed_edge_count: 12,
      candidate_edge_count: 6,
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
}

function createStubReport(): ReconciliationReport {
  return {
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
      reconciliation_verdict_withheld_reason: "No payable amount computed.",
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
}

function createStubQueue(
  matchingFp: string,
  reviewFp: string,
  history: ReviewDecisionRecord[] = [],
): ReviewQueueResponse {
  return {
    schema_version: "1.0",
    matching_state_fingerprint: matchingFp,
    review_state_fingerprint: reviewFp,
    summary: {
      unmatched_document_count: 3 - history.length,
      automatic_confirmed_link_count: 1,
      human_confirmed_link_count: history.length,
      pending_candidate_count: Math.max(0, 6 - history.length),
      rejected_candidate_count: 0,
      total_decision_count: history.length,
    },
    unmatched_documents: [],
    automatic_confirmed_links: [],
    human_confirmed_links: [],
    pending_candidates: [],
    rejected_candidates: [],
    decision_history: history,
    warnings: [],
  };
}

function createMockApiClient(): ProofLedgerApiClient {
  return {
    checkHealth: vi.fn().mockResolvedValue({
      status: "ok",
      service: "ProofLedger API",
      version: "0.1.0",
      environment: "test",
    }),
    extractDocument: vi.fn().mockResolvedValue(SYNTHETIC_CASE_2_EXTRACTION),
    matchDocuments: vi.fn().mockResolvedValue(createStubMatching("base_automatic")),
    buildEvidenceGraph: vi.fn().mockResolvedValue(createStubGraph()),
    reconcileEvidenceGraph: vi.fn().mockResolvedValue(createStubReport()),
    getReviewQueue: vi
      .fn()
      .mockResolvedValue(createStubQueue("sha256:match_base", "sha256:rev_0", [])),
    submitReviewDecision: vi.fn(),
  };
}

function makeWrapper(apiClient: ProofLedgerApiClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <LedgerProvider apiClient={apiClient} autoCheckHealth={false}>
        {children}
      </LedgerProvider>
    );
  };
}

describe("LedgerStore Stage 1 Guarantees", () => {
  it("loads captured Synthetic Case 2 demo fixture through real backend pipeline with distinct demo mode", async () => {
    expect(SYNTHETIC_CASE_2_EXTRACTION.schema_version).toBe("2.0");
    expect(SYNTHETIC_CASE_2_EXTRACTION.filename).toBe("synthetic_transaction_case_2.pdf");
    expect(SYNTHETIC_CASE_2_EXTRACTION.document_count).toBe(5);
    expect(SYNTHETIC_CASE_2_FIXTURE.isDemoFixture).toBe(true);

    const api = createMockApiClient();
    const { result } = renderHook(() => useLedger(), { wrapper: makeWrapper(api) });

    expect(result.current.isStatelessSession).toBe(true);
    expect(result.current.statelessNotice).toBe(STATELESS_SESSION_NOTICE);

    await act(async () => {
      await result.current.loadDemoFixture();
    });

    expect(result.current.dataSourceMode).toBe("demo_fixture");
    expect(result.current.activeFixtureLabel).toBe(SYNTHETIC_CASE_2_FIXTURE.label);
    expect(result.current.pipelineStage).toBe("ready");
    expect(api.extractDocument).not.toHaveBeenCalled();
    expect(api.matchDocuments).toHaveBeenCalledWith([SYNTHETIC_CASE_2_EXTRACTION]);
    expect(api.buildEvidenceGraph).toHaveBeenCalledTimes(1);
    expect(api.reconcileEvidenceGraph).toHaveBeenCalledTimes(1);
    expect(api.getReviewQueue).toHaveBeenCalledTimes(1);
  });

  it("preserves succeeded extractions on partial failure and allows retrying individual failed files", async () => {
    const api = createMockApiClient();
    const bundle1 = { ...SYNTHETIC_CASE_2_EXTRACTION, filename: "ok.pdf" };
    const bundle2 = { ...SYNTHETIC_CASE_2_EXTRACTION, filename: "flaky.pdf" };

    (api.extractDocument as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(bundle1)
      .mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: 503,
          kind: "upstream_error",
          detail: "Temporary Gemini 503 error.",
          endpoint: "/documents/extract",
        }),
      )
      .mockResolvedValueOnce(bundle2);

    const { result } = renderHook(() => useLedger(), { wrapper: makeWrapper(api) });
    const fileOk = new File(["%PDF-1.4"], "ok.pdf", { type: "application/pdf" });
    const fileFlaky = new File(["%PDF-1.4"], "flaky.pdf", { type: "application/pdf" });

    await act(async () => {
      await result.current.uploadAndExtractFiles([fileOk, fileFlaky]);
    });

    // Partial failure: file 1 preserved, file 2 failed, matching not auto-run yet
    expect(result.current.dataSourceMode).toBe("live_upload");
    expect(result.current.pipelineStage).toBe("partial_extraction_failure");
    expect(result.current.extractionBundles).toHaveLength(1);
    expect(result.current.uploadedFiles[0]!.status).toBe("succeeded");
    expect(result.current.uploadedFiles[1]!.status).toBe("failed");
    expect(result.current.uploadedFiles[1]!.errorStatus).toBe(503);
    expect(api.matchDocuments).not.toHaveBeenCalled();

    // Retry ONLY the failed file -> both succeed -> pipeline runs with both bundles
    const failedId = result.current.uploadedFiles[1]!.fileId;
    await act(async () => {
      await result.current.retryFailedFile(failedId);
    });

    expect(result.current.uploadedFiles[0]!.status).toBe("succeeded");
    expect(result.current.uploadedFiles[1]!.status).toBe("succeeded");
    expect(result.current.uploadedFiles[1]!.attemptCount).toBe(2);
    expect(result.current.pipelineStage).toBe("ready");
    expect(api.matchDocuments).toHaveBeenCalledWith([bundle1, bundle2]);
  });

  it("allows continuing pipeline with only succeeded extractions after partial failure", async () => {
    const api = createMockApiClient();
    const bundle1 = { ...SYNTHETIC_CASE_2_EXTRACTION, filename: "ok.pdf" };
    (api.extractDocument as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(bundle1)
      .mockRejectedValueOnce(
        new ProofLedgerApiError({
          status: 415,
          kind: "unsupported_media_type",
          detail: "Unsupported file.",
          endpoint: "/documents/extract",
        }),
      );

    const { result } = renderHook(() => useLedger(), { wrapper: makeWrapper(api) });
    await act(async () => {
      await result.current.uploadAndExtractFiles([
        new File(["%PDF-1.4"], "ok.pdf", { type: "application/pdf" }),
        new File(["bad"], "bad.pdf", { type: "application/pdf" }),
      ]);
    });

    expect(result.current.pipelineStage).toBe("partial_extraction_failure");

    await act(async () => {
      await result.current.runPipelineWithSucceededExtractions();
    });

    expect(result.current.pipelineStage).toBe("ready");
    expect(api.matchDocuments).toHaveBeenCalledWith([bundle1]);
  });

  it("preserves original baseMatchingResponse separately from updatedMatchingResponse across decisions", async () => {
    const api = createMockApiClient();
    const baseMatch = createStubMatching("original_automatic_baseline");
    const updatedMatch1 = createStubMatching("post_decision_1");
    const updatedMatch2 = createStubMatching("post_decision_2");

    const dec1: ReviewDecisionRecord = {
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
      rationale: "Confirmed delivery",
      reviewer: {
        reviewer_id: null,
        display_name: null,
        role: null,
        identity_source: "unrecorded",
      },
      decided_at: "2026-12-16T10:00:00Z",
      matching_state_fingerprint: "sha256:match_base",
      prior_review_state_fingerprint: "sha256:rev_0",
      supporting_signals_snapshot: [],
      provenance: [],
    };
    const dec2: ReviewDecisionRecord = {
      ...dec1,
      decision_id: "revdec:2",
      candidate_id: "cand:doc_to_txn:bundle_1:doc_4->txn_1",
      source_document_id: "bundle_1:doc_4",
      source_original_document_id: "doc_4",
      source_pages: [4],
      prior_review_state_fingerprint: "sha256:rev_1",
    };

    (api.matchDocuments as ReturnType<typeof vi.fn>).mockResolvedValueOnce(baseMatch);
    (api.submitReviewDecision as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({
        schema_version: "1.0",
        applied_decision: dec1,
        affected_transaction_ids: ["txn_1"],
        matching_state_fingerprint: "sha256:match_base",
        review_state_fingerprint: "sha256:rev_1",
        review_queue: createStubQueue("sha256:match_base", "sha256:rev_1", [dec1]),
        decision_history: [dec1],
        updated_matching: updatedMatch1,
        evidence_graph: createStubGraph(),
        reconciliation_report: createStubReport(),
      } satisfies ReviewDecisionResponse)
      .mockResolvedValueOnce({
        schema_version: "1.0",
        applied_decision: dec2,
        affected_transaction_ids: ["txn_1"],
        matching_state_fingerprint: "sha256:match_base",
        review_state_fingerprint: "sha256:rev_2",
        review_queue: createStubQueue("sha256:match_base", "sha256:rev_2", [dec1, dec2]),
        decision_history: [dec1, dec2],
        updated_matching: updatedMatch2,
        evidence_graph: createStubGraph(),
        reconciliation_report: createStubReport(),
      } satisfies ReviewDecisionResponse);

    const { result } = renderHook(() => useLedger(), { wrapper: makeWrapper(api) });

    await act(async () => {
      await result.current.loadDemoFixture();
    });

    expect(result.current.baseMatchingResponse).toBe(baseMatch);
    expect(result.current.hasUnsavedReviewHistory).toBe(false);

    // Decision 1
    await act(async () => {
      const ok = await result.current.submitReviewDecision({
        candidate_id: dec1.candidate_id,
        action: "confirm",
      });
      expect(ok).toBe(true);
    });

    expect(result.current.baseMatchingResponse).toBe(baseMatch);
    expect(result.current.updatedMatchingResponse).toBe(updatedMatch1);
    expect(result.current.hasUnsavedReviewHistory).toBe(true);

    // Decision 2 MUST replay against the ORIGINAL baseMatch (NOT updatedMatch1) + [dec1] + sha256:rev_1
    await act(async () => {
      const ok = await result.current.submitReviewDecision({
        candidate_id: dec2.candidate_id,
        action: "confirm",
      });
      expect(ok).toBe(true);
    });

    expect(result.current.baseMatchingResponse).toBe(baseMatch);
    expect(result.current.updatedMatchingResponse).toBe(updatedMatch2);
    expect(api.submitReviewDecision).toHaveBeenNthCalledWith(2, {
      matching_response: baseMatch,
      existing_decisions: [dec1],
      decision: { candidate_id: dec2.candidate_id, action: "confirm" },
      expected_state_fingerprint: "sha256:rev_1",
      expected_matching_fingerprint: "sha256:match_base",
    });
  });

  it("flags stale-state 409 errors and recovers cleanly via reloadReviewQueue against baseMatchingResponse", async () => {
    const api = createMockApiClient();
    const baseMatch = createStubMatching("base");
    (api.matchDocuments as ReturnType<typeof vi.fn>).mockResolvedValueOnce(baseMatch);
    (api.submitReviewDecision as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new ProofLedgerApiError({
        status: 409,
        kind: "conflict",
        detail: "Stale review state: expected_state_fingerprint mismatch.",
        endpoint: "/documents/review/decide",
      }),
    );

    const { result } = renderHook(() => useLedger(), { wrapper: makeWrapper(api) });
    await act(async () => {
      await result.current.loadDemoFixture();
    });

    await act(async () => {
      const ok = await result.current.submitReviewDecision({
        candidate_id: "cand:doc_to_txn:bundle_1:doc_3->txn_1",
        action: "confirm",
      });
      expect(ok).toBe(false);
    });

    expect(result.current.reviewErrorStatus).toBe(409);
    expect(result.current.reviewErrorIsStale).toBe(true);

    await act(async () => {
      await result.current.reloadReviewQueue();
    });

    expect(result.current.reviewError).toBeNull();
    expect(result.current.reviewErrorIsStale).toBe(false);
    expect(api.getReviewQueue).toHaveBeenLastCalledWith({
      matching_response: baseMatch,
      existing_decisions: [],
    });
  });
});
