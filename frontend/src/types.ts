export interface BrandingConfig {
  app_name: string;
  app_short_name: string;
  app_subtitle: string;
  app_version: string;
  logo_text: string;
  copyright_text: string;
  export_header: string;
  institution_name: string;
}

export interface PrivacyStatus {
  level: "offline" | "local_llm" | "cloud_schema_only";
  label: string;
  data_leaves_machine: boolean;
}

export interface LLMSettingsView {
  mode: "offline" | "ollama" | "openai";
  api_base_url: string;
  model_name: string;
  timeout_seconds: number;
  api_key_configured: boolean;
  api_key_masked: string;
}

export interface SystemInfo {
  branding: BrandingConfig;
  python_engine: { name: string; version: string; libraries: Record<string, string> };
  r_engine: { available: boolean; rscript_path: string | null; version: string | null };
  nist_certified: boolean;
  nist_reference: string;
  llm_settings: LLMSettingsView;
  privacy_status: PrivacyStatus;
}

export type UiMode = "ai_flow" | "pro_workbench";

export type MenuGroup =
  | "baseline"
  | "comparison"
  | "contingency"
  | "correlation_regression";

export type WorkbenchModule =
  | "data_qc"
  | "baseline"
  | "comparison"
  | "contingency"
  | "correlation_regression"
  | "protocol_catalog";

export type ScaleOverride = "continuous" | "nominal" | "ordinal";

export interface ProtocolItem {
  id: string;
  method: string;
  title_zh: string;
  category: string;
  menu_group: MenuGroup;
  description: string;
  normality_checked: boolean;
  variance: string;
  posthoc: string;
  effect_size: string;
  alpha: number;
  required_roles: string[];
  supports_alternative: boolean;
  alternative_note: string;
  supports_ci_level: boolean;
  supports_positive_label: boolean;
  supports_reference_levels: boolean;
  dual_engine: boolean;
  is_clinical_core: boolean;
}

export interface ColumnProfile {
  name: string;
  label: string;
  dtype: string;
  inferred_role:
    | "continuous_normal"
    | "continuous_skewed"
    | "binary"
    | "categorical"
    | "identifier"
    | "mixed_warning";
  non_null_count: number;
  missing_count: number;
  missing_rate: number;
  unique_count: number;
  shapiro_p: number | null;
  summary_text: string;
  categories: string[];
  is_sensitive_candidate: boolean;
}

export interface DatasetProfile {
  row_count: number;
  col_count: number;
  total_missing_cells: number;
  overall_missing_rate: number;
  columns: ColumnProfile[];
  sensitive_columns: string[];
  warnings: string[];
}

export interface SuggestedAnalysis {
  id: string;
  title: string;
  summary: string;
  tag: string;
  query_text: string;
  plan: PlanRecommendation;
}

export interface DatasetPayload {
  dataset_id: string;
  filename: string;
  file_format: string;
  encoding: string | null;
  dataset_hash: string;
  row_count: number;
  col_count: number;
  columns: string[];
  variable_labels: Record<string, string>;
  cleaning_report: {
    missing_tokens_replaced?: Record<string, number>;
    total_missing_tokens_replaced?: number;
    detected_potential_missing_codes?: Record<string, Record<string, number>>;
    custom_missing_codes?: string[];
    mixed_type_columns?: Array<{
      column: string;
      numeric_ratio: number;
      invalid_count: number;
      invalid_samples: string[];
    }>;
  };
  warnings: string[];
  profile: DatasetProfile;
  preview_rows: Array<Record<string, string | number | boolean | null>>;
  privacy_applied: boolean;
  privacy_mode: string;
  masked_columns: string[];
  scale_overrides: Record<string, ScaleOverride>;
  suggested_analyses?: SuggestedAnalysis[];
}

export interface PlanRecommendation {
  status: "ready" | "needs_more_info";
  planner_source: "llm_ollama" | "llm_openai" | "offline_wizard";
  fallback_reason: string;
  recommended_protocol_id: string | null;
  protocol_title_zh: string;
  outcome: string | null;
  group: string | null;
  factor2: string | null;
  paired_by: string | null;
  predictors: string[];
  variables: string[];
  reason: string;
  rationale_zh?: string;
  alpha?: number;
  ci_level?: number;
  alternative?: "two-sided" | "less" | "greater";
  positive_label?: string | null;
  positive_event?: string | null;
  reference_levels?: Record<string, string>;
  scales?: Record<string, ScaleOverride>;
  source_badge?: string;
  assumptions_to_check: string[];
  alternatives: string[];
  confidence: number;
  requires_human_review: boolean;
  privacy_audit: Record<string, unknown>;
}

export interface DecisionStep {
  stage: string;
  check_name: string;
  statistic: number | null;
  p_value: number | null;
  passed: boolean | null;
  decision: string;
}

export interface CrossEngineComparison {
  path: string;
  python_value: number | null;
  r_value: number | null;
  kind: string;
  passed: boolean;
  detail: string;
}

export interface CrossEngineSummary {
  enabled: boolean;
  r_available: boolean;
  supported: boolean;
  passed: boolean | null;
  fallback_to_python?: boolean;
  r_version?: string;
  message?: string;
  total_comparisons: number;
  failed_count?: number;
  max_continuous_rel_diff?: number;
  max_pvalue_abs_diff?: number;
  max_diff_text?: string;
  comparisons: CrossEngineComparison[];
}

export interface ThreeLineTableData {
  title: string;
  headers: string[];
  rows: string[][];
  footnotes: string[];
  caption: string;
}

export interface ExecuteResponse {
  run_id: string;
  analysis_id: string;
  dataset_hash: string;
  timestamp: string;
  review: {
    recommended_protocol_id: string;
    final_protocol_id: string;
    action: "accept" | "override";
    reason: string;
  };
  result: {
    protocol_id: string;
    method: string;
    engine: { name: string; version: string; libraries: Record<string, string> };
    statistics: Record<string, unknown>;
    p_values: Record<string, unknown>;
    effect_size: Record<string, number>;
    assumptions: Array<{
      name: string;
      passed: boolean | null;
      statistic: number | null;
      p_value: number | null;
      detail: string;
    }>;
    decision_trace: DecisionStep[];
    warnings: string[];
    parameters: Record<string, unknown>;
    metadata: Record<string, unknown>;
  };
  three_line_table: ThreeLineTableData;
  narrative: {
    methods_section: string;
    results_section: string;
    decision_note: string;
    full_text: string;
  };
  cross_engine_summary: CrossEngineSummary | null;
  audit_record?: Record<string, unknown>;
  audit_markdown?: string;
  figure_urls: Record<string, string>;
  export_docx_url: string;
  export_bundle_url: string;
}
