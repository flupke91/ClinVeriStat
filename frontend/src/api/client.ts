import type {
  BrandingConfig,
  DatasetPayload,
  ExecuteResponse,
  LLMSettingsView,
  PlanRecommendation,
  PrivacyStatus,
  ProtocolItem,
  ScaleOverride,
  SystemInfo,
} from "../types";

async function handleJson<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let message = `请求失败 (${resp.status})`;
    try {
      const body = await resp.json();
      if (body?.detail) message = String(body.detail);
    } catch {
      // ignore parse errors
    }
    throw new Error(message);
  }
  return resp.json() as Promise<T>;
}

export async function fetchBranding(): Promise<BrandingConfig> {
  return handleJson(await fetch("/api/branding"));
}

export async function fetchSystemInfo(): Promise<SystemInfo> {
  return handleJson(await fetch("/api/system/info"));
}

export async function fetchProtocols(): Promise<{ protocols: ProtocolItem[]; total: number }> {
  return handleJson(await fetch("/api/protocols"));
}

export async function uploadDataset(
  file: File,
  customMissingCodes = ""
): Promise<DatasetPayload> {
  const form = new FormData();
  form.append("file", file);
  form.append("treat_999_as_missing", "false");
  form.append("custom_missing_codes", customMissingCodes);
  return handleJson(await fetch("/api/datasets/upload", { method: "POST", body: form }));
}

export async function updateDatasetMissingCodes(
  datasetId: string,
  enabled: boolean,
  codes: string[]
): Promise<DatasetPayload> {
  return handleJson(
    await fetch(`/api/datasets/${datasetId}/missing-codes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled, codes }),
    })
  );
}

export async function updateDatasetScales(
  datasetId: string,
  scaleOverrides: Record<string, ScaleOverride>
): Promise<DatasetPayload> {
  return handleJson(
    await fetch(`/api/datasets/${datasetId}/scales`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scale_overrides: scaleOverrides }),
    })
  );
}

export async function loadDemoDataset(): Promise<DatasetPayload> {
  return handleJson(await fetch("/api/datasets/demo", { method: "POST" }));
}

export async function togglePrivacy(
  datasetId: string,
  enabled: boolean,
  mode: "redact" | "hash" = "redact",
  columns: string[] = []
): Promise<DatasetPayload> {
  return handleJson(
    await fetch(`/api/datasets/${datasetId}/privacy`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled, mode, columns }),
    })
  );
}

export async function recommendPlan(
  datasetId: string,
  userInput: string
): Promise<PlanRecommendation> {
  return handleJson(
    await fetch("/api/planner/recommend", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dataset_id: datasetId, user_input: userInput }),
    })
  );
}

export async function executeAnalysis(payload: {
  dataset_id: string;
  user_input: string;
  recommended_protocol_id: string | null;
  final_protocol_id: string;
  outcome: string;
  group: string | null;
  factor2?: string | null;
  paired_by?: string | null;
  predictors: string[];
  variables: string[];
  positive_label?: string | null;
  reference_label?: string | null;
  reference_levels?: Record<string, string>;
  scale_overrides?: Record<string, ScaleOverride>;
  alpha: number;
  ci_level?: number | null;
  alternative?: "two-sided" | "less" | "greater";
  review_reason: string;
  cross_validate_r: boolean;
  generate_figure: boolean;
}): Promise<ExecuteResponse> {
  return handleJson(
    await fetch("/api/analysis/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function updateLLMSettings(payload: {
  mode: "offline" | "ollama" | "openai";
  api_base_url: string;
  api_key: string | null;
  model_name: string;
}): Promise<{
  llm_settings: LLMSettingsView;
  privacy_status: PrivacyStatus;
  persisted?: boolean;
}> {
  return handleJson(
    await fetch("/api/settings/llm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function testLLMConnection(): Promise<{
  ok: boolean;
  mode: string;
  message: string;
  models: string[];
  latency_ms?: number;
  probe_method?: string;
  normalized_base_url?: string;
}> {
  return handleJson(await fetch("/api/settings/llm/test", { method: "POST" }));
}
