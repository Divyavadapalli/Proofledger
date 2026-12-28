/**
 * Screen 1 — Document Upload & Backend Processing Pipeline View.
 *
 * Supports:
 * - Multi-PDF drag-and-drop and accessible file picker (.pdf, <= 15 MB per file)
 * - Live stage-by-stage backend pipeline status
 * - Partial extraction failure preservation, individual file retry, and proceed-with-succeeded
 * - Visibly distinct Synthetic Case 2 Demo Fixture loader executing against live backend endpoints
 */

import { useRef, useState, type ChangeEvent, type DragEvent } from "react";

import { EpistemicBadge } from "../components/EpistemicBadge";
import { SYNTHETIC_CASE_2_FIXTURE } from "../fixtures/syntheticCase2";
import {
  useLedger,
  type FileExtractionStatus,
  type PipelineStage,
} from "../state/ledgerStore";

const MAX_FILE_BYTES = 15 * 1024 * 1024; // 15 MB matching backend config

const PIPELINE_STEPS: { id: PipelineStage; label: string; endpoint: string }[] = [
  { id: "extracting", label: "1. PDF Extraction", endpoint: "POST /documents/extract" },
  { id: "matching", label: "2. Normalisation & Matching", endpoint: "POST /documents/match" },
  { id: "building_graph", label: "3. Evidence Graph", endpoint: "POST /documents/evidence-graph" },
  { id: "reconciling", label: "4. Reconciliation", endpoint: "POST /documents/reconcile" },
  { id: "loading_review_queue", label: "5. Review Queue", endpoint: "POST /documents/review/queue" },
];

