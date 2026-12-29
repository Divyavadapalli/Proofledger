import { useEffect, useRef, useState } from "react";

import { AuthWorkspace } from "./auth/AuthWorkspace";
import { ProvenanceDrawer } from "./components/ProvenanceDrawer";
import { TopBar, type WorkbenchView } from "./components/TopBar";
import { LedgerProvider, useLedger } from "./state/ledgerStore";
import { ActivityView } from "./views/ActivityView";
import { DiscrepanciesView } from "./views/DiscrepanciesView";
import { HumanReviewView } from "./views/HumanReviewView";
import { ReconciliationView } from "./views/ReconciliationView";
import { TransactionOverviewView } from "./views/TransactionOverviewView";
import { UploadPipelineView } from "./views/UploadPipelineView";

type PrimaryDest = "home" | "transactions" | "evidence" | "activity";
type TransactionSubTab = "summary" | "compare" | "conflicts";

function parseHash(): { dest: PrimaryDest; subTab: TransactionSubTab } {
  if (typeof window === "undefined") {
    return { dest: "home", subTab: "summary" };
  }
  const raw = window.location.hash.replace(/^#\/?/, "").toLowerCase();
  const [segment, sub] = raw.split("/");
  if (segment === "transactions" || segment === "overview" || segment === "reconciliation" || segment === "discrepancies") {
    if (sub === "compare" || segment === "reconciliation") {
      return { dest: "transactions", subTab: "compare" };
    }
    if (sub === "conflicts" || segment === "discrepancies") {
      return { dest: "transactions", subTab: "conflicts" };
    }
    return { dest: "transactions", subTab: "summary" };
  }
  if (segment === "evidence" || segment === "review") {
    return { dest: "evidence", subTab: "summary" };
  }
  if (segment === "activity") {
    return { dest: "activity", subTab: "summary" };
  }
  return { dest: "home", subTab: "summary" };
}

function ProofLedgerWorkbench() {
  const {
    pipelineStage,
    statelessNotice,
    isStatelessSession,
    reconciliationReport,
    reviewQueue,
    transactionId,
    savedTransactions,
    isLoadingSavedTransactions,
    transactionRestoreError,
    refreshSavedTransactions,
    refreshAuditEvents,
    restoreTransaction,
    resetSession,
  } = useLedger();
  const initial = parseHash();
  const [activeDest, setActiveDest] = useState<PrimaryDest>(initial.dest);
  const [txnSubTab, setTxnSubTab] = useState<TransactionSubTab>(initial.subTab);
  const prevStageRef = useRef(pipelineStage);
  const attemptedAutoRestoreRef = useRef(false);

  useEffect(() => {
    void refreshSavedTransactions();
    void refreshAuditEvents();
  }, [refreshSavedTransactions, refreshAuditEvents]);

  useEffect(() => {
    if (attemptedAutoRestoreRef.current || transactionId || savedTransactions.length === 0) return;
    attemptedAutoRestoreRef.current = true;
    const rememberedId = window.localStorage.getItem("proofledger.transactionId");
    if (rememberedId && savedTransactions.some((item) => item.id === rememberedId)) {
      void restoreTransaction(rememberedId);
    } else if (rememberedId) {
      window.localStorage.removeItem("proofledger.transactionId");
    }
  }, [savedTransactions, transactionId, restoreTransaction]);

  const navigate = (dest: PrimaryDest, subTab: TransactionSubTab = "summary") => {
    setActiveDest(dest);
    setTxnSubTab(subTab);
    if (typeof window !== "undefined") {
      const nextHash = dest === "transactions" ? `#/transactions/${subTab}` : `#/${dest}`;
      if (window.location.hash !== nextHash) {
        window.location.hash = nextHash;
      }
    }
  };

  const handleSelectView = (view: WorkbenchView) => {
    if (view === "home" || view === "upload") navigate("home");
    else if (view === "transactions" || view === "overview") navigate("transactions", "summary");
    else if (view === "reconciliation") navigate("transactions", "compare");
    else if (view === "discrepancies") navigate("transactions", "conflicts");
    else if (view === "evidence" || view === "review") navigate("evidence");
    else navigate("activity");
  };

  useEffect(() => {
    const onHashChange = () => {
      const parsed = parseHash();
      setActiveDest(parsed.dest);
      setTxnSubTab(parsed.subTab);
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  // Navigate automatically to Transactions workspace when a run transitions to ready
  useEffect(() => {
    if (prevStageRef.current !== "ready" && pipelineStage === "ready") {
      navigate("transactions", "summary");
    }
    prevStageRef.current = pipelineStage;
  }, [pipelineStage]);

  const totalDiscrepancies = reconciliationReport
    ? reconciliationReport.summary.transaction_discrepancy_count +
      reconciliationReport.summary.unresolved_evidence_discrepancy_count
    : 0;
  const pendingReviewCount = reviewQueue?.summary.pending_candidate_count ?? 0;

  return (
    <div className="min-h-screen bg-stone-50 text-slate-900">
      <TopBar activeView={activeDest} onSelectView={handleSelectView} />

      <main className="mx-auto max-w-6xl space-y-5 px-4 py-5 sm:px-6">
        {savedTransactions.length > 0 && (
          <section aria-label="Saved transactions" className="flex flex-wrap items-center gap-2 rounded-lg border border-stone-200 bg-white px-3 py-2">
            <label htmlFor="saved-transaction" className="text-xs font-medium text-slate-700">Transaction history</label>
            <select
              id="saved-transaction"
              value={transactionId ?? ""}
              onChange={(event) => {
                if (event.target.value) void restoreTransaction(event.target.value);
                else resetSession();
              }}
              className="min-w-52 rounded-md border border-stone-300 bg-white px-2 py-1.5 text-xs"
            >
              <option value="">New transaction</option>
              {savedTransactions.map((transaction) => (
                <option key={transaction.id} value={transaction.id}>
                  {transaction.title} · {new Date(transaction.created_at).toLocaleDateString()}
                </option>
              ))}
            </select>
            <button type="button" onClick={() => void refreshSavedTransactions()} disabled={isLoadingSavedTransactions} className="rounded border border-stone-300 px-2 py-1.5 text-xs text-slate-700 disabled:opacity-50">
              {isLoadingSavedTransactions ? "Refreshing..." : "Refresh"}
            </button>
            {transactionRestoreError && <p role="alert" className="w-full text-xs text-rose-800">{transactionRestoreError}</p>}
          </section>
        )}
        <div
          role="note"
          className="rounded-lg border border-amber-200/80 bg-amber-50/80 px-3.5 py-2 text-[11px] text-amber-950"
        >
          <strong className="font-semibold">{isStatelessSession ? "Stateless Session:" : "Persistent Workspace:"}</strong> {statelessNotice}
        </div>

        {activeDest === "home" && (
          <UploadPipelineView onOpenOverview={() => navigate("transactions", "summary")} />
        )}

        {activeDest === "transactions" && (
          <div className="space-y-5">
            <div
              role="tablist"
              aria-label="Transaction workspace sections"
              className="flex flex-wrap items-center gap-1 border-b border-stone-200 pb-2"
            >
              {(
                [
                  { id: "summary", label: "Summary" },
                  { id: "compare", label: "Compare & Payments" },
                  {
                    id: "conflicts",
                    label: "Conflicts & Missing",
                    count: totalDiscrepancies || undefined,
                  },
                ] as { id: TransactionSubTab; label: string; count?: number }[]
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={txnSubTab === tab.id}
                  onClick={() => navigate("transactions", tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-slate-900 ${
                    txnSubTab === tab.id
                      ? "bg-white text-slate-900 shadow-xs ring-1 ring-stone-200"
                      : "text-slate-600 hover:bg-stone-100 hover:text-slate-900"
                  }`}
                >
                  <span>{tab.label}</span>
                  {tab.count !== undefined && (
                    <span className="rounded-full bg-rose-50 px-1.5 py-0.25 text-[10px] font-semibold text-rose-800 tabular-nums">
                      {tab.count}
                    </span>
                  )}
                </button>
              ))}
              {pendingReviewCount > 0 && (
                <button
                  type="button"
                  onClick={() => navigate("evidence")}
                  className="ml-auto rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
                >
                  {pendingReviewCount} pending link review{pendingReviewCount === 1 ? "" : "s"} &rarr;
                </button>
              )}
            </div>

            {txnSubTab === "summary" && (
              <TransactionOverviewView onBackToUpload={() => navigate("home")} />
            )}
            {txnSubTab === "compare" && (
              <ReconciliationView onOpenReview={() => navigate("evidence")} />
            )}
            {txnSubTab === "conflicts" && (
              <DiscrepanciesView onOpenReview={() => navigate("evidence")} />
            )}
          </div>
        )}

        {activeDest === "evidence" && (
          <HumanReviewView
            onOpenReconciliation={() => navigate("transactions", "compare")}
          />
        )}

        {activeDest === "activity" && (
          <ActivityView
            onOpenEvidence={() => navigate("evidence")}
            onOpenTransactions={() => navigate("transactions", "summary")}
          />
        )}
      </main>

      <ProvenanceDrawer />
    </div>
  );
}

export default function App() {
  return (
    <AuthWorkspace>
      <LedgerProvider>
        <ProofLedgerWorkbench />
      </LedgerProvider>
    </AuthWorkspace>
  );
}
