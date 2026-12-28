/**
 * Strict 1:1 TypeScript mirrors of ProofLedger backend v1.0 / v2.0 Pydantic schemas.
 *
 * Backend remains the single source of truth. Decimal values emitted by FastAPI
 * arrive as exact decimal strings (DecimalString) and are never recomputed into
 * payable balances or settlement verdicts on the client.
 */

export type DecimalString = string;
export type IsoDateString = string;
export type IsoDateTimeString = string;

// ---------------------------------------------------------------------------
// Root / Health Models (backend/app/models/__init__.py)
// ---------------------------------------------------------------------------

export interface WelcomeResponse {
  message: string;
  service: string;
  version: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

// ---------------------------------------------------------------------------
// Document Extraction Models — Schema v2.0 (backend/app/models/documents.py)
// ---------------------------------------------------------------------------

export type DocumentType =
  | "purchase_order"
  | "supplier_invoice"
  | "tax_invoice"
  | "delivery_challan"
  | "warehouse_receipt"
  | "delivery_challan_and_warehouse_receipt"
  | "payment_advice"
  | "bank_confirmation"
  | "buyer_email"
  | "supplier_email"
  | "debit_note"
  | "credit_note"
  | "quality_report"
  | "other"
  | "unknown";

export type PaymentEvidenceSource =
  | "payer_payment_advice"
  | "supplier_bank_confirmation"
  | "bank_statement"
  | "email_reference"
  | "unknown";

export type CommunicationDirection =
  | "buyer_to_supplier"
  | "supplier_to_buyer"
  | "unknown";

export type UncertaintyCategory =
  | "handwritten_annotation"
  | "unsigned_or_undated"
  | "pending_count"
  | "damaged_goods"
  | "provisional_hold"
  | "unconfirmed_payment"
  | "missing_supporting_document"
  | "receipt_scope_disclaimer"
  | "non_tax_document_disclaimer"
  | "contradictory_figure"
  | "other";

export interface DocumentSegment {
  document_id: string;
  document_type: DocumentType;
  title_or_heading: string | null;
  page_numbers: number[];
  shares_page_with_other_documents: boolean;
  region_hint: string | null;
  confidence: number | null;
  boundary_reason: string | null;
}

export interface FieldProvenance {
  field_path: string;
  source_page: number;
  source_text: string | null;
  confidence: number | null;
}

export interface DocumentMetadata {
  document_type: DocumentType;
  document_type_label: string | null;
  document_reference: string | null;
  document_date: string | null;
  purchase_order_references: string[];
  invoice_references: string[];
  challan_references: string[];
  document_disclaimers: string[];
}

export interface PartyDetails {
  buyer_name: string | null;
  supplier_name: string | null;
  buyer_address: string | null;
  supplier_address: string | null;
  sender_email: string | null;
  recipient_email: string | null;
}

export interface CommercialTerms {
  delivery_due_date: string | null;
  split_delivery_rule: string | null;
  payment_terms: string | null;
}

export interface LineItem {
  item_description: string | null;
  quantity: number | null;
  unit: string | null;
  unit_price: number | null;
  line_total: number | null;
  lot_reference: string | null;
  source_page: number;
  source_text: string | null;
}

export interface TransactionDetails {
  line_items: LineItem[];
  subtotal: number | null;
  tax_amount: number | null;
  tax_note: string | null;
  total_amount: number | null;
  currency: string | null;
}

export interface DeliveryLot {
  lot_name: string | null;
  dispatched_quantity: number | null;
  received_quantity: number | null;
  status_note: string | null;
  source_page: number;
  source_text: string | null;
}

export interface DeliveryReceiptDetails {
  challan_reference: string | null;
  dispatch_date: string | null;
  receipt_date: string | null;
  dispatched_quantity: number | null;
  physically_received_quantity: number | null;
  damaged_quantity: number | null;
  lots: DeliveryLot[];
  acceptance_scope_clause: string | null;
  missing_supporting_documents: string[];
}

export interface PaymentRecord {
  payment_label: string | null;
  payment_reference: string | null;
  payment_date: string | null;
  payment_amount: number | null;
  currency: string | null;
  stated_status: string | null;
  evidence_source: PaymentEvidenceSource;
  is_bank_confirmed: boolean | null;
  confirmation_note: string | null;
  payment_narration: string | null;
  source_page: number;
  source_text: string | null;
}

export interface ProvisionalHold {
  amount: number | null;
  currency: string | null;
  reason: string | null;
  is_provisional: boolean | null;
  is_agreed_deduction: boolean | null;
  missing_supporting_documents: string[];
  source_page: number;
  source_text: string | null;
}

export interface CommunicationDetails {
  direction: CommunicationDirection;
  sender_email: string | null;
  recipient_email: string | null;
  sent_date: string | null;
  subject: string | null;
  stated_facts: string[];
  provisional_holds: ProvisionalHold[];
}

export interface UncertaintyNote {
  category: UncertaintyCategory;
  description: string;
  stated_value: string | null;
  is_signed: boolean | null;
  is_dated: boolean | null;
  is_binding: boolean | null;
  source_page: number;
  source_text: string | null;
}

export interface DocumentEvidence {
  source_pages: number[];
  field_provenance: FieldProvenance[];
  confidence: number | null;
  missing_fields: string[];
}

export interface ExtractedDocument {
  document_id: string;
  page_numbers: number[];
  shares_page_with_other_documents: boolean;
  region_hint: string | null;
  extraction_warnings: string[];
  document_metadata: DocumentMetadata;
  parties: PartyDetails;
  commercial_terms: CommercialTerms | null;
  transaction: TransactionDetails | null;
  delivery: DeliveryReceiptDetails | null;
  payments: PaymentRecord[];
  communication: CommunicationDetails | null;
  uncertainties: UncertaintyNote[];
  evidence: DocumentEvidence;
}

export interface DocumentExtractionResponse {
  schema_version: string;
  filename: string;
  page_count: number;
  model: string;
  document_count: number;
  segmentation: DocumentSegment[];
  documents: ExtractedDocument[];
  unassigned_pages: number[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Normalisation & Matching Models — Schema v1.0 (backend/app/models/matching.py)
// ---------------------------------------------------------------------------

export type ReferenceType =
  | "purchase_order"
  | "invoice"
  | "challan"
  | "payment_utr"
  | "document_primary";

export type DateParseStatus =
  | "parsed_iso"
  | "parsed_named_month"
  | "ambiguous"
  | "unparseable";

export type CurrencyParseStatus =
  | "exact_iso"
  | "unambiguous_symbol_or_name"
  | "ambiguous_symbol"
  | "unknown";

export type PaymentConfirmationClass =
  | "payer_advice_unconfirmed"
  | "bank_confirmed_settlement"
  | "email_reference_unconfirmed"
  | "unknown_confirmation";

export type HoldAgreementStatus =
  | "provisional_unagreed"
  | "approved_deduction"
  | "unspecified_or_disputed";

export type MatchRule =
  | "exact_po_reference"
  | "exact_invoice_reference"
  | "exact_challan_reference"
  | "exact_payment_utr_reference"
  | "separator_normalized_candidate"
  | "party_signal_only"
  | "human_review_confirmed";

export type MatchConfidence =
  | "high_explicit_reference"
  | "human_confirmed"
  | "candidate_separator_drift"
  | "low_party_signal_only"
  | "conflicting";

export type LinkStatus = "linked" | "candidate_ambiguous" | "conflicting";

export type ConflictType =
  | "party_mismatch_on_shared_reference"
  | "conflicting_cross_references"
  | "duplicate_document_reference"
  | "conflicting_currency";

export type ObservationType =
  | "contradictory_quantity_evidence"
  | "pending_lot_count"
  | "damaged_goods_noted"
  | "unverified_handwritten_annotation"
  | "receipt_scope_limitation"
  | "non_tax_document_disclaimer"
  | "unconfirmed_payer_advice_only"
  | "provisional_hold_not_agreed"
  | "shared_page_contamination_risk"
  | "ambiguous_date"
  | "ambiguous_currency"
  | "currency_discrepancy";

export interface ProvenanceRef {
  bundle_id: string;
  source_filename: string;
  document_id: string;
  original_document_id: string;
  source_pages: number[];
  field_path: string;
  source_text: string | null;
}

export interface NormalizedReference {
  reference_type: ReferenceType;
  raw: string;
  canonical: string;
  alphanumeric_key: string;
  provenance: ProvenanceRef;
}

export interface NormalizedDate {
  raw: string;
  iso_date: IsoDateString | null;
  parse_status: DateParseStatus;
  provenance: ProvenanceRef;
}

export interface NormalizedCurrency {
  raw: string;
  iso_code: string | null;
  parse_status: CurrencyParseStatus;
  provenance: ProvenanceRef;
}

export interface NormalizedDecimal {
  raw: string;
  value: DecimalString;
  unit_raw: string | null;
  unit_canonical: string | null;
  provenance: ProvenanceRef;
}

export interface NormalizedParty {
  role: "buyer" | "supplier";
  raw: string;
  canonical_name: string;
  comparison_key: string;
  address_raw: string | null;
  email_raw: string | null;
  email_normalized: string | null;
  email_domain: string | null;
  provenance: ProvenanceRef;
}

export interface NormalizedLineItem {
  item_description_raw: string | null;
  item_description_canonical: string | null;
  quantity: NormalizedDecimal | null;
  unit_price: NormalizedDecimal | null;
  line_total: NormalizedDecimal | null;
  lot_reference_raw: string | null;
  provenance: ProvenanceRef;
}

export interface NormalizedTransactionTotals {
  line_items: NormalizedLineItem[];
  subtotal: NormalizedDecimal | null;
  tax_amount: NormalizedDecimal | null;
  tax_note: string | null;
  total_amount: NormalizedDecimal | null;
  currency: NormalizedCurrency | null;
}

export interface NormalizedDeliveryLot {
  lot_name_raw: string | null;
  lot_name_canonical: string | null;
  dispatched_quantity: NormalizedDecimal | null;
  received_quantity: NormalizedDecimal | null;
  status_note: string | null;
  provenance: ProvenanceRef;
}

export interface NormalizedDeliveryEvidence {
  challan_reference: NormalizedReference | null;
  dispatch_date: NormalizedDate | null;
  receipt_date: NormalizedDate | null;
  dispatched_quantity: NormalizedDecimal | null;
  physically_received_quantity: NormalizedDecimal | null;
  damaged_quantity: NormalizedDecimal | null;
  lots: NormalizedDeliveryLot[];
  acceptance_scope_clause: string | null;
  missing_supporting_documents: string[];
}

export interface NormalizedPaymentEvidence {
  payment_label: string | null;
  payment_reference: NormalizedReference | null;
  payment_date: NormalizedDate | null;
  amount: NormalizedDecimal | null;
  currency: NormalizedCurrency | null;
  stated_status: string | null;
  evidence_source: PaymentEvidenceSource;
  confirmation_class: PaymentConfirmationClass;
  is_bank_confirmed: boolean | null;
  confirmation_note: string | null;
  payment_narration: string | null;
  provenance: ProvenanceRef;
}

export interface NormalizedHoldOrDeduction {
  amount: NormalizedDecimal | null;
  currency: NormalizedCurrency | null;
  reason: string | null;
  agreement_status: HoldAgreementStatus;
  is_provisional: boolean | null;
  is_agreed_deduction: boolean | null;
  missing_supporting_documents: string[];
  provenance: ProvenanceRef;
}

export interface NormalizedCommunication {
  direction: CommunicationDirection;
  sender_email_raw: string | null;
  sender_email_normalized: string | null;
  recipient_email_raw: string | null;
  recipient_email_normalized: string | null;
  sent_date: NormalizedDate | null;
  subject: string | null;
  stated_facts: string[];
  holds: NormalizedHoldOrDeduction[];
}

export interface NormalizedUncertainty {
  category: UncertaintyCategory;
  description: string;
  stated_value: string | null;
  is_signed: boolean | null;
  is_dated: boolean | null;
  is_binding: boolean | null;
  provenance: ProvenanceRef;
}

export interface NormalizedDocument {
  bundle_id: string;
  source_filename: string;
  document_id: string;
  original_document_id: string;
  document_type: DocumentType;
  document_type_label: string | null;
  page_numbers: number[];
  shares_page_with_other_documents: boolean;
  region_hint: string | null;
  extraction_warnings: string[];
  primary_reference: NormalizedReference | null;
  references: NormalizedReference[];
  document_date: NormalizedDate | null;
  document_disclaimers: string[];
  buyer: NormalizedParty | null;
  supplier: NormalizedParty | null;
  delivery_due_date: NormalizedDate | null;
  split_delivery_rule: string | null;
  payment_terms: string | null;
  transaction: NormalizedTransactionTotals | null;
  delivery: NormalizedDeliveryEvidence | null;
  payments: NormalizedPaymentEvidence[];
  communication: NormalizedCommunication | null;
  holds: NormalizedHoldOrDeduction[];
  uncertainties: NormalizedUncertainty[];
  field_provenance: FieldProvenance[];
  missing_fields: string[];
  normalisation_warnings: string[];
}

export interface DocumentLink {
  link_id: string;
  source_document_id: string;
  target_document_id: string;
  match_rule: MatchRule;
  matched_reference_type: ReferenceType | null;
  matched_value: string | null;
  status: LinkStatus;
  confidence: MatchConfidence;
  rule_basis: string;
  review_decision_id: string | null;
  provenance: ProvenanceRef[];
  warnings: string[];
}

export interface MatchConflict {
  conflict_id: string;
  conflict_type: ConflictType;
  document_ids: string[];
  description: string;
  provenance: ProvenanceRef[];
}

export interface AmbiguousMatch {
  ambiguity_id: string;
  document_id: string;
  candidate_document_ids: string[];
  candidate_group_ids: string[];
  match_rule: MatchRule;
  confidence: MatchConfidence;
  auto_linked: false;
  reason: string;
  provenance: ProvenanceRef[];
}

export interface UnmatchedDocument {
  document_id: string;
  bundle_id: string;
  source_filename: string;
  document_type: DocumentType;
  page_numbers: number[];
  reason: string;
  explicit_references_present: string[];
  candidate_group_ids: string[];
  provenance: ProvenanceRef[];
}

export interface EvidenceObservation {
  observation_type: ObservationType;
  description: string;
  document_ids: string[];
  provenance: ProvenanceRef[];
}

export interface MissingEvidenceItem {
  category: string;
  description: string;
  referenced_by: ProvenanceRef[];
}

export interface MatchedTransactionGroup {
  transaction_id: string;
  is_complete_evidence_chain: boolean;
  anchor_references: NormalizedReference[];
  document_ids: string[];
  purchase_orders: string[];
  invoices: string[];
  delivery_receipts: string[];
  payment_advices: string[];
  bank_confirmations: string[];
  correspondence: string[];
  other_documents: string[];
  unconfirmed_payment_advices: NormalizedPaymentEvidence[];
  confirmed_bank_settlements: NormalizedPaymentEvidence[];
  provisional_holds: NormalizedHoldOrDeduction[];
  approved_deductions: NormalizedHoldOrDeduction[];
  links: DocumentLink[];
  conflicts: MatchConflict[];
  observations: EvidenceObservation[];
  missing_evidence: MissingEvidenceItem[];
  source_pages_by_document: Record<string, number[]>;
}

export type MatchingRequest =
  | { extraction: DocumentExtractionResponse; extractions?: undefined }
  | { extractions: DocumentExtractionResponse[]; extraction?: undefined };

export interface MatchingResponse {
  schema_version: string;
  input_bundle_count: number;
  input_document_count: number;
  normalized_documents: NormalizedDocument[];
  transaction_groups: MatchedTransactionGroup[];
  unmatched_documents: UnmatchedDocument[];
  ambiguous_matches: AmbiguousMatch[];
  conflicts: MatchConflict[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Transaction Evidence Graph Models — Schema v1.0 (backend/app/models/evidence_graph.py)
// ---------------------------------------------------------------------------

export type EvidenceAvailabilityStatus =
  | "not_supplied"
  | "supplied_but_unlinked"
  | "confirmed_linked";

export type EvidenceOrigin = "direct_primary" | "reported_secondary";

export type EvidenceNodeKind =
  | "commercial_total"
  | "line_item"
  | "delivery_dispatch"
  | "delivery_receipt_count"
  | "delivery_lot"
  | "reported_delivery_evidence"
  | "unconfirmed_payment_advice"
  | "bank_confirmed_settlement"
  | "reported_payment_evidence"
  | "provisional_hold"
  | "approved_deduction"
  | "correspondence_statement"
  | "document_disclaimer";

export type ConfirmedEdgeType =
  | "transaction_includes_document"
  | "explicit_reference_link"
  | "human_confirmed_link"
  | "document_contains_evidence"
  | "document_has_uncertainty"
  | "evidence_has_uncertainty"
  | "requires_missing_evidence";

export type CandidateEdgeType =
  | "candidate_transaction_membership"
  | "candidate_document_link"
  | "conflicting_reference_link";

export interface TransactionEvidenceStatus {
  category: string;
  status: EvidenceAvailabilityStatus;
  confirmed_document_ids: string[];
  available_unlinked_document_ids: string[];
  reason: string;
  provenance: ProvenanceRef[];
}

export interface AvailableUnlinkedEvidence {
  item_id: string;
  category: string;
  availability_status: "supplied_but_unlinked";
  target_transaction_node_id: string;
  transaction_id: string;
  available_document_ids: string[];
  description: string;
  provenance: ProvenanceRef[];
}

export interface TransactionNode {
  node_id: string;
  transaction_id: string;
  is_complete_evidence_chain: boolean;
  anchor_references: string[];
  confirmed_document_ids: string[];
  document_roles: Record<string, string[]>;
  evidence_availability: TransactionEvidenceStatus[];
  provenance: ProvenanceRef[];
}

export interface DocumentNode {
  node_id: string;
  document_id: string;
  original_document_id: string;
  bundle_id: string;
  source_filename: string;
  document_type: DocumentType;
  document_type_label: string | null;
  page_numbers: number[];
  match_status: "matched" | "unmatched";
  transaction_id: string | null;
  unmatched_reason: string | null;
  primary_reference: string | null;
  explicit_references: string[];
  shares_page_with_other_documents: boolean;
  region_hint: string | null;
  provenance: ProvenanceRef;
  field_provenance: FieldProvenance[];
}

export type EvidenceAttributeValue = string | number | boolean | string[] | null;

export interface EvidenceNode {
  node_id: string;
  kind: EvidenceNodeKind;
  evidence_origin: EvidenceOrigin;
  is_independent_primary_evidence: boolean;
  reported_source_note: string | null;
  document_id: string;
  transaction_id: string | null;
  label: string;
  epistemic_status: string;
  attributes: Record<string, EvidenceAttributeValue>;
  provenance: ProvenanceRef[];
}

export interface ContradictionOrUncertaintyNode {
  node_id: string;
  node_kind: "contradiction" | "uncertainty" | "conflict";
  category: string;
  description: string;
  resolved: false;
  related_document_ids: string[];
  related_evidence_node_ids: string[];
  transaction_id: string | null;
  stated_value: string | null;
  is_signed: boolean | null;
  is_dated: boolean | null;
  is_binding: boolean | null;
  provenance: ProvenanceRef[];
}

export interface MissingEvidenceRequirement {
  requirement_id: string;
  category: string;
  availability_status: "not_supplied";
  description: string;
  scope: "transaction" | "document";
  target_node_id: string;
  transaction_id: string | null;
  related_document_ids: string[];
  provenance: ProvenanceRef[];
}

export interface ConfirmedEdge {
  edge_id: string;
  edge_type: ConfirmedEdgeType;
  source_node_id: string;
  target_node_id: string;
  is_confirmed: true;
  match_rule: MatchRule | null;
  matched_reference_type: ReferenceType | null;
  matched_value: string | null;
  confidence: MatchConfidence | null;
  review_decision_id: string | null;
  rationale: string;
  provenance: ProvenanceRef[];
  warnings: string[];
}

export interface CandidateEdge {
  edge_id: string;
  edge_type: CandidateEdgeType;
  source_node_id: string;
  target_node_id: string;
  status: "candidate_unconfirmed" | "conflicting_unconfirmed";
  is_confirmed: false;
  auto_merged: false;
  grants_transaction_membership: false;
  match_rule: MatchRule | null;
  confidence: MatchConfidence;
  reason: string;
  supporting_signals: string[];
  provenance: ProvenanceRef[];
  warnings: string[];
}

export interface EvidenceGraphSummary {
  transaction_count: number;
  document_count: number;
  matched_document_count: number;
  unmatched_document_count: number;
  evidence_node_count: number;
  direct_evidence_node_count: number;
  reported_secondary_evidence_node_count: number;
  contradiction_and_uncertainty_count: number;
  missing_evidence_requirement_count: number;
  available_unlinked_evidence_count: number;
  confirmed_edge_count: number;
  candidate_edge_count: number;
}

export interface TransactionEvidenceGraph {
  schema_version: string;
  input_bundle_count: number;
  input_document_count: number;
  summary: EvidenceGraphSummary;
  transaction_nodes: TransactionNode[];
  document_nodes: DocumentNode[];
  unmatched_document_node_ids: string[];
  evidence_nodes: EvidenceNode[];
  contradiction_and_uncertainty_nodes: ContradictionOrUncertaintyNode[];
  missing_evidence_requirements: MissingEvidenceRequirement[];
  available_unlinked_evidence: AvailableUnlinkedEvidence[];
  confirmed_edges: ConfirmedEdge[];
  candidate_edges: CandidateEdge[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Reconciliation Models — Schema v1.0 (backend/app/models/reconciliation.py)
// ---------------------------------------------------------------------------

export type ReconciliationStatus =
  | "incomplete_evidence"
  | "discrepancies_identified"
  | "unresolved_questions_open"
  | "evidence_aligned";

export type InvoiceTaxValidityStatus =
  | "valid_tax_invoice"
  | "supplied_not_tax_valid"
  | "tax_validity_unconfirmed"
  | "no_invoice_supplied";

export type EvidenceConfidenceLevel =
  | "direct_confirmed_linked"
  | "direct_unlinked"
  | "unconfirmed_payer_advice"
  | "provisional_unagreed"
  | "unverified_handwritten"
  | "reported_secondary";

export type LineItemMatchBasis =
  | "exact_canonical_description"
  | "unmatched_po_line"
  | "unmatched_invoice_line"
  | "ambiguous_duplicate_description";

export type DiscrepancyCategory =
  | "quantity_mismatch"
  | "unit_mismatch"
  | "unit_price_mismatch"
  | "line_total_mismatch"
  | "total_amount_mismatch"
  | "description_unmatched"
  | "currency_mismatch"
  | "dispatch_vs_receipt_shortage"
  | "ordered_vs_dispatched_mismatch"
  | "ordered_vs_received_mismatch"
  | "unverified_handwritten_contradiction"
  | "damaged_goods"
  | "pending_lot_count"
  | "duplicate_payment_utr"
  | "non_tax_invoice_disclaimer"
  | "conflicting_reference";

export interface ReconciliationDiscrepancy {
  discrepancy_id: string;
  category: DiscrepancyCategory;
  scope: "transaction" | "unresolved_evidence";
  transaction_id: string | null;
  document_ids: string[];
  description: string;
  expected_or_primary_value: string | null;
  observed_or_comparing_value: string | null;
  delta_value: string | null;
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  resolved: false;
  provenance: ProvenanceRef[];
}

export interface UnresolvedQuestion {
  question_id: string;
  category: string;
  priority: "high" | "medium" | "low";
  scope: "transaction" | "unresolved_evidence";
  transaction_id: string | null;
  related_document_ids: string[];
  question: string;
  reason: string;
  required_evidence: string[];
  provenance: ProvenanceRef[];
}

export interface CommercialLineItemEvidence {
  evidence_node_id: string;
  document_id: string;
  document_type: DocumentType;
  item_description: string | null;
  quantity: DecimalString | null;
  unit_raw: string | null;
  unit_canonical: string | null;
  unit_price: DecimalString | null;
  line_total: DecimalString | null;
  lot_reference: string | null;
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface LineItemComparison {
  comparison_id: string;
  match_basis: LineItemMatchBasis;
  po_line: CommercialLineItemEvidence | null;
  invoice_line: CommercialLineItemEvidence | null;
  description_exact_match: boolean;
  quantity_matches: boolean | null;
  unit_matches: boolean | null;
  unit_price_matches: boolean | null;
  line_total_matches: boolean | null;
  differences: string[];
  provenance: ProvenanceRef[];
}

export interface CommercialDocumentTotal {
  evidence_node_id: string;
  document_id: string;
  document_type: DocumentType;
  subtotal: DecimalString | null;
  tax_amount: DecimalString | null;
  tax_note: string | null;
  total_amount: DecimalString | null;
  currency_raw: string | null;
  currency_iso: string | null;
  is_valid_tax_invoice: boolean | null;
  disclaimers: string[];
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface InvoiceEvidenceAssessment {
  invoice_document_supplied: boolean;
  invoice_availability_status: EvidenceAvailabilityStatus;
  confirmed_invoice_document_ids: string[];
  available_unlinked_invoice_document_ids: string[];
  tax_validity_status: InvoiceTaxValidityStatus;
  valid_tax_invoice_requirement_satisfied: boolean;
  non_tax_disclaimers: string[];
  disclaimer_provenance: ProvenanceRef[];
  reason: string;
  provenance: ProvenanceRef[];
}

export interface CommercialComparison {
  purchase_order_document_ids: string[];
  invoice_document_ids: string[];
  invoice_assessment: InvoiceEvidenceAssessment;
  ordered_totals: CommercialDocumentTotal[];
  invoiced_totals: CommercialDocumentTotal[];
  ordered_quantity_total: DecimalString | null;
  ordered_quantity_unit: string | null;
  invoiced_quantity_total: DecimalString | null;
  invoiced_quantity_unit: string | null;
  line_item_comparisons: LineItemComparison[];
  discrepancies: ReconciliationDiscrepancy[];
  provenance: ProvenanceRef[];
}

export interface LotEvidenceRecord {
  evidence_node_id: string;
  document_id: string;
  lot_name: string | null;
  dispatched_quantity: DecimalString | null;
  received_quantity: DecimalString | null;
  is_count_pending: boolean;
  status_note: string | null;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface UnverifiedQuantityEvidence {
  uncertainty_node_id: string;
  document_id: string;
  stated_value: string;
  numeric_value: DecimalString | null;
  description: string;
  is_signed: boolean | null;
  is_dated: boolean | null;
  is_binding: boolean | null;
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface DeliveryEvidenceRecord {
  document_id: string;
  bundle_id: string;
  source_filename: string;
  page_numbers: number[];
  match_status: "matched" | "unmatched";
  challan_reference: string | null;
  dispatch_date: string | null;
  receipt_date: string | null;
  dispatched_quantity: DecimalString | null;
  physically_received_quantity: DecimalString | null;
  damaged_quantity: DecimalString | null;
  quality_acceptance_status: "not_evidenced" | "evidenced" | "disclaimed_by_receipt_clause";
  final_quantity_acceptance_status: "not_evidenced" | "evidenced" | "disclaimed_by_receipt_clause";
  acceptance_scope_clause: string | null;
  lots: LotEvidenceRecord[];
  unverified_quantities: UnverifiedQuantityEvidence[];
  missing_supporting_documents: string[];
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface DeliveryComparison {
  confirmed_delivery_records: DeliveryEvidenceRecord[];
  dispatched_quantity_total: DecimalString | null;
  physically_received_quantity_total: DecimalString | null;
  damaged_quantity_total: DecimalString | null;
  quality_acceptance_evidenced: boolean;
  final_quantity_acceptance_evidenced: boolean;
  discrepancies: ReconciliationDiscrepancy[];
}

export interface PaymentEvidenceItem {
  evidence_node_id: string;
  document_id: string;
  match_status: "matched" | "unmatched";
  payment_label: string | null;
  payment_reference_raw: string | null;
  payment_reference_canonical: string | null;
  payment_date: string | null;
  amount: DecimalString | null;
  currency_raw: string | null;
  currency_iso: string | null;
  stated_status: string | null;
  evidence_source: string | null;
  confirmation_class: PaymentConfirmationClass;
  is_bank_confirmed: boolean | null;
  confirmation_note: string | null;
  is_duplicate_utr: boolean;
  duplicate_of_evidence_node_id: string | null;
  duplicate_of_document_id: string | null;
  duplicate_of_transaction_id: string | null;
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface DuplicateUtrOccurrence {
  evidence_node_id: string;
  document_id: string;
  bundle_id: string;
  source_filename: string;
  page_numbers: number[];
  match_status: "matched" | "unmatched";
  transaction_id: string | null;
  payment_label: string | null;
  amount: DecimalString | null;
  currency_iso: string | null;
  confirmation_class: PaymentConfirmationClass;
  is_primary_retained: boolean;
  provenance: ProvenanceRef[];
}

export interface GlobalDuplicateUtrFinding {
  finding_id: string;
  utr_canonical: string;
  confirmation_bucket: "bank_confirmed" | "unconfirmed_advice";
  occurrence_count: number;
  primary_occurrence: DuplicateUtrOccurrence;
  duplicate_occurrences: DuplicateUtrOccurrence[];
  spans_multiple_documents: boolean;
  spans_multiple_transactions: boolean;
  spans_multiple_bundles: boolean;
  spans_matched_and_unmatched: boolean;
  description: string;
  provenance: ProvenanceRef[];
}

export interface PaymentEvidenceSummary {
  confirmed_bank_settlements: PaymentEvidenceItem[];
  unconfirmed_payment_advices: PaymentEvidenceItem[];
  duplicate_utr_entries: PaymentEvidenceItem[];
  reported_secondary_payments: PaymentEvidenceItem[];
  distinct_utr_references: string[];
  bank_confirmation_status: "confirmed" | "unconfirmed_advice_only" | "duplicate_only" | "none_present";
}

export interface HoldOrDeductionItem {
  evidence_node_id: string;
  document_id: string;
  match_status: "matched" | "unmatched";
  amount: DecimalString | null;
  currency_raw: string | null;
  currency_iso: string | null;
  reason: string | null;
  agreement_status: HoldAgreementStatus;
  is_provisional: boolean | null;
  is_agreed_deduction: boolean | null;
  missing_supporting_documents: string[];
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface HoldsAndDeductionsSummary {
  provisional_holds: HoldOrDeductionItem[];
  approved_deductions: HoldOrDeductionItem[];
  unspecified_or_disputed_holds: HoldOrDeductionItem[];
}

export interface ReportedSecondaryEvidenceItem {
  evidence_node_id: string;
  document_id: string;
  kind: string;
  label: string;
  reported_source_note: string | null;
  attributes: Record<string, EvidenceAttributeValue>;
  confidence: EvidenceConfidenceLevel;
  epistemic_status: string;
  provenance: ProvenanceRef[];
}

export interface UnmatchedDocumentRelevance {
  document_id: string;
  bundle_id: string;
  source_filename: string;
  document_type: DocumentType;
  page_numbers: number[];
  unmatched_reason: string | null;
  explicit_references: string[];
  candidate_transaction_ids: string[];
  candidate_supporting_signals: string[];
  provenance: ProvenanceRef;
}

export interface UnresolvedEvidenceSection {
  unmatched_documents: UnmatchedDocumentRelevance[];
  delivery_records: DeliveryEvidenceRecord[];
  payment_evidence: PaymentEvidenceSummary;
  holds_and_deductions: HoldsAndDeductionsSummary;
  reported_secondary_evidence: ReportedSecondaryEvidenceItem[];
  discrepancies: ReconciliationDiscrepancy[];
  missing_evidence_requirements: MissingEvidenceRequirement[];
  unresolved_questions: UnresolvedQuestion[];
}

export interface TransactionReconciliationCase {
  case_id: string;
  transaction_id: string;
  status: ReconciliationStatus;
  is_complete_evidence_chain: boolean;
  anchor_references: string[];
  confirmed_document_ids: string[];
  commercial_comparison: CommercialComparison;
  delivery_comparison: DeliveryComparison;
  payment_evidence: PaymentEvidenceSummary;
  holds_and_deductions: HoldsAndDeductionsSummary;
  reported_secondary_evidence: ReportedSecondaryEvidenceItem[];
  evidence_availability: TransactionEvidenceStatus[];
  available_unlinked_evidence: AvailableUnlinkedEvidence[];
  missing_evidence_requirements: MissingEvidenceRequirement[];
  discrepancies: ReconciliationDiscrepancy[];
  unresolved_questions: UnresolvedQuestion[];
  provenance: ProvenanceRef[];
}

export interface ReconciliationSummary {
  transaction_case_count: number;
  confirmed_document_count: number;
  unmatched_document_count: number;
  transaction_discrepancy_count: number;
  unresolved_evidence_discrepancy_count: number;
  unresolved_question_count: number;
  missing_evidence_requirement_count: number;
  available_unlinked_evidence_count: number;
  confirmed_bank_settlement_count: number;
  unconfirmed_payment_advice_count: number;
  duplicate_utr_count: number;
  provisional_hold_count: number;
  approved_deduction_count: number;
  reconciliation_verdict_withheld_reason: string;
}

export interface ReconciliationReport {
  schema_version: string;
  input_bundle_count: number;
  input_document_count: number;
  summary: ReconciliationSummary;
  transaction_cases: TransactionReconciliationCase[];
  unresolved_evidence: UnresolvedEvidenceSection;
  global_duplicate_utrs: GlobalDuplicateUtrFinding[];
  all_missing_evidence_requirements: MissingEvidenceRequirement[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Human-in-the-Loop Review Models — Schema v1.0 (backend/app/models/review.py)
// ---------------------------------------------------------------------------

export type ReviewAction = "confirm" | "reject";
export type CandidateStatus = "pending" | "confirmed" | "rejected";
export type CandidateTargetType = "transaction" | "document";
export type LinkOrigin =
  | "automatic_explicit_reference"
  | "human_confirmed"
  | "candidate_unconfirmed";
export type SignalCategory =
  | "reference"
  | "party"
  | "date"
  | "amount"
  | "quantity"
  | "currency"
  | "other";

export interface ReviewerContext {
  reviewer_id: string | null;
  display_name: string | null;
  role: string | null;
  identity_source: "auth_context" | "caller_supplied" | "unrecorded";
}

export interface CandidateSupportingSignal {
  category: SignalCategory;
  signal_code: string;
  description: string;
  source_value: string | null;
  target_value: string | null;
  provenance: ProvenanceRef[];
}

export interface UnmatchedDocumentReviewItem {
  document_id: string;
  original_document_id: string;
  bundle_id: string;
  source_filename: string;
  document_type: DocumentType;
  document_type_label: string | null;
  page_numbers: number[];
  unmatched_reason: string;
  explicit_references: string[];
  pending_candidate_ids: string[];
  rejected_candidate_ids: string[];
  provenance: ProvenanceRef;
  field_provenance: FieldProvenance[];
}

export interface ConfirmedLinkSummary {
  link_id: string;
  link_origin: "automatic_explicit_reference" | "human_confirmed";
  is_confirmed: true;
  transaction_id: string;
  source_document_id: string;
  source_original_document_id: string;
  source_bundle_id: string;
  source_filename: string;
  source_pages: number[];
  target_document_id: string;
  target_original_document_id: string;
  target_bundle_id: string;
  target_filename: string;
  target_pages: number[];
  match_rule: MatchRule;
  matched_reference_type: ReferenceType | null;
  matched_value: string | null;
  confidence: MatchConfidence;
  rationale: string;
  review_decision_id: string | null;
  decided_at: IsoDateTimeString | null;
  reviewer: ReviewerContext | null;
  provenance: ProvenanceRef[];
}

export interface CandidateLinkItem {
  candidate_id: string;
  status: "pending";
  link_origin: "candidate_unconfirmed";
  is_confirmed: false;
  auto_merged: false;
  grants_transaction_membership: false;
  source_document_id: string;
  source_original_document_id: string;
  source_bundle_id: string;
  source_filename: string;
  source_document_type: DocumentType;
  source_pages: number[];
  target_type: CandidateTargetType;
  target_id: string;
  target_document_ids: string[];
  target_bundle_ids: string[];
  target_filenames: string[];
  target_pages: number[];
  match_rule: MatchRule;
  confidence: MatchConfidence;
  reason: string;
  supporting_signals: CandidateSupportingSignal[];
  signal_categories_present: SignalCategory[];
  provenance: ProvenanceRef[];
}

export interface ReviewDecisionRecord {
  decision_id: string;
  candidate_id: string;
  action: ReviewAction;
  source_document_id: string;
  source_original_document_id: string;
  source_bundle_id: string;
  source_filename: string;
  source_pages: number[];
  target_type: CandidateTargetType;
  target_id: string;
  target_document_ids: string[];
  resulting_transaction_id: string | null;
  rationale: string | null;
  reviewer: ReviewerContext;
  decided_at: IsoDateTimeString;
  matching_state_fingerprint: string;
  prior_review_state_fingerprint: string | null;
  supporting_signals_snapshot: CandidateSupportingSignal[];
  provenance: ProvenanceRef[];
}

export interface RejectedCandidateSummary {
  candidate_id: string;
  status: "rejected";
  decision_id: string;
  source_document_id: string;
  source_original_document_id: string;
  source_bundle_id: string;
  source_filename: string;
  source_pages: number[];
  target_type: CandidateTargetType;
  target_id: string;
  target_document_ids: string[];
  rationale: string | null;
  reviewer: ReviewerContext;
  decided_at: IsoDateTimeString;
  supporting_signals_snapshot: CandidateSupportingSignal[];
  provenance: ProvenanceRef[];
}

export interface ReviewSummary {
  unmatched_document_count: number;
  automatic_confirmed_link_count: number;
  human_confirmed_link_count: number;
  pending_candidate_count: number;
  rejected_candidate_count: number;
  total_decision_count: number;
}

export interface ReviewQueueRequest {
  matching_response: MatchingResponse;
  existing_decisions: ReviewDecisionRecord[];
}

export interface ReviewQueueResponse {
  schema_version: string;
  matching_state_fingerprint: string;
  review_state_fingerprint: string;
  summary: ReviewSummary;
  unmatched_documents: UnmatchedDocumentReviewItem[];
  automatic_confirmed_links: ConfirmedLinkSummary[];
  human_confirmed_links: ConfirmedLinkSummary[];
  pending_candidates: CandidateLinkItem[];
  rejected_candidates: RejectedCandidateSummary[];
  decision_history: ReviewDecisionRecord[];
  warnings: string[];
}

export interface ReviewDecisionInput {
  candidate_id: string;
  action: ReviewAction;
  rationale?: string | null;
  reviewer?: ReviewerContext | null;
}

export interface ReviewDecisionRequest {
  matching_response: MatchingResponse;
  existing_decisions: ReviewDecisionRecord[];
  decision: ReviewDecisionInput;
  expected_state_fingerprint?: string | null;
  expected_matching_fingerprint?: string | null;
}

export interface ReviewDecisionResponse {
  schema_version: string;
  applied_decision: ReviewDecisionRecord;
  affected_transaction_ids: string[];
  matching_state_fingerprint: string;
  review_state_fingerprint: string;
  review_queue: ReviewQueueResponse;
  decision_history: ReviewDecisionRecord[];
  updated_matching: MatchingResponse;
  evidence_graph: TransactionEvidenceGraph;
  reconciliation_report: ReconciliationReport;
}
