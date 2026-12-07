export const DOCUMENT_ROLES = [
  "schedule",
  "report",
  "drawing",
  "gad",
  "boq",
  "estimate",
  "survey",
  "investigation",
  "supporting",
] as const;

export type DocumentRole = (typeof DOCUMENT_ROLES)[number];

export const MEMBER_ROLES = ["owner", "analyst", "reviewer", "regulatory_curator"] as const;
export type MemberRole = (typeof MEMBER_ROLES)[number];
export type ProjectRole = MemberRole;

export const SUPPORTED_UNITS = [
  "mm",
  "cm",
  "m",
  "km",
  "m²",
  "m³",
  "m2",
  "m3",
  "kg",
  "t",
  "%",
  "°",
  "MPa",
  "kN",
] as const;

export type FactUnit = (typeof SUPPORTED_UNITS)[number];

export type Account = {
  id: string;
  username: string;
};

export type Project = {
  id: string;
  name: string;
  roles?: ProjectRole[];
};

export type Coverage = {
  documents: number;
  pages: number;
  pending: number;
  extracted: number;
  needs_review: number;
  failed: number;
};

export type Revision = {
  id: string;
  project_id?: string;
  parent_revision_id?: string | null;
  label: string;
  created_at?: string;
  sealed_at: string | null;
  manifest_sha256: string | null;
  parser_version?: string | null;
  coverage?: Coverage;
};

export type SourceDocument = {
  id: string;
  revision_id?: string;
  source_sha256: string;
  filename: string;
  role: DocumentRole | string;
  byte_size: number;
  pages?: number;
};

export type PageStatus = "pending" | "extracted" | "needs_review" | "failed";

export type PageRecord = {
  document_id?: string;
  page_index: number;
  printed_label: string;
  rotation: number;
  status: PageStatus | string;
  issue: string | null;
  evidence_id: string;
};

export type ReviewPage = PageRecord & {
  filename: string;
  role?: string;
};

export type EvidenceKind = "page" | "passage" | "table_cell" | "drawing_callout" | "section";
export type ExtractionMethod = "inventory" | "pdf_text" | "pdf_table" | "ocr" | "docling";

export type EvidenceSummary = {
  id: string;
  revision_id?: string;
  document_id?: string;
  page_index?: number;
  kind: EvidenceKind | string;
  method: ExtractionMethod | string;
  raw_text: string | null;
  region?: [number, number, number, number] | null;
};

export type AnchorDetail = {
  id: string;
  revision_id?: string;
  document_id?: string;
  kind: EvidenceKind | string;
  method?: ExtractionMethod | string;
  raw_text?: string | null;
  page_index: number;
  printed_label: string;
  rotation?: number;
  status?: string;
  issue?: string | null;
  content_url: string;
  filename: string;
  source_sha256?: string;
  region: [number, number, number, number] | null;
  facts?: Array<{ id: string; current_version: number }>;
};

export type FactVersion = {
  revision_id: string;
  fact_id: string;
  version: number;
  raw_value: string;
  normalized_value: string;
  unit: FactUnit | string;
  created_at: string;
  evidence_ids: string[];
};

export type CorrectionEvent = {
  id: string;
  fact_id: string;
  prior_version: number;
  new_version: number;
  reviewer_id: string;
  reason: string;
  created_at: string;
};

export type FactHistory = {
  id: string;
  revision_id: string;
  current_version: number;
  versions: FactVersion[];
  events: CorrectionEvent[];
};

export type CorrectionPayload = {
  expected_version: number;
  raw_value: string;
  normalized_value: string;
  unit: FactUnit | string;
  evidence_ids: string[];
  reason: string;
};

/* --------------------------------------------------------------------------
 * Analysis and linked evidence API types (docs/API_CONTRACT.md)
 * Rendered strictly from real backend responses without client-side mocks.
 * -------------------------------------------------------------------------- */

export type ObservationSeverity = "Critical" | "Major" | "Minor" | "Advisory";
export type ObservationStatus = "pending" | "confirmed" | "amended" | "dismissed" | "agreed";
export type OfficerDecision = "confirm" | "amend" | "dismiss";

export type AnalysisRun = {
  id: string;
  revision_id: string;
  rule_pack_version: string;
  corpus_version: string;
  status: string;
  stage?: string | null;
  counts?: Record<string, number>;
  coverage?: Record<string, unknown>;
  errors?: Array<{ code?: string; detail: string; resource?: string }>;
  created_at?: string;
  completed_at?: string | null;
  engineering_date?: string | null;
  regulatory_version?: string | null;
  impact_summary?: { totals: Record<string, string>; priced?: number; unpriced?: number; overlap?: number } | null;
};

