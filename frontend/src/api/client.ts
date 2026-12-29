/**
 * Typed HTTP client for ProofLedger Backend API v1.0.
 *
 * Uses the Vite /api proxy by default so zero backend CORS changes are required.
 * Surfaces structured ProofLedgerApiError instances (preserving HTTP status codes
 * such as 404, 409 Conflict / Stale State, 413, 415, 422, 502, 503) without
 * fabricating fallback results when the backend is unavailable or returns errors.
 */

import type {
  DocumentExtractionResponse,
  HealthResponse,
  MatchingResponse,
  ReconciliationReport,
  ReviewDecisionRequest,
  ReviewDecisionResponse,
  ReviewQueueRequest,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";

export const DEFAULT_API_BASE_URL = "/api";

export type ApiErrorKind =
  | "network"
  | "bad_request"
  | "not_found"
  | "conflict"
  | "payload_too_large"
  | "unsupported_media_type"
  | "validation_error"
  | "rate_limited"
  | "timeout"
  | "upstream_error"
  | "server_error"
  | "unknown";

export class ProofLedgerApiError extends Error {
  readonly status: number | null;
  readonly kind: ApiErrorKind;
  readonly detail: string;
  readonly endpoint: string;
  readonly isStaleState: boolean;

  constructor(params: {
    status: number | null;
    kind: ApiErrorKind;
    detail: string;
    endpoint: string;
  }) {
    super(params.detail);
    this.name = "ProofLedgerApiError";
    this.status = params.status;
    this.kind = params.kind;
    this.detail = params.detail;
    this.endpoint = params.endpoint;
    this.isStaleState =
      params.status === 409 &&
      (params.detail.toLowerCase().includes("stale") ||
        params.detail.toLowerCase().includes("fingerprint"));
  }
}

function classifyStatus(status: number): ApiErrorKind {
  if (status === 400) return "bad_request";
  if (status === 404) return "not_found";
  if (status === 409) return "conflict";
  if (status === 413) return "payload_too_large";
  if (status === 415) return "unsupported_media_type";
  if (status === 422) return "validation_error";
  if (status === 429) return "rate_limited";
  if (status === 502 || status === 503 || status === 504) return "upstream_error";
  if (status >= 500) return "server_error";
  return "unknown";
}

function extractErrorDetail(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            const loc = Array.isArray((item as { loc?: unknown }).loc)
              ? `${((item as { loc: unknown[] }).loc).join(".")}: `
              : "";
            return `${loc}${String((item as { msg: unknown }).msg)}`;
          }
          return JSON.stringify(item);
        })
        .join("; ");
    }
  }
  return fallback;
}

export interface ProofLedgerApiClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  isProduction?: boolean;
  defaultTimeoutMs?: number;
  extractTimeoutMs?: number;
}

function validateProductionBaseUrl(
  rawBaseUrl: string | undefined,
  isProduction: boolean,
): string | null {
  const trimmed = (rawBaseUrl ?? "").trim().replace(/\/+$/, "");
  if (!isProduction) {
    return null;
  }
  if (!trimmed || trimmed === DEFAULT_API_BASE_URL || trimmed.startsWith("/")) {
    return (
      "Production API URL (VITE_API_BASE_URL) is missing or set to a relative path ('/api'). " +
      "Rebuild the frontend with VITE_API_BASE_URL set to the ProofLedger backend URL."
    );
  }
  if (!/^https?:\/\/.+/i.test(trimmed)) {
    return `Invalid VITE_API_BASE_URL '${trimmed}'. Expected an http:// or https:// backend URL.`;
  }
  return null;
}

export interface ApiSessionContext {
  idToken: string | null;
  organisationId: string | null;
  transactionId: string | null;
}

export interface OrganisationSummary {
  id: string;
  name: string;
  gstin: string | null;
  role: "owner" | "finance_member" | "reviewer";
}

export interface TransactionSummary {
  id: string;
  title: string;
  source_mode: "live_upload" | "demo_fixture";
  created_at: string;
  updated_at: string;
}

export interface PersistentTransaction extends TransactionSummary {
  documents: {
    id: string;
    filename: string;
    sha256: string;
    page_count: number;
    file_size_bytes: number;
    created_at: string;
  }[];
  extractions: DocumentExtractionResponse[];
  base_matching: MatchingResponse | null;
  matching: MatchingResponse | null;
  evidence_graph: TransactionEvidenceGraph | null;
  reconciliation_report: ReconciliationReport | null;
  decision_history: ReviewQueueResponse["decision_history"];
}

