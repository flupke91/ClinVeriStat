import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Play, X } from "lucide-react";
import {
  buildExecutionParams,
  computeLinkedCiLevel,
  getGroupLevelCount,
  resolveDefaultPositiveLabel,
  resolveEffectiveAlternative,
} from "../utils/clinicalDefaults";
import type {
  DatasetPayload,
  PlanRecommendation,
  ProtocolItem,
  ScaleOverride,
  WorkbenchModule,
} from "../types";

export interface AnalysisOrderDraft {
  final_protocol_id: string;
  group: string;
  factor2: string;
  paired_by: string;
  outcome: string;
  predictors: string[];
  variables: string[];
  alpha: number;
  ci_linked: boolean;
  ci_level: number;
  alternative: "two-sided" | "less" | "greater";
  positive_label: string;
  reference_levels: Record<string, string>;
  review_reason: string;
  cross_validate_r: boolean;
}

interface OrderConfigPaneProps {
  activeModule: WorkbenchModule;
  protocols: ProtocolItem[];
  dataset: DatasetPayload | null;
  rAvailable: boolean;
  cdssInput: string;
  cdssLoading: boolean;
  recommendation: PlanRecommendation | null;
  draft: AnalysisOrderDraft;
  executing: boolean;
  onCdssInputChange: (v: string) => void;
  onRunCdssMatch: () => void;
  onApplyRecommendation: () => void;
  onDismissRecommendation: () => void;
  onChangeDraft: (updater: (prev: AnalysisOrderDraft) => AnalysisOrderDraft) => void;
  onExecute: () => void;
}

function getColumnLevels(
  dataset: DatasetPayload | null,
  colName: string
): string[] {
  if (!dataset || !colName) return [];
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (prof?.categories && prof.categories.length > 0) {
    return [...prof.categories].sort();
  }
  const seen = new Set<string>();
  for (const row of dataset.preview_rows) {
    const val = row[colName];
    if (val !== null && val !== undefined && String(val) !== "") {
      seen.add(String(val));
    }
  }
  return Array.from(seen).sort();
}

function isColumnCategorical(
  dataset: DatasetPayload | null,
  colName: string
): boolean {
  if (!dataset || !colName) return false;
  const ov: ScaleOverride | undefined = dataset.scale_overrides?.[colName];
  if (ov === "nominal" || ov === "ordinal") return true;
  if (ov === "continuous") return false;
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (!prof) return false;
  return prof.inferred_role === "binary" || prof.inferred_role === "categorical";
}