export type ImpactEstimate = {
  currency: string;
  signed_exposure: string | null;
  candidate_quantity: string | null;
  boq_quantity: string | null;
  unit: string | null;
  unit_rate: string | null;
  rate_source: string | null;
  assumptions: string[];
  direction: string | null;
  pricing_status: "priced" | "unpriced" | "adjusted" | string;
  overlap_group: string | null;
  approved_adjustment?: string | null;
};

export type ObservationEvidenceLink = {
  evidence_id: string;
  role: "observed" | "comparator" | "requirement" | string;
  label?: string | null;
  raw_value?: string | null;
  effective_from?: string;
  effective_to?: string | null;
  applicability?: string;
  document_role?: string;
};

export type ObservationSummary = {
  id: string;
  run_id?: string;
  issue_key: string;
  title: string;
  deficiency?: string;
  severity: ObservationSeverity;
  status: ObservationStatus;
  rule_code?: string | null;
  clause_ref?: string | null;
  alignment?: string | null;
  carriageway?: string | null;
  station_label?: string | null;
  structure_key?: string | null;
  observed_value?: string | null;
  comparator_value?: string | null;
  suggested_action?: string | null;
  current_version: number;
  evidence_ids: string[];
  evidence_links?: ObservationEvidenceLink[];
  impact?: ImpactEstimate | null;
};

export type ObservationReviewEvent = {
  id: string;
  observation_id: string;
  decision: OfficerDecision | string;
  reason: string;
  amendments?: Record<string, unknown> | null;
  prior_version: number;
  new_version: number;
  reviewer_id?: string;
  reviewer_username?: string;
  created_at?: string;
};

export type ReviewQueueResponse = {
  items: Array<ObservationSummary & { revision_id: string; revision_label: string; run_created_at: string }>;
  total: number;
  offset: number;
  next_offset: number | null;
};

export type ObservationDetail = ObservationSummary & {
  rule_version?: string | null;
  applicability_basis?: string | null;
  rule_approvals?: Array<{ approval_id: string; rule_code: string; version: number; approved_at: string; reason: string }>;
  compared_facts?: Array<{
    fact_id: string;
    role: string;
    raw_value: string;
    normalized_value: string;
    unit: string;
    evidence_ids: string[];
  }>;
  reviews?: ObservationReviewEvent[];
};

export type GraphNode = {
  id: string;
  label: string;
  kind: "structure" | "schedule_row" | "drawing" | "boq_item" | "observation" | "clause" | string;
  status?: "confirmed" | "unresolved" | "ambiguous" | string;
  evidence_id?: string | null;
  evidence_ids?: string[];
  observation_id?: string | null;
  impact?: ImpactEstimate | null;
  metadata?: Record<string, string | number | boolean | null>;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  label: string;
  match_basis?: string | null;
  status?: "confirmed" | "unresolved" | "ambiguous" | string;
  evidence_id?: string | null;
  evidence_ids?: string[];
};

export type LinkedPage = { offset: number; next_offset: number | null };

export type GraphResponse = {
  revision_id: string;
  run_id: string | null;
  stale?: boolean;
  coverage_note?: string | null;
  nodes: GraphNode[];
  edges: GraphEdge[];
  structures: GraphNode[];
  next_structure_offset: number | null;
} & LinkedPage;

export type ChainageMarker = {
  id: string;
  alignment: string;
  carriageway: string;
  station_label: string;
  start_m: number | string | null;
  end_m?: number | string | null;
  kind: "structure" | "observation" | "equation" | string;
  label: string;
  severity?: ObservationSeverity | null;
  unresolved_equation?: boolean;
  evidence_id?: string | null;
  observation_id?: string | null;
  impact?: ImpactEstimate | null;
  review_status?: string | null;
  page_issue?: string | null;
  unresolved_location?: boolean;
  evidence_ids?: string[];
  source_sha256?: string;
  filename?: string;
  printed_page?: string;
};

export type ChainageResponse = {
  revision_id: string;
  run_id: string | null;
  alignments: string[];
  markers: ChainageMarker[];
  coverage_note?: string | null;
} & LinkedPage;

export type DiffItem = {
  id: string;
  category: "added" | "changed" | "persisted" | "potentially_resolved" | "page_moved" | string;
  entity_key: string;
  field?: string | null;
  base_value?: string | null;
  target_value?: string | null;
  base_evidence_id?: string | null;
  target_evidence_id?: string | null;
  base_evidence_ids?: string[];
  target_evidence_ids?: string[];
  observation_id?: string | null;
  note?: string | null;
};

export type RevisionDiffResponse = {
  base_revision_id: string;
  target_revision_id: string;
  target_run_id: string | null;
  coverage_warning?: string | null;
  ruleset_changed?: boolean;
  items: DiffItem[];
} & LinkedPage;

export type ExportJob = {
  id: string;
  run_id: string;
  scope: "reviewed" | "draft" | string;
  status: string;
  content_url?: string | null;
  created_at?: string;
};