let apiSessionContext: ApiSessionContext = {
  idToken: null,
  organisationId: null,
  transactionId: null,
};
const persistedReports = new Map<string, {
  evidence_graph: TransactionEvidenceGraph;
  reconciliation_report: ReconciliationReport;
}>();

export function setApiSessionContext(
  context: Partial<ApiSessionContext>,
): void {
  apiSessionContext = { ...apiSessionContext, ...context };
}

export function setApiTransactionId(transactionId: string | null): void {
  apiSessionContext = { ...apiSessionContext, transactionId };
  if (typeof window !== "undefined") {
    if (transactionId) {
      window.localStorage.setItem("proofledger.transactionId", transactionId);
    } else {
      window.localStorage.removeItem("proofledger.transactionId");
    }
  }
}

export function hasPersistentApiContext(): boolean {
  return Boolean(apiSessionContext.idToken && apiSessionContext.organisationId);
}

export interface ProofLedgerApiClient {
  checkHealth(signal?: AbortSignal): Promise<HealthResponse>;
  extractDocument(file: File, signal?: AbortSignal): Promise<DocumentExtractionResponse>;
  matchDocuments(
    bundles: DocumentExtractionResponse[],
    signal?: AbortSignal,
  ): Promise<MatchingResponse>;
  buildEvidenceGraph(
    matching: MatchingResponse,
    signal?: AbortSignal,
  ): Promise<TransactionEvidenceGraph>;
  reconcileEvidenceGraph(
    graph: TransactionEvidenceGraph,
    signal?: AbortSignal,
  ): Promise<ReconciliationReport>;
  getReviewQueue(
    request: ReviewQueueRequest,
    signal?: AbortSignal,
  ): Promise<ReviewQueueResponse>;
  submitReviewDecision(
    request: ReviewDecisionRequest,
    signal?: AbortSignal,
  ): Promise<ReviewDecisionResponse>;
  listOrganisations?(): Promise<OrganisationSummary[]>;
  createOrganisation?(input: { name: string; gstin?: string }): Promise<OrganisationSummary>;
  createTransaction?(input: { title: string; source_mode?: "live_upload" | "demo_fixture" }): Promise<TransactionSummary>;
  listTransactions?(): Promise<TransactionSummary[]>;
  getTransaction?(transactionId: string): Promise<PersistentTransaction>;
  getDocumentSignedUrl?(documentId: string): Promise<{ url: string; expires_in_seconds: number }>;
  saveDemoFixture?(extraction: DocumentExtractionResponse): Promise<void>;
  listAuditEvents?(): Promise<{
    id: string;
    actor_user_id: string;
    organisation_id: string;
    action: string;
    resource: Record<string, unknown>;
    timestamp: string;
    metadata: Record<string, unknown>;
  }[]>;
}