export function OrderConfigPane({
  activeModule,
  protocols,
  dataset,
  rAvailable,
  cdssInput,
  cdssLoading,
  recommendation,
  draft,
  executing,
  onCdssInputChange,
  onRunCdssMatch,
  onApplyRecommendation,
  onDismissRecommendation,
  onChangeDraft,
  onExecute,
}: OrderConfigPaneProps) {
  const [advOpen, setAdvOpen] = useState(false);

  const visibleProtocols = useMemo(() => {
    if (
      activeModule === "baseline" ||
      activeModule === "comparison" ||
      activeModule === "contingency" ||
      activeModule === "correlation_regression"
    ) {
      return protocols.filter((p) => p.menu_group === activeModule);
    }
    return protocols;
  }, [activeModule, protocols]);

  const activeProtocol = useMemo(
    () =>
      protocols.find((p) => p.id === draft.final_protocol_id) ??
      visibleProtocols[0] ??
      protocols[0] ??
      null,
    [protocols, visibleProtocols, draft.final_protocol_id]
  );

  const usableCols = useMemo(
    () =>
      (dataset?.profile.columns ?? []).filter((c) => !c.is_sensitive_candidate),
    [dataset]
  );

  const requiredRoles = activeProtocol?.required_roles ?? [];
  const needsGroup = requiredRoles.includes("group");
  const needsFactor2 = requiredRoles.includes("factor2");
  const needsPairedBy = requiredRoles.includes("paired_by");
  const needsOutcome = requiredRoles.includes("outcome");
  const needsPredictors = requiredRoles.includes("predictors");
  const needsVariables = requiredRoles.includes("variables");
  const isCorrProtocol =
    activeProtocol?.method === "auto_correlation" ||
    activeProtocol?.method === "pearson_correlation" ||
    activeProtocol?.method === "spearman_correlation";
  const isLogistic = activeProtocol?.method === "logistic_regression";
  const isLinear = activeProtocol?.method === "linear_regression";
  const isChi2 = activeProtocol?.method === "chi_square_fisher";
  const isTable1 = activeProtocol?.method === "table_one";

  const groupLevels = useMemo(
    () => getColumnLevels(dataset, draft.group),
    [dataset, draft.group]
  );
  const outcomeLevels = useMemo(
    () => getColumnLevels(dataset, draft.outcome),
    [dataset, draft.outcome]
  );

  const isTwoGroup = groupLevels.length === 2;
  const resolvedRefGroup = useMemo(() => {
    if (!isTwoGroup) return "";
    const manual = draft.reference_levels[draft.group];
    if (manual && groupLevels.includes(manual)) return manual;
    return groupLevels[1];
  }, [isTwoGroup, draft.reference_levels, draft.group, groupLevels]);

  const resolvedTargetGroup = useMemo(() => {
    if (!isTwoGroup) return "";
    return groupLevels.find((l) => l !== resolvedRefGroup) ?? groupLevels[0];
  }, [isTwoGroup, groupLevels, resolvedRefGroup]);

  const { altSupported, effectiveAlternative } = buildExecutionParams(
    activeProtocol,
    dataset,
    draft
  );

  const categoricalPredictors = useMemo(() => {
    if (!isLogistic && !isLinear) return [];
    return draft.predictors.filter((p) => isColumnCategorical(dataset, p));
  }, [isLogistic, isLinear, draft.predictors, dataset]);

  const resolvedPositive = useMemo(() => {
    if (outcomeLevels.length !== 2) return "";
    if (draft.positive_label && outcomeLevels.includes(draft.positive_label)) {
      return draft.positive_label;
    }
    return resolveDefaultPositiveLabel(outcomeLevels);
  }, [outcomeLevels, draft.positive_label]);

  const resolvedControl = useMemo(() => {
    if (outcomeLevels.length !== 2) return "";
    return outcomeLevels.find((l) => l !== resolvedPositive) ?? "";
  }, [outcomeLevels, resolvedPositive]);

  const linkedCi = computeLinkedCiLevel(draft.alpha, effectiveAlternative);
  const effectiveCiPct = Math.round(
    (draft.ci_linked ? linkedCi : draft.ci_level) * 100
  );

  const canExecute = Boolean(
    dataset &&
      activeProtocol &&
      (!needsGroup || draft.group) &&
      (!needsOutcome || draft.outcome) &&
      (!needsFactor2 || draft.factor2) &&
      (!needsPairedBy || draft.paired_by) &&
      (!needsPredictors || draft.predictors.length > 0)
  );

  return (
    <section className="flex w-[324px] shrink-0 flex-col border-r border-[#C9D3DF] bg-white">
      {/* Pane Header */}
      <div className="flex h-[32px] shrink-0 items-center justify-between border-b border-[#C9D3DF] bg-[#EDF2F7] px-2.5">
        <span className="text-[12px] font-semibold text-[#124076]">
          统计医嘱与参数配置
        </span>
        {activeProtocol ? (
          <span className="font-mono text-[10.5px] text-[#475569]">
            {activeProtocol.dual_engine ? "Py+R 双引擎" : "Py 单引擎汇总"}
          </span>
        ) : null}
      </div>

      {/* Scrollable Order Form */}
      <div className="his-scroll flex-1 space-y-3 overflow-y-auto p-2.5">
        {/* Single-line Constrained CDSS Method Matcher */}
        <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F5F7FA] p-2">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-[11px] font-semibold text-[#334155]">
              受约束 CDSS 方法辅助匹配
            </span>
            <span className="text-[10px] text-[#64748B]">仅传字段画像</span>
          </div>
          <div className="flex gap-1.5">
            <input
              type="text"
              value={cdssInput}
              onChange={(e) => onCdssInputChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && dataset && cdssInput.trim()) {
                  onRunCdssMatch();
                }
              }}
              placeholder="如：比较两组住院总费用"
              className="h-[26px] min-w-0 flex-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px] outline-none focus:border-[#16599C]"
            />
            <button
              type="button"
              disabled={!dataset || !cdssInput.trim() || cdssLoading}
              onClick={onRunCdssMatch}
              className="h-[26px] shrink-0 rounded-[2px] border border-[#16599C] bg-white px-2 text-[11.5px] font-medium text-[#16599C] hover:bg-[#EDF2F7] disabled:opacity-45"
            >
              {cdssLoading ? "匹配中" : "方法匹配"}
            </button>
          </div>
          {recommendation && recommendation.recommended_protocol_id ? (
            <div className="mt-2 rounded-[2px] border border-[#B45309]/40 bg-[#fffbeb] px-2 py-1.5 text-[11px] text-[#78350F]">
              <div className="flex items-center justify-between gap-1">
                <span className="font-semibold">
                  推荐：{recommendation.protocol_title_zh}
                </span>
                <span className="shrink-0 rounded-[2px] border border-[#B45309]/40 bg-white px-1 text-[10px] font-semibold text-[#B45309]">
                  待人工复核
                </span>
              </div>
              <div className="mt-0.5 text-[10.5px] text-[#92400E]">
                {recommendation.reason}
              </div>
              <div className="mt-1.5 flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={onApplyRecommendation}
                  className="rounded-[2px] bg-[#16599C] px-2 py-0.5 text-[10.5px] font-medium text-white hover:bg-[#0F467E]"
                >
                  采纳至表单
                </button>
                <button
                  type="button"
                  onClick={onDismissRecommendation}
                  className="rounded-[2px] border border-[#C9D3DF] bg-white px-2 py-0.5 text-[10.5px] text-[#475569] hover:bg-[#F5F7FA]"
                >
                  忽略
                </button>
              </div>
            </div>
          ) : null}
        </div>

        {/* Protocol Selector */}
        <div>
          <label className="mb-1 block text-[11.5px] font-semibold text-[#334155]">
            统计协议（Protocol）
          </label>
          <select
            value={draft.final_protocol_id}
            onChange={(e) =>
              onChangeDraft((prev) => ({
                ...prev,
                final_protocol_id: e.target.value,
                alternative: "two-sided",
              }))
            }
            className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] font-medium text-[#0F172A] outline-none focus:border-[#16599C]"
          >
            {visibleProtocols.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title_zh}
              </option>
            ))}
          </select>
          {activeProtocol ? (
            <div className="mt-1 rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-2 py-1 text-[11px] text-[#475569]">
              <span className="font-mono text-[10.5px] text-[#124076]">
                {activeProtocol.id}
              </span>
              <span className="mx-1.5 text-[#94A3B8]">|</span>
              <span>{activeProtocol.description}</span>
            </div>
          ) : null}
        </div>

        {/* Standardized Variable Role Slots */}
        <div className="space-y-2.5 border-t border-[#DCE3EC] pt-2.5">
          <div className="text-[11.5px] font-semibold text-[#124076]">
            变量角色映射
          </div>

          {needsGroup ? (
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                分组变量（Grouping）
              </label>
              <select
                value={draft.group}
                onChange={(e) => {
                  const nextGroup = e.target.value;
                  const nextCount = getGroupLevelCount(dataset, nextGroup);
                  onChangeDraft((prev) => {
                    const nextAlt = resolveEffectiveAlternative(
                      activeProtocol,
                      nextCount,
                      prev.alternative
                    );
                    return {
                      ...prev,
                      group: nextGroup,
                      alternative: nextAlt,
                      ci_level: prev.ci_linked
                        ? computeLinkedCiLevel(prev.alpha, nextAlt)
                        : prev.ci_level,
                    };
                  });
                }}
                className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
              >
                <option value="">-- 请选择分组变量 --</option>
                {usableCols.map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          {needsFactor2 ? (
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                第二因子（Factor 2）
              </label>
              <select
                value={draft.factor2}
                onChange={(e) =>
                  onChangeDraft((prev) => ({ ...prev, factor2: e.target.value }))
                }
                className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
              >
                <option value="">-- 请选择第二因子 --</option>
                {usableCols.map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          {needsPairedBy ? (
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                配对标识（Paired ID）
              </label>
              <select
                value={draft.paired_by}
                onChange={(e) =>
                  onChangeDraft((prev) => ({ ...prev, paired_by: e.target.value }))
                }
                className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
              >
                <option value="">-- 请选择配对受试者 ID 列 --</option>
                {(dataset?.profile.columns ?? []).map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          {needsOutcome ? (
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                结局/因变量（Outcome / Dependent）
              </label>
              <select
                value={draft.outcome}
                onChange={(e) =>
                  onChangeDraft((prev) => ({
                    ...prev,
                    outcome: e.target.value,
                    positive_label: "",
                  }))
                }
                className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
              >
                <option value="">-- 请选择结局/因变量 --</option>
                {usableCols.map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          {needsPredictors ? (
            <div>
              <div className="mb-1 flex items-center justify-between">
                <label className="text-[11.5px] font-medium text-[#334155]">
                  自变量/协变量（Independent / Covariates）
                </label>
                {draft.predictors.length > 0 ? (
                  <button
                    type="button"
                    onClick={() =>
                      onChangeDraft((prev) => ({ ...prev, predictors: [] }))
                    }
                    className="text-[10.5px] text-[#64748B] hover:text-[#C03221]"
                  >
                    清空
                  </button>
                ) : null}
              </div>
              <select
                value=""
                onChange={(e) => {
                  const col = e.target.value;
                  if (!col) return;
                  onChangeDraft((prev) => {
                    if (isCorrProtocol) return { ...prev, predictors: [col] };
                    if (prev.predictors.includes(col)) return prev;
                    return { ...prev, predictors: [...prev.predictors, col] };
                  });
                }}
                className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
              >
                <option value="">
                  {isCorrProtocol ? "+ 选择配对相关变量 (X)" : "+ 添加自变量 / 协变量"}
                </option>
                {usableCols
                  .filter((c) => c.name !== draft.outcome)
                  .map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.name}
                    </option>
                  ))}
              </select>
              {draft.predictors.length > 0 ? (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {draft.predictors.map((col) => (
                    <span
                      key={col}
                      className="inline-flex items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-[#F5F7FA] px-1.5 py-0.5 text-[11px] text-[#1E293B]"
                    >
                      {col}
                      <button
                        type="button"
                        onClick={() =>
                          onChangeDraft((prev) => ({
                            ...prev,
                            predictors: prev.predictors.filter((p) => p !== col),
                          }))
                        }
                        className="text-[#64748B] hover:text-[#C03221]"
                        aria-label={`移除 ${col}`}
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="mt-1 text-[10.5px] text-[#64748B]">
                  可在左栏点击「协」按钮或通过上方下拉添加。
                </div>
              )}
            </div>
          ) : null}

          {needsVariables ? (
            <div>
              <div className="mb-1 flex items-center justify-between">
                <label className="text-[11.5px] font-medium text-[#334155]">
                  Table 1 纳入变量（留空则自动排除 PII 后全选）
                </label>
                {draft.variables.length > 0 ? (
                  <button
                    type="button"
                    onClick={() =>
                      onChangeDraft((prev) => ({ ...prev, variables: [] }))
                    }
                    className="text-[10.5px] text-[#64748B] hover:text-[#16599C]"
                  >
                    恢复全选
                  </button>
                ) : null}
              </div>
              {draft.variables.length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {draft.variables.map((col) => (
                    <span
                      key={col}
                      className="inline-flex items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-[#F5F7FA] px-1.5 py-0.5 text-[11px] text-[#1E293B]"
                    >
                      {col}
                      <button
                        type="button"
                        onClick={() =>
                          onChangeDraft((prev) => ({
                            ...prev,
                            variables: prev.variables.filter((v) => v !== col),
                          }))
                        }
                        className="text-[#64748B] hover:text-[#C03221]"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="rounded-[2px] border border-dashed border-[#C9D3DF] bg-[#F8FAFC] px-2 py-1 text-[11px] text-[#475569]">
                  当前自动纳入全部非敏感字段（可在左栏点「纳」自定义）。
                </div>
              )}
            </div>
          ) : null}
        </div>

        {/* Collapsible Advanced Statistical Parameters Accordion */}
        <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC]">
          <button
            type="button"
            onClick={() => setAdvOpen((v) => !v)}
            className="flex h-[30px] w-full items-center justify-between px-2.5 text-[11.5px] font-semibold text-[#124076] hover:bg-[#EDF2F7]"
          >
            <span>高级统计参数（α / CI / 检验方向 / 参照水平）</span>
            {advOpen ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
          </button>

          {advOpen ? (
            <div className="space-y-3 border-t border-[#C9D3DF] bg-white p-2.5 text-[11.5px]">
              {/* Significance level alpha */}
              <div>
                <label className="mb-1 block font-medium text-[#334155]">
                  检验水准 α（Significance Level）
                </label>
                <div className="flex items-center gap-1">
                  {[0.05, 0.01, 0.1].map((val) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() =>
                        onChangeDraft((prev) => ({
                          ...prev,
                          alpha: val,
                          ci_level: prev.ci_linked
                            ? computeLinkedCiLevel(val, prev.alternative)
                            : prev.ci_level,
                        }))
                      }
                      className={`h-[24px] rounded-[2px] border px-2 font-mono text-[11px] tabular-nums ${
                        Math.abs(draft.alpha - val) < 1e-6
                          ? "border-[#16599C] bg-[#16599C] text-white"
                          : "border-[#C9D3DF] bg-white text-[#334155] hover:bg-[#EDF2F7]"
                      }`}
                    >
                      {val.toFixed(2)}
                    </button>
                  ))}
                  <input
                    type="number"
                    step="0.001"
                    min="0.0001"
                    max="0.2"
                    value={draft.alpha}
                    onChange={(e) => {
                      const num = Number(e.target.value);
                      if (!Number.isFinite(num)) return;
                      const clamped = Math.min(0.2, Math.max(0.0001, num));
                      onChangeDraft((prev) => ({
                        ...prev,
                        alpha: clamped,
                        ci_level: prev.ci_linked
                          ? computeLinkedCiLevel(clamped, prev.alternative)
                          : prev.ci_level,
                      }));
                    }}
                    className="h-[24px] min-w-0 flex-1 rounded-[2px] border border-[#C9D3DF] bg-white px-1.5 font-mono text-[11px] tabular-nums outline-none focus:border-[#16599C]"
                    aria-label="自定义检验水准 alpha"
                  />
                </div>
              </div>

              {/* Confidence Interval Level */}
              {activeProtocol?.supports_ci_level ? (
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="font-medium text-[#334155]">
                      置信区间水平（CI = {effectiveCiPct}%）
                    </label>
                    <label className="flex items-center gap-1 text-[10.5px] text-[#475569]">
                      <input
                        type="checkbox"
                        checked={draft.ci_linked}
                        onChange={(e) =>
                          onChangeDraft((prev) => {
                            const effAlt = resolveEffectiveAlternative(
                              activeProtocol,
                              getGroupLevelCount(dataset, prev.group),
                              prev.alternative
                            );
                            return {
                              ...prev,
                              ci_linked: e.target.checked,
                              alternative: effAlt,
                              ci_level: e.target.checked
                                ? computeLinkedCiLevel(prev.alpha, effAlt)
                                : prev.ci_level,
                            };
                          })
                        }
                        className="rounded-[2px]"
                      />
                      与检验方向口径联动{effectiveAlternative !== "two-sided" ? " (1-2α)" : " (1-α)"}
                    </label>
                  </div>
                  <div className="flex gap-1">
                    {[0.9, 0.95, 0.99].map((ci) => {
                      const active = Math.abs((draft.ci_linked ? linkedCi : draft.ci_level) - ci) < 0.001;
                      return (
                        <button
                          key={ci}
                          type="button"
                          onClick={() =>
                            onChangeDraft((prev) => ({
                              ...prev,
                              ci_linked: false,
                              ci_level: ci,
                            }))
                          }
                          className={`h-[24px] flex-1 rounded-[2px] border font-mono text-[11px] tabular-nums ${
                            active
                              ? "border-[#16599C] bg-[#16599C] text-white"
                              : "border-[#C9D3DF] bg-white text-[#334155] hover:bg-[#EDF2F7]"
                          }`}
                        >
                          {Math.round(ci * 100)}% CI
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-2 py-1 text-[10.5px] text-[#64748B]">
                  当前协议不输出置信区间（CI），置信水平选项已停用。
                </div>
              )}

              {/* Two-group reference selection for unambiguous direction */}
              {needsGroup && isTwoGroup ? (
                <div>
                  <label className="mb-1 block font-medium text-[#334155]">
                    参照组（Reference）
                  </label>
                  <select
                    value={resolvedRefGroup}
                    onChange={(e) =>
                      onChangeDraft((prev) => ({
                        ...prev,
                        reference_levels: {
                          ...prev.reference_levels,
                          [draft.group]: e.target.value,
                        },
                      }))
                    }
                    className="h-[26px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px] outline-none focus:border-[#16599C]"
                  >
                    {groupLevels.map((lvl) => (
                      <option key={lvl} value={lvl}>
                        {lvl}（对照组/参照）
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}

              {/* Unambiguous Directional Alternative */}
              <div>
                <label className="mb-1 block font-medium text-[#334155]">
                  检验方向（Alternative Hypothesis）
                </label>
                <select
                  disabled={!altSupported}
                  value={altSupported ? draft.alternative : "two-sided"}
                  onChange={(e) => {
                    const nextAlt = e.target.value as "two-sided" | "less" | "greater";
                    onChangeDraft((prev) => ({
                      ...prev,
                      alternative: nextAlt,
                      ci_level: prev.ci_linked
                        ? computeLinkedCiLevel(prev.alpha, nextAlt)
                        : prev.ci_level,
                    }));
                  }}
                  className="h-[26px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px] outline-none focus:border-[#16599C] disabled:bg-[#F1F5F9] disabled:text-[#64748B]"
                >
                  {!altSupported ? (
                    <option value="two-sided">双侧检验 / 全模型检验</option>
                  ) : isCorrProtocol ? (
                    <>
                      <option value="two-sided">双侧检验（相关系数 ≠ 0）</option>
                      <option value="greater">单侧正相关（相关系数 &gt; 0）</option>
                      <option value="less">单侧负相关（相关系数 &lt; 0）</option>
                    </>
                  ) : isTwoGroup ? (
                    <>
                      <option value="two-sided">
                        双侧检验（{resolvedTargetGroup} ≠ {resolvedRefGroup}）
                      </option>
                      <option value="greater">
                        单侧检验（{resolvedTargetGroup} &gt; {resolvedRefGroup}）
                      </option>
                      <option value="less">
                        单侧检验（{resolvedTargetGroup} &lt; {resolvedRefGroup}）
                      </option>
                    </>
                  ) : (
                    <option value="two-sided">双侧检验 / 全模型检验</option>
                  )}
                </select>
                {!altSupported && activeProtocol?.alternative_note ? (
                  <p className="mt-1 text-[10.5px] text-[#64748B]">
                    {activeProtocol.alternative_note}
                  </p>
                ) : altSupported && draft.alternative !== "two-sided" ? (
                  <p className="mt-1 rounded-[2px] border border-[#B45309]/35 bg-[#fffbeb] px-1.5 py-1 text-[10.5px] leading-snug text-[#92400E]">
                    口径提示：区间估计均为双侧置信区间；单侧 α={draft.alpha} 等价于双侧{" "}
                    {(Math.max(0, 1 - 2 * draft.alpha) * 100).toFixed(1).replace(/\.0$/, "")}% CI（1-2α），边界处请以单侧 P 值为准。
                  </p>
                ) : null}
              </div>

              {/* Binary Outcome Positive Label (Logistic / 2x2 Chi2) */}
              {(isLogistic || isChi2) && outcomeLevels.length === 2 ? (
                <div>
                  <label className="mb-1 block font-medium text-[#334155]">
                    阳性结局编码（=1）
                  </label>
                  <select
                    value={resolvedPositive}
                    onChange={(e) =>
                      onChangeDraft((prev) => ({
                        ...prev,
                        positive_label: e.target.value,
                      }))
                    }
                    className="h-[26px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px] outline-none focus:border-[#16599C]"
                  >
                    {outcomeLevels.map((lvl) => (
                      <option key={lvl} value={lvl}>
                        {lvl}
                      </option>
                    ))}
                  </select>
                  <p className="mt-0.5 text-[10.5px] text-[#64748B]">
                    当前设定：阳性（=1）={resolvedPositive}；对照（=0）={resolvedControl}
                  </p>
                </div>
              ) : null}

              {/* Multi-variable Covariate Reference Levels */}
              {categoricalPredictors.length > 0 ? (
                <div className="space-y-1.5">
                  <div className="font-medium text-[#334155]">
                    分类协变量参照水平（Reference Levels）
                  </div>
                  {categoricalPredictors.map((pred) => {
                    const lvls = getColumnLevels(dataset, pred);
                    if (lvls.length < 2) return null;
                    const curRef =
                      draft.reference_levels[pred] && lvls.includes(draft.reference_levels[pred])
                        ? draft.reference_levels[pred]
                        : lvls[0];
                    return (
                      <div key={pred} className="flex items-center justify-between gap-2">
                        <span className="truncate text-[11px] text-[#475569]" title={pred}>
                          {pred}
                        </span>
                        <select
                          value={curRef}
                          onChange={(e) =>
                            onChangeDraft((prev) => ({
                              ...prev,
                              reference_levels: {
                                ...prev.reference_levels,
                                [pred]: e.target.value,
                              },
                            }))
                          }
                          className="h-[24px] w-[140px] shrink-0 rounded-[2px] border border-[#C9D3DF] bg-white px-1.5 text-[11px] outline-none focus:border-[#16599C]"
                        >
                          {lvls.map((lv) => (
                            <option key={lv} value={lv}>
                              {lv}
                            </option>
                          ))}
                        </select>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {/* Prerequisite & Post-hoc Strategy Summary */}
              <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F5F7FA] p-2 text-[10.5px] leading-relaxed text-[#475569]">
                <div className="font-semibold text-[#334155]">前置防呆与多重比较策略</div>
                <div>正态性：n≤5000 Shapiro-Wilk；n&gt;5000 Anderson-Darling</div>
                <div>方差齐性：Levene 检验（以中位数为中心）</div>
                <div>事后校正：ANOVA→Tukey HSD；Kruskal-Wallis→Dunn（Holm）</div>
              </div>

              {/* Dual-engine validation toggle */}
              <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F5F7FA] p-2">
                <label className="flex items-center gap-1.5 font-medium text-[#1E293B]">
                  <input
                    type="checkbox"
                    checked={draft.cross_validate_r && !isTable1 && rAvailable}
                    disabled={isTable1 || !rAvailable}
                    onChange={(e) =>
                      onChangeDraft((prev) => ({
                        ...prev,
                        cross_validate_r: e.target.checked,
                      }))
                    }
                    className="rounded-[2px]"
                  />
                  启用 Python + R 交叉验证
                </label>
                <p className="mt-0.5 text-[10.5px] text-[#64748B]">
                  {isTable1
                    ? "Table 1 综合汇总表固定采用 Python 单引擎汇总模式。"
                    : !rAvailable
                      ? "未检测到本地 R 环境，当前仅运行 Python 单引擎。"
                      : "验收容差：连续统计量 ≤ 1e-8，P 值 ≤ 1e-6。"}
                </p>
              </div>
            </div>
          ) : null}
        </div>

        {/* Review Remark */}
        <div>
          <label className="mb-1 block text-[11px] font-medium text-[#475569]">
            人工复核备注（选填，写入审计日志）
          </label>
          <input
            type="text"
            value={draft.review_reason}
            onChange={(e) =>
              onChangeDraft((prev) => ({ ...prev, review_reason: e.target.value }))
            }
            placeholder="例如：按科室方案确认 α=0.05 及对照组参照"
            className="h-[26px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px] outline-none focus:border-[#16599C]"
          />
        </div>
      </div>

      {/* Fixed Bottom Execution Bar */}
      <div className="shrink-0 border-t border-[#C9D3DF] bg-[#F5F7FA] p-2.5">
        <button
          type="button"
          disabled={!canExecute || executing}
          onClick={onExecute}
          className="flex h-[32px] w-full items-center justify-center gap-1.5 rounded-[2px] bg-[#16599C] text-[12.5px] font-semibold text-white hover:bg-[#0F467E] disabled:opacity-45"
        >
          <Play className="h-3.5 w-3.5" />
          {executing ? "正在执行并校验..." : "人工复核确认并执行分析"}
        </button>
      </div>
    </section>
  );
}
