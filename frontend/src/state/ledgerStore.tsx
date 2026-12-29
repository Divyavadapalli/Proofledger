/**
 * Client session state store for ProofLedger Frontend MVP (Stage 1).
 *
 * Architectural guarantees:
 * 1. Backend is the single source of truth — zero client-side matching, discrepancy,
 *    evidence availability, or reconciliation calculations.
 * 2. Partial PDF extraction failures preserve succeeded extractions and allow
 *    retrying individual failed files or proceeding with succeeded bundles.
 * 3. Preserves original ``baseMatchingResponse`` separately from
 *    ``updatedMatchingResponse``; every review queue/decision call replays
 *    ``baseMatchingResponse`` + ``decisionHistory`` with state fingerprints.
 * 4. Clearly distinguishes ``live_upload`` from ``demo_fixture`` mode; demo mode
 *    executes the captured v2.0 extraction fixture through the real backend.
 * 5. Tracks stateless session state and warns before unload when session data exists.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  defaultApiClient,
  hasPersistentApiContext,
  ProofLedgerApiError,
  setApiTransactionId,
  type ProofLedgerApiClient,
  type PersistentTransaction,
  type TransactionSummary,
} from "../api/client";
import {
  SYNTHETIC_CASE_2_FIXTURE,
  type DemoFixtureDescriptor,
} from "../fixtures/syntheticCase2";
import type {
  DocumentExtractionResponse,
  HealthResponse,
  MatchingResponse,
  ProvenanceRef,
  ReconciliationReport,
  ReviewDecisionInput,
  ReviewDecisionRecord,
  ReviewQueueResponse,
  TransactionEvidenceGraph,
} from "../types/contracts";

export const STATELESS_SESSION_NOTICE =
  "Stateless v1.0 session: no database is connected yet. Refreshing or closing this browser tab will clear uploaded documents and review decision history.";

export type DataSourceMode = "live_upload" | "demo_fixture" | null;
export type BackendHealthStatus = "checking" | "online" | "offline";

export type PipelineStage =
  | "idle"
  | "extracting"
  | "partial_extraction_failure"
  | "matching"
  | "building_graph"
  | "reconciling"
  | "loading_review_queue"
  | "ready"
  | "error";

export type FileExtractionStatus = "pending" | "extracting" | "succeeded" | "failed";

export interface UploadedPdfItem {
  fileId: string;
  file: File;
  filename: string;
  sizeBytes: number;
  objectUrl: string | null;
  status: FileExtractionStatus;
  extraction: DocumentExtractionResponse | null;
  error: string | null;
  errorStatus: number | null;
  attemptCount: number;
}

export interface ProvenanceInspectionTarget {
  documentId: string;
  provenance?: ProvenanceRef | null;
  title?: string;
}

export interface LedgerState {
  isStatelessSession: boolean;
  statelessNotice: string;
  transactionId: string | null;
  savedTransactions: TransactionSummary[];
  isLoadingSavedTransactions: boolean;
  transactionRestoreError: string | null;
  documentIdsByFilename: Record<string, string>;
  auditEvents: {
    id: string;
    actor_user_id: string;
    organisation_id: string;
    action: string;
    resource: Record<string, unknown>;
    timestamp: string;
    metadata: Record<string, unknown>;
  }[];
  isLoadingAuditEvents: boolean;
  auditError: string | null;
  backendHealthStatus: BackendHealthStatus;
  backendHealth: HealthResponse | null;
  backendHealthError: string | null;

  dataSourceMode: DataSourceMode;
  activeFixtureLabel: string | null;

  pipelineStage: PipelineStage;
  pipelineError: string | null;
  pipelineErrorStatus: number | null;

  uploadedFiles: UploadedPdfItem[];
  extractionBundles: DocumentExtractionResponse[];

  /** Immutable original automatic matching result returned by POST /documents/match. */
  baseMatchingResponse: MatchingResponse | null;
  /** Latest matching snapshot after human review decisions (equals base before decisions). */
  updatedMatchingResponse: MatchingResponse | null;

  evidenceGraph: TransactionEvidenceGraph | null;
  reconciliationReport: ReconciliationReport | null;
  reviewQueue: ReviewQueueResponse | null;
  decisionHistory: ReviewDecisionRecord[];

  matchingStateFingerprint: string | null;
  reviewStateFingerprint: string | null;

  isSubmittingDecision: boolean;
  reviewError: string | null;
  reviewErrorStatus: number | null;
  reviewErrorIsStale: boolean;

  inspectedProvenance: ProvenanceInspectionTarget | null;
}

