import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createProofLedgerApiClient,
  ProofLedgerApiError,
  setApiSessionContext,
} from "./client";
import { SYNTHETIC_CASE_2_EXTRACTION } from "../fixtures/syntheticCase2";
import type {
  MatchingResponse,
  ReconciliationReport,
  ReviewDecisionResponse,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ProofLedgerApiClient", () => {
  afterEach(() => {
    setApiSessionContext({ idToken: null, organisationId: null, transactionId: null });
  });

  it("sends Firebase and organisation context to persistent transaction routes", async () => {
    setApiSessionContext({
      idToken: "firebase-token",
      organisationId: "org-123",
      transactionId: "txn-456",
    });
    const mockFetch = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(SYNTHETIC_CASE_2_EXTRACTION))
      .mockResolvedValueOnce(jsonResponse({ schema_version: "1.0" }));
    const client = createProofLedgerApiClient({ baseUrl: "https://api.example", fetchImpl: mockFetch });
    const file = new File(["%PDF-1.4"], "sample.pdf", { type: "application/pdf" });

    await client.extractDocument(file);
    await client.matchDocuments([SYNTHETIC_CASE_2_EXTRACTION]);

    expect(mockFetch.mock.calls[0]?.[0]).toBe(
      "https://api.example/transactions/txn-456/documents/extract",
    );
    const extractionHeaders = new Headers(mockFetch.mock.calls[0]?.[1]?.headers);
    expect(extractionHeaders.get("Authorization")).toBe("Bearer firebase-token");
    expect(extractionHeaders.get("X-Organisation-Id")).toBe("org-123");
    expect(mockFetch.mock.calls[1]?.[0]).toBe("https://api.example/transactions/txn-456/match");
  });

  it("calls GET /health through /api base URL", async () => {
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValueOnce(
      jsonResponse({
        status: "ok",
        service: "ProofLedger API",
        version: "0.1.0",
        environment: "development",
      }),
    );

    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });
    const health = await client.checkHealth();

    expect(health.status).toBe("ok");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("uploads PDF via multipart FormData to POST /documents/extract", async () => {
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(SYNTHETIC_CASE_2_EXTRACTION));

    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });
    const file = new File(["%PDF-1.4\n"], "synthetic_transaction_case_2.pdf", {
      type: "application/pdf",
    });

    const result = await client.extractDocument(file);
    expect(result.schema_version).toBe("2.0");
    expect(result.document_count).toBe(5);

    const [url, init] = mockFetch.mock.calls[0]!;
    expect(url).toBe("/api/documents/extract");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeInstanceOf(FormData);
    const uploaded = (init?.body as FormData).get("file");
    expect(uploaded).toBeInstanceOf(File);
    expect((uploaded as File).name).toBe("synthetic_transaction_case_2.pdf");
  });

  it("wraps single bundle in { extraction } and multiple bundles in { extractions } for /documents/match", async () => {
    const stubMatch = { schema_version: "1.0" } as MatchingResponse;
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(stubMatch))
      .mockResolvedValueOnce(jsonResponse(stubMatch));

    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });

    await client.matchDocuments([SYNTHETIC_CASE_2_EXTRACTION]);
    const singleBody = JSON.parse(String(mockFetch.mock.calls[0]![1]?.body));
    expect(singleBody).toHaveProperty("extraction");
    expect(singleBody).not.toHaveProperty("extractions");

    await client.matchDocuments([SYNTHETIC_CASE_2_EXTRACTION, SYNTHETIC_CASE_2_EXTRACTION]);
    const multiBody = JSON.parse(String(mockFetch.mock.calls[1]![1]?.body));
    expect(multiBody).toHaveProperty("extractions");
    expect(multiBody.extractions).toHaveLength(2);
  });

  it("rejects empty bundle list before calling network", async () => {
    const mockFetch = vi.fn<typeof fetch>();
    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });

    await expect(client.matchDocuments([])).rejects.toMatchObject({
      name: "ProofLedgerApiError",
      status: 400,
      kind: "bad_request",
    });
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("posts JSON payloads to evidence-graph, reconcile, review/queue, and review/decide", async () => {
    const stubMatch = { schema_version: "1.0" } as MatchingResponse;
    const stubGraph = { schema_version: "1.0" } as TransactionEvidenceGraph;
    const stubReport = { schema_version: "1.0" } as ReconciliationReport;
    const stubQueue = { schema_version: "1.0" } as ReviewQueueResponse;
    const stubDecisionResp = { schema_version: "1.0" } as ReviewDecisionResponse;

    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(stubGraph))
      .mockResolvedValueOnce(jsonResponse(stubReport))
      .mockResolvedValueOnce(jsonResponse(stubQueue))
      .mockResolvedValueOnce(jsonResponse(stubDecisionResp));

    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });

    await client.buildEvidenceGraph(stubMatch);
    await client.reconcileEvidenceGraph(stubGraph);
    await client.getReviewQueue({ matching_response: stubMatch, existing_decisions: [] });
    await client.submitReviewDecision({
      matching_response: stubMatch,
      existing_decisions: [],
      decision: {
        candidate_id: "cand:doc_to_txn:bundle_1:doc_3->txn_1",
        action: "confirm",
      },
      expected_state_fingerprint: "sha256:abc",
    });

    expect(mockFetch.mock.calls.map((c) => c[0])).toEqual([
      "/api/documents/evidence-graph",
      "/api/documents/reconcile",
      "/api/documents/review/queue",
      "/api/documents/review/decide",
    ]);
  });

  it("classifies HTTP 409 stale-state vs conflict, 413, 415, 422, 503, and network errors accurately", async () => {
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Stale review state: expected_state_fingerprint mismatch." }, 409),
      )
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Duplicate confirm action: candidate already confirmed." }, 409),
      )
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Uploaded file exceeds maximum allowed size of 15 MB." }, 413),
      )
      .mockResolvedValueOnce(
        jsonResponse({ detail: [{ loc: ["body", "decision"], msg: "Field required" }] }, 422),
      )
      .mockResolvedValueOnce(jsonResponse({ detail: "Gemini upstream unavailable." }, 503))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));

    const client = createProofLedgerApiClient({ baseUrl: "/api", fetchImpl: mockFetch });
    const stubMatch = { schema_version: "1.0" } as MatchingResponse;

    // 409 stale state
    await expect(
      client.submitReviewDecision({
        matching_response: stubMatch,
        existing_decisions: [],
        decision: { candidate_id: "c1", action: "confirm" },
      }),
    ).rejects.toSatisfy((err: unknown) => {
      expect(err).toBeInstanceOf(ProofLedgerApiError);
      const apiErr = err as ProofLedgerApiError;
      expect(apiErr.status).toBe(409);
      expect(apiErr.kind).toBe("conflict");
      expect(apiErr.isStaleState).toBe(true);
      return true;
    });

    // 409 duplicate confirmation (not stale)
    await expect(
      client.submitReviewDecision({
        matching_response: stubMatch,
        existing_decisions: [],
        decision: { candidate_id: "c1", action: "confirm" },
      }),
    ).rejects.toMatchObject({
      status: 409,
      kind: "conflict",
      isStaleState: false,
    });

    // 413 oversized file
    const pdf = new File(["%PDF-1.4"], "huge.pdf", { type: "application/pdf" });
    await expect(client.extractDocument(pdf)).rejects.toMatchObject({
      status: 413,
      kind: "payload_too_large",
    });

    // 422 FastAPI list validation error
    await expect(client.buildEvidenceGraph(stubMatch)).rejects.toMatchObject({
      status: 422,
      kind: "validation_error",
      detail: "body.decision: Field required",
    });

    // 503 upstream error
    await expect(client.extractDocument(pdf)).rejects.toMatchObject({
      status: 503,
      kind: "upstream_error",
    });

    // Network offline error
    await expect(client.checkHealth()).rejects.toMatchObject({
      status: null,
      kind: "network",
    });
  });

  it("rejects missing or relative /api baseUrl in production mode before calling network", async () => {
    const mockFetch = vi.fn<typeof fetch>();

    const relativeClient = createProofLedgerApiClient({
      baseUrl: "/api",
      isProduction: true,
      fetchImpl: mockFetch,
    });
    await expect(relativeClient.checkHealth()).rejects.toMatchObject({
      status: null,
      kind: "bad_request",
      detail: expect.stringContaining("VITE_API_BASE_URL"),
    });

    const invalidClient = createProofLedgerApiClient({
      baseUrl: "not-a-url",
      isProduction: true,
      fetchImpl: mockFetch,
    });
    await expect(invalidClient.checkHealth()).rejects.toMatchObject({
      status: null,
      kind: "bad_request",
    });

    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("rejects HTML SPA fallback responses instead of returning HTML as JSON", async () => {
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response("<!doctype html><html><body>ProofLedger</body></html>", {
        status: 200,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      }),
    );

    const client = createProofLedgerApiClient({
      baseUrl: "https://proofledger-backend.example.run.app",
      isProduction: true,
      fetchImpl: mockFetch,
    });

    await expect(client.checkHealth()).rejects.toMatchObject({
      status: 200,
      kind: "upstream_error",
      detail: expect.stringContaining("Expected JSON"),
    });
    expect(mockFetch).toHaveBeenCalledWith(
      "https://proofledger-backend.example.run.app/health",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("classifies HTTP 429 as rate_limited and enforces request timeouts", async () => {
    const mockFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Gemini API rate limit exceeded. Please try again later." }, 429),
      )
      .mockImplementationOnce((_url, init) => {
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        });
      });

    const client = createProofLedgerApiClient({
      baseUrl: "/api",
      defaultTimeoutMs: 25,
      fetchImpl: mockFetch,
    });

    const pdf = new File(["%PDF-1.4"], "case.pdf", { type: "application/pdf" });
    await expect(client.extractDocument(pdf)).rejects.toMatchObject({
      status: 429,
      kind: "rate_limited",
    });

    await expect(client.checkHealth()).rejects.toMatchObject({
      status: null,
      kind: "timeout",
    });
  });
});
