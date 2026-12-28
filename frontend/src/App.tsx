import { useEffect, useRef, useState } from "react";

import { ProvenanceDrawer } from "./components/ProvenanceDrawer";
import { TopBar, type WorkbenchView } from "./components/TopBar";
import { LedgerProvider, useLedger } from "./state/ledgerStore";
import { DiscrepanciesView } from "./views/DiscrepanciesView";
import { HumanReviewView } from "./views/HumanReviewView";
import { ReconciliationView } from "./views/ReconciliationView";
import { TransactionOverviewView } from "./views/TransactionOverviewView";
import { UploadPipelineView } from "./views/UploadPipelineView";

function ProofLedgerWorkbench() {
  const { pipelineStage, statelessNotice } = useLedger();
  const [activeView, setActiveView] = useState<WorkbenchView>("upload");
  const prevStageRef = useRef(pipelineStage);

  // Navigate automatically to Transaction Overview when a run transitions to ready
  useEffect(() => {
    if (prevStageRef.current !== "ready" && pipelineStage === "ready") {
      setActiveView("overview");
    }
    prevStageRef.current = pipelineStage;
  }, [pipelineStage]);

  return (
    <div className="min-h-screen bg-stone-50 text-slate-900">
      <TopBar activeView={activeView} onSelectView={setActiveView} />

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        <div
          role="note"
          className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-950"
        >
          <strong className="font-semibold">Stateless Session Notice:</strong> {statelessNotice}
        </div>

        {activeView === "upload" && (
          <UploadPipelineView onOpenOverview={() => setActiveView("overview")} />
        )}
        {activeView === "overview" && (
          <TransactionOverviewView onBackToUpload={() => setActiveView("upload")} />
        )}
        {activeView === "reconciliation" && (
          <ReconciliationView onOpenReview={() => setActiveView("review")} />
        )}
        {activeView === "discrepancies" && (
          <DiscrepanciesView onOpenReview={() => setActiveView("review")} />
        )}
        {activeView === "review" && (
          <HumanReviewView onOpenReconciliation={() => setActiveView("reconciliation")} />
        )}
      </main>

      <ProvenanceDrawer />
    </div>
  );
}

export default function App() {
  return (
    <LedgerProvider>
      <ProofLedgerWorkbench />
    </LedgerProvider>
  );
}