export interface LedgerContextValue extends LedgerState {
  hasUnsavedSessionData: boolean;
  hasUnsavedReviewHistory: boolean;
  checkBackendHealth: () => Promise<HealthResponse | null>;
  uploadAndExtractFiles: (files: File[]) => Promise<void>;
  retryFailedFile: (fileId: string, autoRunPipelineIfAllSucceeded?: boolean) => Promise<void>;
  runPipelineWithSucceededExtractions: () => Promise<void>;
  loadDemoFixture: (fixture?: DemoFixtureDescriptor) => Promise<void>;
  submitReviewDecision: (decision: ReviewDecisionInput) => Promise<boolean>;
  reloadReviewQueue: () => Promise<void>;
  refreshSavedTransactions: () => Promise<void>;
  refreshAuditEvents: () => Promise<void>;
  restoreTransaction: (transactionId: string) => Promise<void>;
  inspectProvenance: (target: ProvenanceInspectionTarget | null) => void;
  getPdfObjectUrlForFilename: (filename: string) => string | null;
  getPersistentPdfUrlForFilename: (filename: string) => Promise<string | null>;
  clearReviewError: () => void;
  resetSession: () => void;
}

function createInitialState(): LedgerState {
  const isStatelessSession = !hasPersistentApiContext();
  return {
    isStatelessSession,
    statelessNotice: isStatelessSession
      ? STATELESS_SESSION_NOTICE
      : "Organisation data is saved securely and can be reopened from transaction history.",
    transactionId: null,
    savedTransactions: [],
    isLoadingSavedTransactions: false,
    transactionRestoreError: null,
    documentIdsByFilename: {},
    auditEvents: [],
    isLoadingAuditEvents: false,
    auditError: null,
    backendHealthStatus: "checking",
    backendHealth: null,
    backendHealthError: null,

    dataSourceMode: null,
    activeFixtureLabel: null,

    pipelineStage: "idle",
    pipelineError: null,
    pipelineErrorStatus: null,

    uploadedFiles: [],
    extractionBundles: [],

    baseMatchingResponse: null,
    updatedMatchingResponse: null,

    evidenceGraph: null,
    reconciliationReport: null,
    reviewQueue: null,
    decisionHistory: [],

    matchingStateFingerprint: null,
    reviewStateFingerprint: null,

    isSubmittingDecision: false,
    reviewError: null,
    reviewErrorStatus: null,
    reviewErrorIsStale: false,

    inspectedProvenance: null,
  };
}

function formatError(error: unknown): { message: string; status: number | null; isStale: boolean } {
  if (error instanceof ProofLedgerApiError) {
    return {
      message: error.detail,
      status: error.status,
      isStale: error.isStaleState,
    };
  }
  if (error instanceof Error) {
    return { message: error.message, status: null, isStale: false };
  }
  return { message: "An unexpected error occurred.", status: null, isStale: false };
}

function safeCreateObjectUrl(file: File): string | null {
  if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    try {
      return URL.createObjectURL(file);
    } catch {
      return null;
    }
  }
  return null;
}

function safeRevokeObjectUrl(url: string | null): void {
  if (url && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
    try {
      URL.revokeObjectURL(url);
    } catch {
      // Ignore cleanup errors in non-browser test environments
    }
  }
}

const LedgerContext = createContext<LedgerContextValue | null>(null);

export interface LedgerProviderProps {
  apiClient?: ProofLedgerApiClient;
  autoCheckHealth?: boolean;
  children: ReactNode;
}