const STAGE_ORDER: Record<PipelineStage, number> = {
  idle: -1,
  extracting: 0,
  partial_extraction_failure: 0,
  matching: 1,
  building_graph: 2,
  reconciling: 3,
  loading_review_queue: 4,
  ready: 5,
  error: -1,
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function fileStatusLabel(status: FileExtractionStatus): string {
  switch (status) {
    case "pending":
      return "Pending";
    case "extracting":
      return "Extracting...";
    case "succeeded":
      return "Extracted";
    case "failed":
      return "Failed";
  }
}

export interface UploadPipelineViewProps {
  onOpenOverview: () => void;
}

export function UploadPipelineView({ onOpenOverview }: UploadPipelineViewProps) {
  const {
    backendHealthStatus,
    backendHealthError,
    dataSourceMode,
    pipelineStage,
    pipelineError,
    pipelineErrorStatus,
    uploadedFiles,
    evidenceGraph,
    uploadAndExtractFiles,
    retryFailedFile,
    runPipelineWithSucceededExtractions,
    loadDemoFixture,
  } = useLedger();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [clientValidationErrors, setClientValidationErrors] = useState<string[]>([]);

  const isBusy =
    pipelineStage === "extracting" ||
    pipelineStage === "matching" ||
    pipelineStage === "building_graph" ||
    pipelineStage === "reconciling" ||
    pipelineStage === "loading_review_queue";

  const isBackendOffline = backendHealthStatus === "offline";

  const handleSelectedFiles = (fileList: FileList | File[]) => {
    const incoming = Array.from(fileList);
    if (incoming.length === 0) return;

    const valid: File[] = [];
    const errors: string[] = [];

    for (const file of incoming) {
      const lower = file.name.toLowerCase();
      if (!lower.endsWith(".pdf")) {
        errors.push(`"${file.name}" rejected: only .pdf files are supported.`);
        continue;
      }
      if (file.size === 0) {
        errors.push(`"${file.name}" rejected: file is empty.`);
        continue;
      }
      if (file.size > MAX_FILE_BYTES) {
        errors.push(`"${file.name}" rejected: exceeds the 15 MB upload limit.`);
        continue;
      }
      valid.push(file);
    }

    setClientValidationErrors(errors);
    if (valid.length > 0) {
      void uploadAndExtractFiles(valid);
    }
  };

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    if (event.target.files) {
      handleSelectedFiles(event.target.files);
      event.target.value = "";
    }
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    if (isBusy || isBackendOffline) return;
    if (event.dataTransfer.files && event.dataTransfer.files.length > 0) {
      handleSelectedFiles(event.dataTransfer.files);
    }
  };

  const succeededCount = uploadedFiles.filter((f) => f.status === "succeeded").length;
  const failedCount = uploadedFiles.filter((f) => f.status === "failed").length;
  const activeStageIndex = STAGE_ORDER[pipelineStage];

  return (
    <div className="space-y-6">
      {/* Backend Offline Alert */}
      {isBackendOffline && (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          <p className="font-semibold">ProofLedger Backend Unreachable</p>
          <p className="mt-1 text-xs leading-relaxed">
            {backendHealthError ??
              "Start the FastAPI backend (uvicorn app.main:app --port 8000) and click Recheck. ProofLedger never substitutes fake offline analysis."}
          </p>
        </div>
      )}

      {/* Two-Column Ingestion Entry: Live PDF Upload vs. Demo Fixture */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Live PDF Upload Panel */}
        <section
          aria-label="Live PDF upload"
          className="rounded-xl border border-stone-200 bg-white p-6 shadow-xs lg:col-span-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Upload Financial Evidence PDFs
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">
                Upload one or more PDF files (POs, invoices, delivery challans, payment advices,
                correspondence). Files are processed in memory and never stored permanently.
              </p>
            </div>
            <EpistemicBadge state="live_upload" />
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              if (!isBusy && !isBackendOffline) setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={`mt-4 flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
              isDragging
                ? "border-slate-900 bg-stone-100"
                : "border-stone-300 bg-stone-50/70 hover:border-stone-400"
            }`}
          >
            <input
              ref={fileInputRef}
              id="proofledger-pdf-upload"
              type="file"
              accept=".pdf,application/pdf"
              multiple
              disabled={isBusy || isBackendOffline}
              onChange={handleInputChange}
              className="sr-only"
            />
            <p className="text-sm font-medium text-slate-800">
              Drag and drop PDF documents here, or select files from disk
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Supports multi-document PDFs · Max 15 MB per file · Up to 30 pages per PDF
            </p>
            <button
              type="button"
              disabled={isBusy || isBackendOffline}
              onClick={() => fileInputRef.current?.click()}
              className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
            >
              {isBusy && dataSourceMode === "live_upload"
                ? "Processing PDFs..."
                : "Select PDF Files"}
            </button>
          </div>

          {clientValidationErrors.length > 0 && (
            <div
              role="alert"
              className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800"
            >
              <p className="font-semibold">Some files were skipped before upload:</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {clientValidationErrors.map((msg, idx) => (
                  <li key={idx}>{msg}</li>
                ))}
              </ul>
            </div>
          )}
        </section>

        {/* Visibly Distinct Demo Fixture Card */}
        <section
          aria-label="Synthetic demo fixture mode"
          className="flex flex-col justify-between rounded-xl border border-sky-200 bg-sky-50/50 p-6 shadow-xs"
        >
          <div>
            <div className="flex items-center justify-between gap-2">
              <EpistemicBadge state="demo_fixture" label="Demo Fixture Mode" size="sm" />
              <span className="font-mono text-[11px] text-sky-800">Schema v2.0</span>
            </div>
            <h2 className="mt-3 text-sm font-semibold text-slate-900">
              {SYNTHETIC_CASE_2_FIXTURE.label}
            </h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-700">
              {SYNTHETIC_CASE_2_FIXTURE.description}
            </p>
            <p className="mt-2 rounded-md border border-sky-200 bg-white/80 px-2.5 py-2 text-[11px] text-sky-900">
              Uses actual captured extraction output and runs live through{" "}
              <span className="font-mono">/documents/match</span>,{" "}
              <span className="font-mono">/evidence-graph</span>,{" "}
              <span className="font-mono">/reconcile</span>, and{" "}
              <span className="font-mono">/review/queue</span>. No hardcoded reconciliation results.
            </p>
          </div>

          <button
            type="button"
            disabled={isBusy || isBackendOffline}
            onClick={() => void loadDemoFixture(SYNTHETIC_CASE_2_FIXTURE)}
            className="mt-4 w-full rounded-md border border-sky-700 bg-sky-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-800 disabled:cursor-not-allowed disabled:border-stone-300 disabled:bg-stone-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-800"
          >
            {isBusy && dataSourceMode === "demo_fixture"
              ? "Running Backend Pipeline..."
              : "Run Synthetic Case 2 Fixture"}
          </button>
        </section>
      </div>

      {/* Live Backend Pipeline Stage Tracker */}
      {pipelineStage !== "idle" && (
        <section
          aria-label="Backend processing pipeline status"
          className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Backend Processing Pipeline</h3>
              <p className="text-xs text-slate-500">
                {dataSourceMode === "demo_fixture"
                  ? "Demo Fixture mode: Step 1 uses captured v2.0 extraction; Steps 2–5 execute live on FastAPI."
                  : "Live Upload mode: All 5 stages execute sequentially on FastAPI."}
              </p>
            </div>
            {pipelineStage === "ready" && evidenceGraph && (
              <button
                type="button"
                onClick={onOpenOverview}
                className="rounded-md bg-emerald-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-800"
              >
                Open Transaction Overview &rarr;
              </button>
            )}
          </div>

          <ol className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-5">
            {PIPELINE_STEPS.map((step, idx) => {
              const isSkippedDemoExtract =
                dataSourceMode === "demo_fixture" && step.id === "extracting";
              const isCompleted =
                isSkippedDemoExtract ||
                pipelineStage === "ready" ||
                (activeStageIndex > idx && pipelineStage !== "error");
              const isActive = pipelineStage === step.id;
              const isPartialFail =
                pipelineStage === "partial_extraction_failure" && step.id === "extracting";

              return (
                <li
                  key={step.id}
                  className={`rounded-lg border px-3 py-2.5 text-xs ${
                    isPartialFail
                      ? "border-amber-300 bg-amber-50 text-amber-950"
                      : isActive
                        ? "border-slate-900 bg-slate-900 text-white"
                        : isCompleted
                          ? "border-emerald-200 bg-emerald-50/70 text-emerald-950"
                          : "border-stone-200 bg-stone-50 text-slate-500"
                  }`}
                >
                  <p className="font-semibold">{step.label}</p>
                  <p
                    className={`mt-0.5 truncate font-mono text-[10px] ${
                      isActive ? "text-stone-300" : "text-slate-500"
                    }`}
                  >
                    {isSkippedDemoExtract ? "Captured v2.0 fixture" : step.endpoint}
                  </p>
                </li>
              );
            })}
          </ol>

          {pipelineError && (
            <div
              role="alert"
              className={`mt-4 rounded-lg border px-4 py-3 text-xs ${
                pipelineStage === "partial_extraction_failure"
                  ? "border-amber-200 bg-amber-50 text-amber-950"
                  : "border-rose-200 bg-rose-50 text-rose-900"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold">
                  {pipelineStage === "partial_extraction_failure"
                    ? "Partial PDF Extraction Failure"
                    : `Pipeline Error${pipelineErrorStatus ? ` (HTTP ${pipelineErrorStatus})` : ""}`}
                </p>
                {pipelineStage === "partial_extraction_failure" && succeededCount > 0 && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void runPipelineWithSucceededExtractions()}
                    className="rounded-md bg-amber-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-800 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-amber-900"
                  >
                    Continue with {succeededCount} Succeeded File{succeededCount === 1 ? "" : "s"}
                  </button>
                )}
              </div>
              <p className="mt-1 leading-relaxed">{pipelineError}</p>
            </div>
          )}
        </section>
      )}

      {/* Per-File Extraction Progress & Individual Retry Controls */}
      {uploadedFiles.length > 0 && (
        <section
          aria-label="Uploaded PDF extraction status"
          className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Uploaded PDF Files ({uploadedFiles.length})
              </h3>
              <p className="text-xs text-slate-500 tabular-nums">
                {succeededCount} succeeded · {failedCount} failed
              </p>
            </div>
          </div>

          <ul className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200">
            {uploadedFiles.map((item) => (
              <li
                key={item.fileId}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="truncate font-mono font-semibold text-slate-900">
                      {item.filename}
                    </span>
                    <span className="text-slate-500 tabular-nums">
                      {formatFileSize(item.sizeBytes)}
                    </span>
                    <EpistemicBadge
                      label={fileStatusLabel(item.status)}
                      tone={
                        item.status === "succeeded"
                          ? "confirmed"
                          : item.status === "failed"
                            ? "missing"
                            : item.status === "extracting"
                              ? "demo"
                              : "neutral"
                      }
                    />
                    {item.attemptCount > 1 && (
                      <span className="text-[11px] text-slate-500 tabular-nums">
                        Attempt #{item.attemptCount}
                      </span>
                    )}
                  </div>

                  {item.status === "succeeded" && item.extraction && (
                    <p className="mt-1 text-slate-600 tabular-nums">
                      Extracted {item.extraction.document_count} document(s) across{" "}
                      {item.extraction.page_count} page(s) using{" "}
                      <span className="font-mono">{item.extraction.model}</span>.
                    </p>
                  )}

                  {item.status === "failed" && item.error && (
                    <p role="alert" className="mt-1 text-rose-700">
                      {item.errorStatus ? `HTTP ${item.errorStatus}: ` : ""}
                      {item.error}
                    </p>
                  )}
                </div>

                {item.status === "failed" && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void retryFailedFile(item.fileId)}
                    aria-label={`Retry extraction for ${item.filename}`}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-stone-50 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-slate-900"
                  >
                    Retry File
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
