const NEGATIVE_ZH_PREFIXES = ["未", "无", "非", "不", "否", "正常", "阴性"];
const NEGATIVE_EN_RE = /^(?:no(?:\b|[_-]|$)|none\b|negative\b|false\b|0$)/i;

const ROLE_LABELS_ZH: Record<string, string> = {
  group: "分组变量",
  outcome: "结局变量",
  factor2: "第二因子",
  paired_by: "配对标识",
  predictors: "自变量/协变量",
};

function isNegativeLabel(label: string): boolean {
  const normalized = label.trim();
  return (
    NEGATIVE_ZH_PREFIXES.some((prefix) => normalized.startsWith(prefix)) ||
    NEGATIVE_EN_RE.test(normalized)
  );
}

/**
 * Resolve default binary positive outcome (=1) consistently with backend
 * (`python_engine.py::_run_logistic_regression` & `r_engine/run_analysis.R`).
 * Uses word-boundary matching for English "no" so labels like "Node_positive" are safe.
 */
export function resolveDefaultPositiveLabel(levels: string[]): string {
  if (levels.length !== 2) return levels[levels.length - 1] ?? "";
  const [a, b] = levels;
  const aNeg = isNegativeLabel(a);
  const bNeg = isNegativeLabel(b);
  if (bNeg && !aNeg) return a;
  if (aNeg && !bNeg) return b;
  if (a.trim() === "0" && b.trim() === "1") return b;
  if (a.trim() === "1" && b.trim() === "0") return a;
  return b;
}

/**
 * Compute linked two-sided CI level aligned with the hypothesis test direction:
 * - two-sided test at α -> 1 - α
 * - one-sided test at α -> 1 - 2α (so significant one-sided P < α matches CI excluding null)
 */
export function computeLinkedCiLevel(
  alpha: number,
  alternative: "two-sided" | "less" | "greater"
): number {
  const raw = alternative === "two-sided" ? 1 - alpha : 1 - 2 * alpha;
  return Number(Math.min(0.9999, Math.max(0.5, raw)).toFixed(4));
}

export function getMissingRequiredRoles(
  protocol: { required_roles: string[] } | null,
  draft: {
    group: string;
    outcome: string;
    factor2: string;
    paired_by: string;
    predictors: string[];
  }
): string[] {
  if (!protocol) return ["统计协议"];
  const missing: string[] = [];
  for (const role of protocol.required_roles) {
    if (role === "group" && !draft.group) missing.push(ROLE_LABELS_ZH.group);
    else if (role === "outcome" && !draft.outcome) missing.push(ROLE_LABELS_ZH.outcome);
    else if (role === "factor2" && !draft.factor2) missing.push(ROLE_LABELS_ZH.factor2);
    else if (role === "paired_by" && !draft.paired_by) missing.push(ROLE_LABELS_ZH.paired_by);
    else if (role === "predictors" && draft.predictors.length === 0) {
      missing.push(ROLE_LABELS_ZH.predictors);
    }
  }
  return missing;
}

export type TestAlternative = "two-sided" | "less" | "greater";

export function isCorrelationMethod(method: string | undefined | null): boolean {
  return (
    method === "auto_correlation" ||
    method === "pearson_correlation" ||
    method === "spearman_correlation"
  );
}

export function getGroupLevelCount(
  dataset: {
    profile: {
      columns: Array<{ name: string; categories?: string[]; unique_count?: number }>;
    };
  } | null,
  colName: string
): number {
  if (!dataset || !colName) return 0;
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (!prof) return 0;
  if (prof.categories && prof.categories.length > 0) return prof.categories.length;
  return prof.unique_count ?? 0;
}

/**
 * Resolve the effective hypothesis direction consistently across PlanConfirmCard,
 * ExpertTuningDrawer, OrderConfigPane, and handleExecute (N01).
 */
export function resolveEffectiveAlternative(
  protocol: { method?: string; supports_alternative?: boolean } | null,
  groupLevelCount: number,
  draftAlternative: TestAlternative
): TestAlternative {
  if (!protocol?.supports_alternative) return "two-sided";
  if (isCorrelationMethod(protocol.method)) return draftAlternative;
  if (groupLevelCount === 2 || groupLevelCount === 0) return draftAlternative;
  return "two-sided";
}

export function buildExecutionParams(
  protocol: { method?: string; supports_alternative?: boolean } | null,
  dataset: {
    profile: {
      columns: Array<{ name: string; categories?: string[]; unique_count?: number }>;
    };
  } | null,
  draft: {
    group: string;
    alpha: number;
    ci_level: number;
    ci_linked: boolean;
    alternative: TestAlternative;
  }
): {
  groupLevelCount: number;
  altSupported: boolean;
  effectiveAlternative: TestAlternative;
  effectiveCiLevel: number;
} {
  const groupLevelCount = getGroupLevelCount(dataset, draft.group);
  const altSupported =
    Boolean(protocol?.supports_alternative) &&
    (isCorrelationMethod(protocol?.method) || groupLevelCount === 2 || groupLevelCount === 0);
  const effectiveAlternative = resolveEffectiveAlternative(
    protocol,
    groupLevelCount,
    draft.alternative
  );
  const effectiveCiLevel = draft.ci_linked
    ? computeLinkedCiLevel(draft.alpha, effectiveAlternative)
    : draft.ci_level;
  return {
    groupLevelCount,
    altSupported,
    effectiveAlternative,
    effectiveCiLevel,
  };
}

export function formatRVersionLabel(rawVersion: string | undefined | null): string {
  if (!rawVersion) return "R";
  const match = rawVersion.match(/\d+\.\d+\.\d+/);
  return match ? `R ${match[0]}` : "R";
}
