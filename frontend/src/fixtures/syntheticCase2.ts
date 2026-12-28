/**
 * Synthetic Case 2 pre-extracted demo fixture (schema v2.0).
 *
 * IMPORTANT: This module exports ONLY the actual captured DocumentExtractionResponse
 * from running POST /documents/extract on synthetic_transaction_case_2.pdf.
 * It NEVER contains hardcoded matching, evidence graph, or reconciliation outputs;
 * demo mode executes this extraction bundle through the real backend deterministic
 * endpoints (/documents/match -> /evidence-graph -> /reconcile -> /review/queue).
 */

import rawFixture from "./synthetic_case_2_extraction.json";
import type { DocumentExtractionResponse } from "../types/contracts";

export interface DemoFixtureDescriptor {
  fixtureId: string;
  label: string;
  description: string;
  isDemoFixture: true;
  extraction: DocumentExtractionResponse;
}

export const SYNTHETIC_CASE_2_EXTRACTION: DocumentExtractionResponse =
  rawFixture as unknown as DocumentExtractionResponse;

export const SYNTHETIC_CASE_2_FIXTURE: DemoFixtureDescriptor = {
  fixtureId: "synthetic_transaction_case_2",
  label: "Synthetic Case 2 — Fasteners Shipment Discrepancy (Demo Fixture)",
  description:
    "Actual captured Gemini v2.0 extraction of synthetic_transaction_case_2.pdf (5 pages: PO, non-tax Supplier Invoice, Delivery Challan/Warehouse Receipt, 2 unconfirmed Payment Advices, and Buyer Accounts Email with provisional INR 12,000 hold). Processed live by the backend matching, evidence graph, reconciliation, and review endpoints.",
  isDemoFixture: true,
  extraction: SYNTHETIC_CASE_2_EXTRACTION,
};
