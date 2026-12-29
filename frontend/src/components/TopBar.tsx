/**
 * TopBar navigation and trust-status chrome for ProofLedger.
 *
 * Surfaces:
 * - Backend health status (live GET /health check + manual recheck)
 * - Unmistakable Live Upload vs. Demo Fixture mode indicator
 * - Stage 2 view navigation (Upload & Pipeline, Transaction Overview)
 * - Session Reset action with explicit stateless warning awareness
 */

import { useLedger } from "../state/ledgerStore";
import { EpistemicBadge } from "./EpistemicBadge";

export type WorkbenchView =
  | "home"
  | "transactions"
  | "evidence"
  | "activity"
  | "upload"
  | "overview"
  | "reconciliation"
  | "discrepancies"
  | "review";

function normalizePrimaryView(view: WorkbenchView): "home" | "transactions" | "evidence" | "activity" {
  if (view === "upload" || view === "home") return "home";
  if (view === "overview" || view === "reconciliation" || view === "discrepancies" || view === "transactions") {
    return "transactions";
  }
  if (view === "review" || view === "evidence") return "evidence";
  return "activity";
}

export interface TopBarProps {
  activeView: WorkbenchView;
  onSelectView: (view: WorkbenchView) => void;
}

export function TopBar({ activeView, onSelectView }: TopBarProps) {
  const {
    backendHealthStatus,
    backendHealth,
    dataSourceMode,
    activeFixtureLabel,
    evidenceGraph,
    reconciliationReport,
    reviewQueue,
    hasUnsavedSessionData,
    hasUnsavedReviewHistory,
    checkBackendHealth,
    resetSession,
  } = useLedger();

  const hasLoadedEvidence = evidenceGraph !== null && reconciliationReport !== null;
  const totalDiscrepancies = reconciliationReport
    ? reconciliationReport.summary.transaction_discrepancy_count +
      reconciliationReport.summary.unresolved_evidence_discrepancy_count
    : 0;
  const pendingReviewCount = reviewQueue?.summary.pending_candidate_count ?? 0;

  const handleReset = () => {
    if (hasUnsavedReviewHistory && typeof window !== "undefined") {
      const confirmed = window.confirm(
        "Resetting this stateless session will discard your recorded review decision history. Continue?",
      );
      if (!confirmed) return;
    }
    resetSession();
    onSelectView("upload");
  };

  const activePrimary = normalizePrimaryView(activeView);

  const navItems: {
    id: WorkbenchView;
    label: string;
    disabled: boolean;
    countBadge?: number;
  }[] = [
    { id: "home", label: "Home", disabled: false },
    {
      id: "transactions",
      label: "Transactions",
      disabled: !hasLoadedEvidence,
      countBadge: hasLoadedEvidence ? evidenceGraph.summary.transaction_count : undefined,
    },
    {
      id: "evidence",
      label: "Evidence",
      disabled: reviewQueue === null,
      countBadge: reviewQueue ? pendingReviewCount : undefined,
    },
    {
      id: "activity",
      label: "Activity",
      disabled: !hasUnsavedSessionData && reviewQueue === null,
      countBadge: hasUnsavedReviewHistory ? reviewQueue?.summary.total_decision_count : undefined,
    },
  ];

  return (
    <header className="sticky top-0 z-30 border-b border-stone-200 bg-white/95 backdrop-blur-xs">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* Brand & Nav */}
        <div className="flex flex-wrap items-center gap-4 sm:gap-5">
          <div className="flex items-center gap-2.5">
            <span
              aria-hidden="true"
              className="inline-flex h-8 w-8 items-center justify-center rounded-md bg-slate-900 text-xs font-bold tracking-tight text-white"
            >
              PL
            </span>
            <div>
              <span className="block text-sm font-semibold tracking-tight text-slate-900">
                ProofLedger
              </span>
              <span className="block text-[11px] text-slate-500">
                Dispute Intelligence
              </span>
            </div>
          </div>

          <nav aria-label="Workbench navigation" className="flex flex-wrap items-center gap-1">
            {navItems.map((item) => (
              <button
                key={item.id}
                type="button"
                disabled={item.disabled}
                onClick={() => onSelectView(item.id)}
                aria-current={activePrimary === item.id ? "page" : undefined}
                title={
                  item.id === "transactions" && hasLoadedEvidence
                    ? `${totalDiscrepancies} discrepancy item(s) across transactions`
                    : undefined
                }
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-slate-900 ${
                  activePrimary === item.id
                    ? "bg-slate-900 text-white"
                    : item.disabled
                      ? "cursor-not-allowed text-slate-400"
                      : "text-slate-600 hover:bg-stone-100 hover:text-slate-900"
                }`}
              >
                <span>{item.label}</span>
                {item.countBadge !== undefined && (
                  <span
                    className={`rounded-full px-1.5 py-0.25 font-mono text-[10px] tabular-nums ${
                      activePrimary === item.id
                        ? "bg-white/20 text-white"
                        : "bg-stone-200 text-slate-800"
                    }`}
                  >
                    {item.countBadge}
                  </span>
                )}
              </button>
            ))}
          </nav>
        </div>

        {/* Status Badges & Session Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {dataSourceMode === "live_upload" && (
            <EpistemicBadge state="live_upload" size="sm" />
          )}
          {dataSourceMode === "demo_fixture" && (
            <EpistemicBadge
              state="demo_fixture"
              label="Demo Fixture (Live Backend)"
              title={activeFixtureLabel ?? "Synthetic Case 2 Demo Fixture"}
              size="sm"
            />
          )}

          <span
            role="status"
            aria-live="polite"
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
              backendHealthStatus === "online"
                ? "bg-emerald-50 text-emerald-800 ring-1 ring-inset ring-emerald-200"
                : backendHealthStatus === "offline"
                  ? "bg-rose-50 text-rose-800 ring-1 ring-inset ring-rose-200"
                  : "bg-stone-100 text-slate-600 ring-1 ring-inset ring-stone-200"
            }`}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                backendHealthStatus === "online"
                  ? "bg-emerald-500"
                  : backendHealthStatus === "offline"
                    ? "bg-rose-500"
                    : "bg-slate-400"
              }`}
            />
            {backendHealthStatus === "online"
              ? `API Online (${backendHealth?.version ?? "v1.0"})`
              : backendHealthStatus === "offline"
                ? "API Offline"
                : "Checking API..."}
          </span>

          <button
            type="button"
            onClick={() => void checkBackendHealth()}
            className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-stone-50 focus-visible:outline-2 focus-visible:outline-slate-900"
          >
            Recheck
          </button>

          {hasUnsavedSessionData && (
            <button
              type="button"
              onClick={handleReset}
              className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-800 hover:bg-rose-100 focus-visible:outline-2 focus-visible:outline-rose-700"
            >
              Reset Session
            </button>
          )}
        </div>
      </div>

      {/* Prominent Demo Fixture Banner when active */}
      {dataSourceMode === "demo_fixture" && (
        <div
          role="note"
          className="border-t border-sky-200 bg-sky-50 px-4 py-2 text-xs text-sky-950 sm:px-6"
        >
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
            <p>
              <strong className="font-semibold">DEMO FIXTURE ACTIVE:</strong>{" "}
              {activeFixtureLabel ?? "Synthetic Case 2"} — Pre-extracted synthetic fixture
              processed through the live backend matching, evidence graph, reconciliation, and
              review endpoints (not uploaded production documents).
            </p>
          </div>
        </div>
      )}
    </header>
  );
}
