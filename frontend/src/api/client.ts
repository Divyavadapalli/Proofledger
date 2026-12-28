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
}

export function createProofLedgerApiClient(
  options: ProofLedgerApiClientOptions = {},
): ProofLedgerApiClient {
  const baseUrl = (
    options.baseUrl ??
    (import.meta.env?.VITE_API_BASE_URL as string | undefined) ??
    DEFAULT_API_BASE_URL
  ).replace(/\/+$/, "");
  const fetchFn = options.fetchImpl ?? globalThis.fetch.bind(globalThis);

  async function requestJson<T>(
    endpoint: string,
    init: RequestInit,
  ): Promise<T> {
    const url = `${baseUrl}${endpoint}`;
    let response: Response;
    try {
      response = await fetchFn(url, init);
    } catch (error) {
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
    }

    const contentType = response.headers.get("content-type") ?? "";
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
          parsedBody = { detail: text };
        }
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
      return requestJson<DocumentExtractionResponse>("/documents/extract", {
        method: "POST",
        body: formData,
        signal,
      });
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

      return requestJson<MatchingResponse>("/documents/match", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      });
    },

    buildEvidenceGraph(
      matching: MatchingResponse,
      signal?: AbortSignal,
    ): Promise<TransactionEvidenceGraph> {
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
      return requestJson<ReviewDecisionResponse>("/documents/review/decide", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
        signal,
      });
    },
  };
}

export const defaultApiClient = createProofLedgerApiClient();