export function LedgerProvider({
  apiClient = defaultApiClient,
  autoCheckHealth = true,
  children,
}: LedgerProviderProps) {
  const [state, setState] = useState<LedgerState>(createInitialState);
  const stateRef = useRef<LedgerState>(state);
  stateRef.current = state;
  const fileCounterRef = useRef(0);

  const revokeAllFileUrls = useCallback((items: UploadedPdfItem[]) => {
    for (const item of items) {
      safeRevokeObjectUrl(item.objectUrl);
    }
  }, []);

  useEffect(() => {
    return () => {
      revokeAllFileUrls(stateRef.current.uploadedFiles);
    };
  }, [revokeAllFileUrls]);

  // Warn user before refreshing/closing tab when stateless session data or review history exists
  const hasUnsavedReviewHistory = state.decisionHistory.length > 0;
  const hasUnsavedSessionData =
    state.uploadedFiles.length > 0 ||
    state.baseMatchingResponse !== null ||
    state.decisionHistory.length > 0;

  useEffect(() => {
    if (!state.isStatelessSession || !hasUnsavedSessionData || typeof window === "undefined") {
      return;
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = STATELESS_SESSION_NOTICE;
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [hasUnsavedSessionData, state.isStatelessSession]);

  const checkBackendHealth = useCallback(async (): Promise<HealthResponse | null> => {
    setState((prev) => ({
      ...prev,
      backendHealthStatus: "checking",
      backendHealthError: null,
    }));
    try {
      const health = await apiClient.checkHealth();
      setState((prev) => ({
        ...prev,
        backendHealthStatus: "online",
        backendHealth: health,
        backendHealthError: null,
      }));
      return health;
    } catch (error) {
      const { message } = formatError(error);
      setState((prev) => ({
        ...prev,
        backendHealthStatus: "offline",
        backendHealth: null,
        backendHealthError: message,
      }));
      return null;
    }
  }, [apiClient]);

  useEffect(() => {
    if (autoCheckHealth) {
      void checkBackendHealth();
    }
  }, [autoCheckHealth, checkBackendHealth]);

  const runDeterministicPipeline = useCallback(
    async (
      bundles: DocumentExtractionResponse[],
      mode: Exclude<DataSourceMode, null>,
      fixtureLabel: string | null,
    ) => {
      if (bundles.length === 0) {
        setState((prev) => ({
          ...prev,
          pipelineStage: "error",
          pipelineError: "No successful extraction bundles available to run reconciliation.",
          pipelineErrorStatus: 400,
        }));
        return;
      }

      setState((prev) => ({
        ...prev,
        dataSourceMode: mode,
        activeFixtureLabel: fixtureLabel,
        extractionBundles: bundles,
        pipelineStage: "matching",
        pipelineError: null,
        pipelineErrorStatus: null,
        baseMatchingResponse: null,
        updatedMatchingResponse: null,
        evidenceGraph: null,
        reconciliationReport: null,
        reviewQueue: null,
        decisionHistory: [],
        matchingStateFingerprint: null,
        reviewStateFingerprint: null,
        reviewError: null,
        reviewErrorStatus: null,
        reviewErrorIsStale: false,
      }));

      try {
        const baseMatching = await apiClient.matchDocuments(bundles);
        setState((prev) => ({
          ...prev,
          baseMatchingResponse: baseMatching,
          updatedMatchingResponse: baseMatching,
          pipelineStage: "building_graph",
        }));

        const graph = await apiClient.buildEvidenceGraph(baseMatching);
        setState((prev) => ({
          ...prev,
          evidenceGraph: graph,
          pipelineStage: "reconciling",
        }));

        const report = await apiClient.reconcileEvidenceGraph(graph);
        setState((prev) => ({
          ...prev,
          reconciliationReport: report,
          pipelineStage: "loading_review_queue",
        }));

        const queue = await apiClient.getReviewQueue({
          matching_response: baseMatching,
          existing_decisions: [],
        });

        setState((prev) => ({
          ...prev,
          reviewQueue: queue,
          decisionHistory: queue.decision_history,
          matchingStateFingerprint: queue.matching_state_fingerprint,
          reviewStateFingerprint: queue.review_state_fingerprint,
          pipelineStage: "ready",
          pipelineError: null,
          pipelineErrorStatus: null,
        }));
      } catch (error) {
        const { message, status } = formatError(error);
        setState((prev) => ({
          ...prev,
          pipelineStage: "error",
          pipelineError: message,
          pipelineErrorStatus: status,
        }));
      }
    },
    [apiClient],
  );

  const uploadAndExtractFiles = useCallback(
    async (files: File[]) => {
      if (files.length === 0) {
        return;
      }

      setApiTransactionId(null);
      let transactionId: string | null = null;
      if (hasPersistentApiContext()) {
        if (!apiClient.createTransaction) {
          setState((prev) => ({
            ...prev,
            pipelineStage: "error",
            pipelineError: "Persistent transaction creation is unavailable in this API client.",
            pipelineErrorStatus: null,
          }));
          return;
        }
        try {
          const transaction = await apiClient.createTransaction({
            title: files.length === 1 ? files[0]!.name : `${files.length} uploaded documents`,
            source_mode: "live_upload",
          });
          transactionId = transaction.id;
          setApiTransactionId(transaction.id);
        } catch (error) {
          const { message, status } = formatError(error);
          setState((prev) => ({
            ...prev,
            pipelineStage: "error",
            pipelineError: message,
            pipelineErrorStatus: status,
          }));
          return;
        }
      }

      revokeAllFileUrls(stateRef.current.uploadedFiles);

      const initialItems: UploadedPdfItem[] = files.map((file) => {
        fileCounterRef.current += 1;
        return {
          fileId: `upload_${fileCounterRef.current}`,
          file,
          filename: file.name,
          sizeBytes: file.size,
          objectUrl: safeCreateObjectUrl(file),
          status: "pending",
          extraction: null,
          error: null,
          errorStatus: null,
          attemptCount: 0,
        };
      });

      setState((prev) => ({
        ...prev,
        isStatelessSession: !transactionId,
        statelessNotice: transactionId
          ? "Organisation data is saved securely and can be reopened from transaction history."
          : STATELESS_SESSION_NOTICE,
        transactionId,
        documentIdsByFilename: {},
        savedTransactions: transactionId
          ? [
              {
                id: transactionId,
                title: files.length === 1 ? files[0]!.name : `${files.length} uploaded documents`,
                source_mode: "live_upload",
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
              ...prev.savedTransactions.filter((item) => item.id !== transactionId),
            ]
          : prev.savedTransactions,
        dataSourceMode: "live_upload",
        activeFixtureLabel: null,
        uploadedFiles: initialItems,
        extractionBundles: [],
        pipelineStage: "extracting",
        pipelineError: null,
        pipelineErrorStatus: null,
        baseMatchingResponse: null,
        updatedMatchingResponse: null,
        evidenceGraph: null,
        reconciliationReport: null,
        reviewQueue: null,
        decisionHistory: [],
        matchingStateFingerprint: null,
        reviewStateFingerprint: null,
        reviewError: null,
        reviewErrorStatus: null,
        reviewErrorIsStale: false,
        inspectedProvenance: null,
      }));

      const workingItems = [...initialItems];

      for (let idx = 0; idx < workingItems.length; idx += 1) {
        const current = workingItems[idx];
        if (!current) continue;

        workingItems[idx] = {
          ...current,
          status: "extracting",
          error: null,
          errorStatus: null,
          attemptCount: current.attemptCount + 1,
        };
        setState((prev) => ({
          ...prev,
          uploadedFiles: [...workingItems],
        }));

        try {
          const extracted = await apiClient.extractDocument(current.file);
          workingItems[idx] = {
            ...workingItems[idx]!,
            status: "succeeded",
            extraction: extracted,
            error: null,
            errorStatus: null,
          };
        } catch (error) {
          const { message, status } = formatError(error);
          workingItems[idx] = {
            ...workingItems[idx]!,
            status: "failed",
            extraction: null,
            error: message,
            errorStatus: status,
          };
        }

        const succeededSoFar = workingItems
          .filter((item) => item.status === "succeeded" && item.extraction !== null)
          .map((item) => item.extraction!);

        setState((prev) => ({
          ...prev,
          uploadedFiles: [...workingItems],
          extractionBundles: succeededSoFar,
        }));
      }

      const succeededBundles = workingItems
        .filter((item) => item.status === "succeeded" && item.extraction !== null)
        .map((item) => item.extraction!);
      const failedCount = workingItems.filter((item) => item.status === "failed").length;

      if (failedCount === 0 && succeededBundles.length > 0) {
        await runDeterministicPipeline(succeededBundles, "live_upload", null);
      } else if (succeededBundles.length > 0 && failedCount > 0) {
        setState((prev) => ({
          ...prev,
          pipelineStage: "partial_extraction_failure",
          pipelineError: `${failedCount} PDF file(s) failed extraction. ${succeededBundles.length} succeeded and were preserved. Retry failed files or continue with succeeded extractions.`,
          pipelineErrorStatus: null,
        }));
      } else {
        const firstErr = workingItems.find((i) => i.error)?.error ?? "All PDF extractions failed.";
        const firstStatus = workingItems.find((i) => i.errorStatus !== null)?.errorStatus ?? null;
        setState((prev) => ({
          ...prev,
          pipelineStage: "error",
          pipelineError: firstErr,
          pipelineErrorStatus: firstStatus,
        }));
      }
    },
    [apiClient, revokeAllFileUrls, runDeterministicPipeline],
  );

  const retryFailedFile = useCallback(
    async (fileId: string, autoRunPipelineIfAllSucceeded = true) => {
      const snapshot = stateRef.current.uploadedFiles;
      const targetIndex = snapshot.findIndex((item) => item.fileId === fileId);
      if (targetIndex === -1) {
        return;
      }
      const target = snapshot[targetIndex]!;
      if (target.status !== "failed") {
        return;
      }

      const workingItems = [...snapshot];
      workingItems[targetIndex] = {
        ...target,
        status: "extracting",
        error: null,
        errorStatus: null,
        attemptCount: target.attemptCount + 1,
      };
      setState((prev) => ({
        ...prev,
        pipelineStage: "extracting",
        pipelineError: null,
        pipelineErrorStatus: null,
        uploadedFiles: [...workingItems],
      }));

      try {
        const extracted = await apiClient.extractDocument(target.file);
        workingItems[targetIndex] = {
          ...workingItems[targetIndex]!,
          status: "succeeded",
          extraction: extracted,
          error: null,
          errorStatus: null,
        };
      } catch (error) {
        const { message, status } = formatError(error);
        workingItems[targetIndex] = {
          ...workingItems[targetIndex]!,
          status: "failed",
          extraction: null,
          error: message,
          errorStatus: status,
        };
      }

      const succeededBundles = workingItems
        .filter((item) => item.status === "succeeded" && item.extraction !== null)
        .map((item) => item.extraction!);
      const failedCount = workingItems.filter((item) => item.status === "failed").length;

      setState((prev) => ({
        ...prev,
        uploadedFiles: [...workingItems],
        extractionBundles: succeededBundles,
      }));

      if (failedCount === 0 && succeededBundles.length > 0) {
        if (autoRunPipelineIfAllSucceeded) {
          await runDeterministicPipeline(succeededBundles, "live_upload", null);
        } else {
          setState((prev) => ({
            ...prev,
            pipelineStage: "idle",
            pipelineError: null,
            pipelineErrorStatus: null,
          }));
        }
      } else if (succeededBundles.length > 0 && failedCount > 0) {
        setState((prev) => ({
          ...prev,
          pipelineStage: "partial_extraction_failure",
          pipelineError: `${failedCount} PDF file(s) still failing extraction. ${succeededBundles.length} succeeded and remain preserved.`,
          pipelineErrorStatus: null,
        }));
      } else {
        const firstErr = workingItems.find((i) => i.error)?.error ?? "PDF extraction failed.";
        const firstStatus = workingItems.find((i) => i.errorStatus !== null)?.errorStatus ?? null;
        setState((prev) => ({
          ...prev,
          pipelineStage: "error",
          pipelineError: firstErr,
          pipelineErrorStatus: firstStatus,
        }));
      }
    },
    [apiClient, runDeterministicPipeline],
  );

  const runPipelineWithSucceededExtractions = useCallback(async () => {
    const succeededBundles = stateRef.current.uploadedFiles
      .filter((item) => item.status === "succeeded" && item.extraction !== null)
      .map((item) => item.extraction!);
    if (succeededBundles.length === 0) {
      succeededBundles.push(...stateRef.current.extractionBundles);
    }
    if (succeededBundles.length === 0) {
      return;
    }
    await runDeterministicPipeline(succeededBundles, "live_upload", null);
  }, [runDeterministicPipeline]);

  const loadDemoFixture = useCallback(
    async (fixture: DemoFixtureDescriptor = SYNTHETIC_CASE_2_FIXTURE) => {
      revokeAllFileUrls(stateRef.current.uploadedFiles);
      setApiTransactionId(null);
      let transactionId: string | null = null;
      if (hasPersistentApiContext()) {
        if (!apiClient.createTransaction || !apiClient.saveDemoFixture) {
          setState((prev) => ({
            ...prev,
            pipelineStage: "error",
            pipelineError: "Persistent demo fixture support is unavailable in this API client.",
            pipelineErrorStatus: null,
          }));
          return;
        }
        try {
          const transaction = await apiClient.createTransaction({
            title: fixture.label,
            source_mode: "demo_fixture",
          });
          transactionId = transaction.id;
          setApiTransactionId(transaction.id);
          await apiClient.saveDemoFixture(fixture.extraction);
        } catch (error) {
          const { message, status } = formatError(error);
          setState((prev) => ({
            ...prev,
            pipelineStage: "error",
            pipelineError: message,
            pipelineErrorStatus: status,
          }));
          return;
        }
      }
      setState((prev) => ({
        ...prev,
        isStatelessSession: !transactionId,
        statelessNotice: transactionId
          ? "Synthetic fixture results are saved in this organisation workspace."
          : STATELESS_SESSION_NOTICE,
        transactionId,
        savedTransactions: transactionId
          ? [
              {
                id: transactionId,
                title: fixture.label,
                source_mode: "demo_fixture",
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
              ...prev.savedTransactions.filter((item) => item.id !== transactionId),
            ]
          : prev.savedTransactions,
        uploadedFiles: [],
        inspectedProvenance: null,
      }));
      await runDeterministicPipeline([fixture.extraction], "demo_fixture", fixture.label);
    },
    [apiClient, revokeAllFileUrls, runDeterministicPipeline],
  );

  const refreshSavedTransactions = useCallback(async () => {
    if (!apiClient.listTransactions || !hasPersistentApiContext()) return;
    setState((prev) => ({ ...prev, isLoadingSavedTransactions: true, transactionRestoreError: null }));
    try {
      const savedTransactions = await apiClient.listTransactions();
      setState((prev) => ({ ...prev, savedTransactions, isLoadingSavedTransactions: false }));
    } catch (error) {
      const { message } = formatError(error);
      setState((prev) => ({
        ...prev,
        isLoadingSavedTransactions: false,
        transactionRestoreError: message,
      }));
    }
  }, [apiClient]);

  const refreshAuditEvents = useCallback(async () => {
    if (!apiClient.listAuditEvents || !hasPersistentApiContext()) return;
    setState((prev) => ({ ...prev, isLoadingAuditEvents: true, auditError: null }));
    try {
      const auditEvents = await apiClient.listAuditEvents();
      setState((prev) => ({ ...prev, auditEvents, isLoadingAuditEvents: false }));
    } catch (error) {
      const { message } = formatError(error);
      setState((prev) => ({ ...prev, isLoadingAuditEvents: false, auditError: message }));
    }
  }, [apiClient]);

  const restoreTransaction = useCallback(
    async (transactionId: string) => {
      if (!apiClient.getTransaction) return;
      setApiTransactionId(transactionId);
      setState((prev) => ({
        ...prev,
        transactionId,
        transactionRestoreError: null,
        pipelineStage: "loading_review_queue",
      }));
      try {
        const transaction: PersistentTransaction = await apiClient.getTransaction(transactionId);
        let queue: ReviewQueueResponse | null = null;
        if (transaction.base_matching) {
          queue = await apiClient.getReviewQueue({
            matching_response: transaction.base_matching,
            existing_decisions: transaction.decision_history,
          });
        }
        setState((prev) => ({
          ...prev,
          isStatelessSession: false,
          statelessNotice: "Organisation data is saved securely and can be reopened from transaction history.",
          transactionId,
          documentIdsByFilename: Object.fromEntries(
            transaction.documents.map((document) => [document.filename, document.id]),
          ),
          extractionBundles: transaction.extractions,
          baseMatchingResponse: transaction.base_matching,
          updatedMatchingResponse: transaction.matching,
          evidenceGraph: transaction.evidence_graph,
          reconciliationReport: transaction.reconciliation_report,
          reviewQueue: queue,
          decisionHistory: queue?.decision_history ?? transaction.decision_history,
          matchingStateFingerprint: queue?.matching_state_fingerprint ?? null,
          reviewStateFingerprint: queue?.review_state_fingerprint ?? null,
          uploadedFiles: [],
          dataSourceMode: transaction.source_mode,
          activeFixtureLabel: transaction.source_mode === "demo_fixture" ? transaction.title : null,
          pipelineStage: transaction.base_matching ? "ready" : "idle",
          pipelineError: null,
          pipelineErrorStatus: null,
          inspectedProvenance: null,
          transactionRestoreError: null,
        }));
      } catch (error) {
        const { message } = formatError(error);
        setState((prev) => ({
          ...prev,
          pipelineStage: "error",
          transactionRestoreError: message,
        }));
      }
    },
    [apiClient],
  );

  const submitReviewDecision = useCallback(
    async (decision: ReviewDecisionInput): Promise<boolean> => {
      const current = stateRef.current;
      if (!current.baseMatchingResponse) {
        setState((prev) => ({
          ...prev,
          reviewError: "No base matching result loaded to apply a review decision.",
          reviewErrorStatus: 400,
          reviewErrorIsStale: false,
        }));
        return false;
      }

      setState((prev) => ({
        ...prev,
        isSubmittingDecision: true,
        reviewError: null,
        reviewErrorStatus: null,
        reviewErrorIsStale: false,
      }));

      try {
        // Always replay against the immutable original baseMatchingResponse + existing decisionHistory
        const response = await apiClient.submitReviewDecision({
          matching_response: current.baseMatchingResponse,
          existing_decisions: current.decisionHistory,
          decision,
          expected_state_fingerprint: current.reviewStateFingerprint,
          expected_matching_fingerprint: current.matchingStateFingerprint,
        });

        setState((prev) => ({
          ...prev,
          isSubmittingDecision: false,
          reviewError: null,
          reviewErrorStatus: null,
          reviewErrorIsStale: false,
          // Keep baseMatchingResponse untouched; store post-review snapshot separately
          updatedMatchingResponse: response.updated_matching,
          evidenceGraph: response.evidence_graph,
          reconciliationReport: response.reconciliation_report,
          reviewQueue: response.review_queue,
          decisionHistory: response.decision_history,
          matchingStateFingerprint: response.matching_state_fingerprint,
          reviewStateFingerprint: response.review_state_fingerprint,
        }));
        return true;
      } catch (error) {
        const { message, status, isStale } = formatError(error);
        setState((prev) => ({
          ...prev,
          isSubmittingDecision: false,
          reviewError: message,
          reviewErrorStatus: status,
          reviewErrorIsStale: isStale,
        }));
        return false;
      }
    },
    [apiClient],
  );

  const reloadReviewQueue = useCallback(async () => {
    const current = stateRef.current;
    if (!current.baseMatchingResponse) {
      return;
    }

    setState((prev) => ({
      ...prev,
      isSubmittingDecision: true,
      reviewError: null,
      reviewErrorStatus: null,
      reviewErrorIsStale: false,
    }));

    try {
      const queue = await apiClient.getReviewQueue({
        matching_response: current.baseMatchingResponse,
        existing_decisions: current.decisionHistory,
      });
      setState((prev) => ({
        ...prev,
        isSubmittingDecision: false,
        reviewQueue: queue,
        decisionHistory: queue.decision_history,
        matchingStateFingerprint: queue.matching_state_fingerprint,
        reviewStateFingerprint: queue.review_state_fingerprint,
        reviewError: null,
        reviewErrorStatus: null,
        reviewErrorIsStale: false,
      }));
    } catch (error) {
      const { message, status, isStale } = formatError(error);
      setState((prev) => ({
        ...prev,
        isSubmittingDecision: false,
        reviewError: message,
        reviewErrorStatus: status,
        reviewErrorIsStale: isStale,
      }));
    }
  }, [apiClient]);

  const inspectProvenance = useCallback((target: ProvenanceInspectionTarget | null) => {
    setState((prev) => ({
      ...prev,
      inspectedProvenance: target,
    }));
  }, []);

  const getPdfObjectUrlForFilename = useCallback((filename: string): string | null => {
    const found = stateRef.current.uploadedFiles.find(
      (item) => item.filename === filename && item.objectUrl !== null,
    );
    return found?.objectUrl ?? null;
  }, []);

  const getPersistentPdfUrlForFilename = useCallback(async (filename: string): Promise<string | null> => {
    const documentId = stateRef.current.documentIdsByFilename[filename];
    if (!documentId || !apiClient.getDocumentSignedUrl) return null;
    const signed = await apiClient.getDocumentSignedUrl(documentId);
    return signed.url;
  }, [apiClient]);

  const clearReviewError = useCallback(() => {
    setState((prev) => ({
      ...prev,
      reviewError: null,
      reviewErrorStatus: null,
      reviewErrorIsStale: false,
    }));
  }, []);

  const resetSession = useCallback(() => {
    revokeAllFileUrls(stateRef.current.uploadedFiles);
    setApiTransactionId(null);
    setState((prev) => ({
      ...createInitialState(),
      backendHealthStatus: prev.backendHealthStatus,
      backendHealth: prev.backendHealth,
      backendHealthError: prev.backendHealthError,
    }));
  }, [revokeAllFileUrls]);

  const value = useMemo<LedgerContextValue>(
    () => ({
      ...state,
      hasUnsavedSessionData,
      hasUnsavedReviewHistory,
      checkBackendHealth,
      uploadAndExtractFiles,
      retryFailedFile,
      runPipelineWithSucceededExtractions,
      loadDemoFixture,
      submitReviewDecision,
      reloadReviewQueue,
      refreshSavedTransactions,
      refreshAuditEvents,
      restoreTransaction,
      inspectProvenance,
      getPdfObjectUrlForFilename,
      getPersistentPdfUrlForFilename,
      clearReviewError,
      resetSession,
    }),
    [
      state,
      hasUnsavedSessionData,
      hasUnsavedReviewHistory,
      checkBackendHealth,
      uploadAndExtractFiles,
      retryFailedFile,
      runPipelineWithSucceededExtractions,
      loadDemoFixture,
      submitReviewDecision,
      reloadReviewQueue,
      refreshSavedTransactions,
      refreshAuditEvents,
      restoreTransaction,
      inspectProvenance,
      getPdfObjectUrlForFilename,
      getPersistentPdfUrlForFilename,
      clearReviewError,
      resetSession,
    ],
  );

  return <LedgerContext.Provider value={value}>{children}</LedgerContext.Provider>;
}

export function useLedger(): LedgerContextValue {
  const ctx = useContext(LedgerContext);
  if (!ctx) {
    throw new Error("useLedger must be used within a LedgerProvider.");
  }
  return ctx;
}