export function createProofLedgerApiClient(
  options: ProofLedgerApiClientOptions = {},
): ProofLedgerApiClient {
  const isProduction = options.isProduction ?? Boolean(import.meta.env?.PROD);
  const rawBaseUrl =
    options.baseUrl ??
    (import.meta.env?.VITE_API_BASE_URL as string | undefined) ??
    DEFAULT_API_BASE_URL;
  const configError = validateProductionBaseUrl(rawBaseUrl, isProduction);
  const baseUrl = rawBaseUrl.trim().replace(/\/+$/, "");
  const fetchFn = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const defaultTimeoutMs = options.defaultTimeoutMs ?? 30_000;
  const extractTimeoutMs = options.extractTimeoutMs ?? 240_000;

  async function requestJson<T>(
    endpoint: string,
    init: RequestInit,
    timeoutMs: number = defaultTimeoutMs,
  ): Promise<T> {
    if (configError) {
      throw new ProofLedgerApiError({
        status: null,
        kind: "bad_request",
        detail: configError,
        endpoint,
      });
    }

    const url = `${baseUrl}${endpoint}`;
    const headers = new Headers(init.headers);
    if (apiSessionContext.idToken) {
      headers.set("Authorization", `Bearer ${apiSessionContext.idToken}`);
    }
    if (apiSessionContext.organisationId) {
      headers.set("X-Organisation-Id", apiSessionContext.organisationId);
    }
    const controller = new AbortController();
    const externalSignal = init.signal;
    let timedOut = false;

    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) {
        controller.abort();
      } else {
        externalSignal.addEventListener("abort", onExternalAbort, { once: true });
      }
    }

    const timer = globalThis.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);

    let response: Response;
    try {
      response = await fetchFn(url, { ...init, headers, signal: controller.signal });
    } catch (error) {
      if (timedOut) {
        throw new ProofLedgerApiError({
          status: null,
          kind: "timeout",
          detail: `ProofLedger backend request timed out after ${Math.round(timeoutMs / 1000)}s.`,
          endpoint,
        });
      }
      const message =
        error instanceof Error && error.message
          ? `Unable to reach ProofLedger backend (${error.message}).`
          : "Unable to reach ProofLedger backend.";
      throw new ProofLedgerApiError({
        status: null,
        kind: "network",
        detail: message,
        endpoint,
      });
    } finally {
      globalThis.clearTimeout(timer);
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    }

    const contentType = (response.headers.get("content-type") ?? "").toLowerCase();
    let parsedBody: unknown = null;
    if (contentType.includes("application/json")) {
      try {
        parsedBody = await response.json();
      } catch {
        parsedBody = null;
      }
    } else {
      const text = await response.text().catch(() => "");
      if (text) {
        try {
          parsedBody = JSON.parse(text);
        } catch {
          if (response.ok) {
            throw new ProofLedgerApiError({
              status: response.status,
              kind: "upstream_error",
              detail:
                `Expected JSON from ProofLedger backend at ${url}, but received ` +
                `'${contentType || "non-JSON"}'. Verify VITE_API_BASE_URL points to the FastAPI backend.`,
              endpoint,
            });
          }
          parsedBody = { detail: text };
        }
      } else if (response.ok) {
        throw new ProofLedgerApiError({
          status: response.status,
          kind: "upstream_error",
          detail: `Expected JSON from ProofLedger backend at ${url}, but received an empty non-JSON response.`,
          endpoint,
        });
      }
    }

    if (!response.ok) {
      throw new ProofLedgerApiError({
        status: response.status,
        kind: classifyStatus(response.status),
        detail: extractErrorDetail(
          parsedBody,
          `Backend request failed with HTTP ${response.status} ${response.statusText}`.trim(),
        ),
        endpoint,
      });
    }

    return parsedBody as T;
  }

  return {
    checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
      return requestJson<HealthResponse>("/health", {
        method: "GET",
        signal,
      });
    },

    extractDocument(file: File, signal?: AbortSignal): Promise<DocumentExtractionResponse> {
      const formData = new FormData();
      formData.append("file", file, file.name);
      const transactionPath = apiSessionContext.transactionId
        ? `/transactions/${encodeURIComponent(apiSessionContext.transactionId)}/documents/extract`
        : "/documents/extract";
      return requestJson<DocumentExtractionResponse>(
        transactionPath,
        {
          method: "POST",
          body: formData,
          signal,
        },
        extractTimeoutMs,
      );
    },

    matchDocuments(
      bundles: DocumentExtractionResponse[],
      signal?: AbortSignal,
    ): Promise<MatchingResponse> {
      if (bundles.length === 0) {
        return Promise.reject(
          new ProofLedgerApiError({
            status: 400,
            kind: "bad_request",
            detail: "At least one extracted document bundle is required to run matching.",
            endpoint: "/documents/match",
          }),
        );
      }
      const payload =
        bundles.length === 1
          ? { extraction: bundles[0] }
          : { extractions: bundles };

      const endpoint = apiSessionContext.transactionId
        ? `/transactions/${encodeURIComponent(apiSessionContext.transactionId)}/match`
        : "/documents/match";
      return requestJson<MatchingResponse>(endpoint, {
        method: "POST",
        ...(apiSessionContext.transactionId
          ? {}
          : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }),
        signal,
      });
    },

    buildEvidenceGraph(
      matching: MatchingResponse,
      signal?: AbortSignal,
    ): Promise<TransactionEvidenceGraph> {
      if (apiSessionContext.transactionId) {
        const transactionId = apiSessionContext.transactionId;
        return requestJson<{
          evidence_graph: TransactionEvidenceGraph;
          reconciliation_report: ReconciliationReport;
        }>(`/transactions/${encodeURIComponent(transactionId)}/reconcile`, {
          method: "POST",
        }).then((result) => {
          persistedReports.set(transactionId, result);
          return result.evidence_graph;
        });
      }
      return requestJson<TransactionEvidenceGraph>("/documents/evidence-graph", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(matching),
        signal,
      });
    },

    reconcileEvidenceGraph(
      graph: TransactionEvidenceGraph,
      signal?: AbortSignal,
    ): Promise<ReconciliationReport> {
      if (apiSessionContext.transactionId) {
        const transactionId = apiSessionContext.transactionId;
        const persisted = persistedReports.get(transactionId);
        if (persisted) {
          return Promise.resolve(persisted.reconciliation_report);
        }
        return requestJson<{
          evidence_graph: TransactionEvidenceGraph;
          reconciliation_report: ReconciliationReport;
        }>(`/transactions/${encodeURIComponent(transactionId)}/reconcile`, {
          method: "POST",
        }).then((result) => {
          persistedReports.set(transactionId, result);
          return result.reconciliation_report;
        });
      }
      return requestJson<ReconciliationReport>("/documents/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(graph),
        signal,
      });
    },

    getReviewQueue(
      request: ReviewQueueRequest,
      signal?: AbortSignal,
    ): Promise<ReviewQueueResponse> {
      if (apiSessionContext.transactionId) {
        return requestJson<ReviewQueueResponse>(
          `/transactions/${encodeURIComponent(apiSessionContext.transactionId)}/review-queue`,
          { method: "GET" },
        );
      }
      return requestJson<ReviewQueueResponse>("/documents/review/queue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
        signal,
      });
    },

    submitReviewDecision(
      request: ReviewDecisionRequest,
      signal?: AbortSignal,
    ): Promise<ReviewDecisionResponse> {
      if (apiSessionContext.transactionId) {
        return requestJson<ReviewDecisionResponse>(
          `/transactions/${encodeURIComponent(apiSessionContext.transactionId)}/review-decisions`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              decision: request.decision,
              expected_state_fingerprint: request.expected_state_fingerprint,
              expected_matching_fingerprint: request.expected_matching_fingerprint,
            }),
          },
        );
      }
      return requestJson<ReviewDecisionResponse>("/documents/review/decide", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
        signal,
      });
    },

    listOrganisations(): Promise<OrganisationSummary[]> {
      return requestJson<OrganisationSummary[]>("/organisations", { method: "GET" });
    },

    createOrganisation(input: { name: string; gstin?: string }): Promise<OrganisationSummary> {
      return requestJson<OrganisationSummary>("/organisations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    createTransaction(input: {
      title: string;
      source_mode?: "live_upload" | "demo_fixture";
    }): Promise<TransactionSummary> {
      const idempotencyKey = globalThis.crypto?.randomUUID?.() ?? `txn-${Date.now()}-${Math.random()}`;
      return requestJson<TransactionSummary>("/transactions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(input),
      });
    },

    listTransactions(): Promise<TransactionSummary[]> {
      return requestJson<TransactionSummary[]>("/transactions", { method: "GET" });
    },

    getTransaction(transactionId: string): Promise<PersistentTransaction> {
      return requestJson<PersistentTransaction>(
        `/transactions/${encodeURIComponent(transactionId)}`,
        { method: "GET" },
      );
    },

    getDocumentSignedUrl(documentId: string): Promise<{ url: string; expires_in_seconds: number }> {
      return requestJson<{ url: string; expires_in_seconds: number }>(
        `/documents/${encodeURIComponent(documentId)}/signed-url`,
        { method: "GET" },
      );
    },

    saveDemoFixture(extraction: DocumentExtractionResponse): Promise<void> {
      if (!apiSessionContext.transactionId) {
        return Promise.reject(new Error("A transaction must be selected before saving a demo fixture."));
      }
      return requestJson<void>(
        `/transactions/${encodeURIComponent(apiSessionContext.transactionId)}/demo-fixture`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(extraction),
        },
      );
    },

    listAuditEvents(): Promise<{
      id: string;
      actor_user_id: string;
      organisation_id: string;
      action: string;
      resource: Record<string, unknown>;
      timestamp: string;
      metadata: Record<string, unknown>;
    }[]> {
      return requestJson("/audit-events?limit=100", { method: "GET" });
    },
  };
}

export const defaultApiClient = createProofLedgerApiClient();
