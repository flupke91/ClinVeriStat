import { useMemo, useState } from "react";
import { X } from "lucide-react";
import type {
  ColumnProfile,
  DatasetPayload,
  ProtocolItem,
  ScaleOverride,
} from "../types";
import {
  buildExecutionParams,
  computeLinkedCiLevel,
  formatRVersionLabel,
  getGroupLevelCount,
  resolveDefaultPositiveLabel,
  resolveEffectiveAlternative,
} from "../utils/clinicalDefaults";
import type { AnalysisOrderDraft } from "./OrderConfigPane";

interface ExpertTuningDrawerProps {
  open: boolean;
  protocols: ProtocolItem[];
  dataset: DatasetPayload | null;
  draft: AnalysisOrderDraft;
  rAvailable: boolean;
  rVersion?: string;
  onClose: () => void;
  onChangeDraft: (updater: (prev: AnalysisOrderDraft) => AnalysisOrderDraft) => void;
  onCycleScale: (colName: string, nextScale: ScaleOverride) => void;
}

function getLevels(dataset: DatasetPayload | null, colName: string): string[] {
  if (!dataset || !colName) return [];
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (prof?.categories?.length) return [...prof.categories].sort();
  return [];
}

function isColCat(dataset: DatasetPayload | null, colName: string): boolean {
  if (!dataset || !colName) return false;
  const ov = dataset.scale_overrides?.[colName];
  if (ov === "nominal" || ov === "ordinal") return true;
  if (ov === "continuous") return false;
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  return Boolean(prof && (prof.inferred_role === "binary" || prof.inferred_role === "categorical"));
}

function inferredScale(col: ColumnProfile): ScaleOverride {
  if (col.inferred_role === "continuous_normal" || col.inferred_role === "continuous_skewed") {
    return "continuous";
  }
  return "nominal";
}

export function ExpertTuningDrawer({
  open,
  protocols,
  dataset,
  draft,
  rAvailable,
  rVersion,
  onClose,
  onChangeDraft,
  onCycleScale,
}: ExpertTuningDrawerProps) {
  const [tab, setTab] = useState<"params" | "scales">("params");

  const activeProtocol = useMemo(
    () => protocols.find((p) => p.id === draft.final_protocol_id) ?? protocols[0] ?? null,
    [protocols, draft.final_protocol_id]
  );

  if (!open || !dataset) return null;

  const usableCols = dataset.profile.columns.filter((c) => !c.is_sensitive_candidate);
  const roles = activeProtocol?.required_roles ?? [];
  const isCorr =
    activeProtocol?.method === "auto_correlation" ||
    activeProtocol?.method === "pearson_correlation" ||
    activeProtocol?.method === "spearman_correlation";
  const isLogistic = activeProtocol?.method === "logistic_regression";
  const isLinear = activeProtocol?.method === "linear_regression";
  const isChi2 = activeProtocol?.method === "chi_square_fisher";
  const isTable1 = activeProtocol?.method === "table_one";

  const grpLevels = getLevels(dataset, draft.group);
  const outLevels = getLevels(dataset, draft.outcome);
  const isTwoGroup = grpLevels.length === 2;
  const refGrp =
    isTwoGroup && draft.reference_levels[draft.group] && grpLevels.includes(draft.reference_levels[draft.group])
      ? draft.reference_levels[draft.group]
      : grpLevels[1] ?? "";
  const tgtGrp = isTwoGroup ? grpLevels.find((l) => l !== refGrp) ?? grpLevels[0] : "";
  const catPredictors =
    isLogistic || isLinear ? draft.predictors.filter((p) => isColCat(dataset, p)) : [];
  const { altSupported, effectiveAlternative } = buildExecutionParams(
    activeProtocol,
    dataset,
    draft
  );
  const linkedCi = computeLinkedCiLevel(draft.alpha, effectiveAlternative);
  const effectiveCiPct = Math.round((draft.ci_linked ? linkedCi : draft.ci_level) * 100);
  const equivCiPct = (Math.max(0, 1 - 2 * draft.alpha) * 100).toFixed(1).replace(/\.0$/, "");

  const resolvedPositive =
    outLevels.length === 2
      ? draft.positive_label && outLevels.includes(draft.positive_label)
        ? draft.positive_label
        : resolveDefaultPositiveLabel(outLevels)
      : "";
  const ciSupported = Boolean(activeProtocol?.supports_ci_level);
  const rLabel = formatRVersionLabel(rVersion);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#0f172a]/35">
      <div className="flex h-full w-[480px] max-w-[94vw] flex-col border-l border-[#C9D3DF] bg-white">
        {/* Header */}
        <div className="flex h-[42px] shrink-0 items-center justify-between border-b border-[#0d2e56] bg-[#124076] px-4 text-white">
          <h2 className="text-[13px] font-semibold">专家微调抽屉（实时同步方案卡）</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[2px] p-1 text-white/80 hover:bg-white/15 hover:text-white"
            aria-label="关闭专家微调抽屉"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Sub-tabs */}
        <div className="flex h-[32px] shrink-0 border-b border-[#C9D3DF] bg-[#F5F7FA] px-2">
          <button
            type="button"
            onClick={() => setTab("params")}
            className={`h-full border-b-2 px-3 text-[12px] font-medium ${
              tab === "params"
                ? "border-[#16599C] bg-white font-semibold text-[#124076]"
                : "border-transparent text-[#475569] hover:text-[#124076]"
            }`}
          >
            协议与高级统计参数
          </button>
          <button
            type="button"
            onClick={() => setTab("scales")}
            className={`h-full border-b-2 px-3 text-[12px] font-medium ${
              tab === "scales"
                ? "border-[#16599C] bg-white font-semibold text-[#124076]"
                : "border-transparent text-[#475569] hover:text-[#124076]"
            }`}
          >
            变量测量尺度 ({usableCols.length})
          </button>
        </div>

        {/* Body */}
        <div className="his-scroll flex-1 space-y-3.5 overflow-y-auto p-4 text-[12px]">
          {tab === "params" ? (
            <>
              {/* 16-Protocol Manual Switch */}
              <div>
                <label className="mb-1 block text-[11.5px] font-semibold text-[#334155]">
                  统计协议（全部 {protocols.length} 项注册协议）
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
                  className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] outline-none focus:border-[#16599C]"
                >
                  {protocols.map((p) => (
                    <option key={p.id} value={p.id}>
                      [{p.category}] {p.title_zh}
                    </option>
                  ))}
                </select>
              </div>

              {/* Variable Roles */}
              <div className="space-y-2.5 border-t border-[#DCE3EC] pt-2.5">
                {roles.includes("group") ? (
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
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      <option value="">-- 请选择 --</option>
                      {usableCols.map((c) => (
                        <option key={c.name} value={c.name}>{c.name}</option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {roles.includes("factor2") ? (
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                      第二因子（Factor 2）
                    </label>
                    <select
                      value={draft.factor2}
                      onChange={(e) =>
                        onChangeDraft((prev) => ({ ...prev, factor2: e.target.value }))
                      }
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      <option value="">-- 请选择 --</option>
                      {usableCols.map((c) => (
                        <option key={c.name} value={c.name}>{c.name}</option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {roles.includes("paired_by") ? (
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                      配对标识（Paired ID）
                    </label>
                    <select
                      value={draft.paired_by}
                      onChange={(e) =>
                        onChangeDraft((prev) => ({ ...prev, paired_by: e.target.value }))
                      }
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      <option value="">-- 请选择 --</option>
                      {dataset.profile.columns.map((c) => (
                        <option key={c.name} value={c.name}>{c.name}</option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {roles.includes("outcome") ? (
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
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      <option value="">-- 请选择 --</option>
                      {usableCols.map((c) => (
                        <option key={c.name} value={c.name}>{c.name}</option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {roles.includes("predictors") ? (
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                      自变量/协变量（Independent / Covariates）
                    </label>
                    <select
                      value=""
                      onChange={(e) => {
                        const col = e.target.value;
                        if (!col) return;
                        onChangeDraft((prev) => {
                          if (isCorr) return { ...prev, predictors: [col] };
                          if (prev.predictors.includes(col)) return prev;
                          return { ...prev, predictors: [...prev.predictors, col] };
                        });
                      }}
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      <option value="">+ 添加变量</option>
                      {usableCols
                        .filter((c) => c.name !== draft.outcome)
                        .map((c) => (
                          <option key={c.name} value={c.name}>{c.name}</option>
                        ))}
                    </select>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {draft.predictors.map((col) => (
                        <span
                          key={col}
                          className="inline-flex items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-[#F5F7FA] px-1.5 py-0.5 text-[11px]"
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
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}
                {isTable1 ? (
                  <div>
                    <div className="mb-1 flex items-center justify-between">
                      <label className="text-[11.5px] font-medium text-[#334155]">
                        纳入 Table 1 的变量（留空则自动排除敏感列纳入全部）
                      </label>
                      {draft.variables.length > 0 ? (
                        <button
                          type="button"
                          onClick={() =>
                            onChangeDraft((prev) => ({ ...prev, variables: [] }))
                          }
                          className="text-[10.5px] text-[#64748B] hover:text-[#C03221]"
                        >
                          重置自动
                        </button>
                      ) : null}
                    </div>
                    <div className="max-h-[120px] space-y-1 overflow-y-auto rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-2">
                      {usableCols
                        .filter((c) => c.name !== draft.group)
                        .map((c) => {
                          const checked = draft.variables.includes(c.name);
                          return (
                            <label
                              key={c.name}
                              className="flex cursor-pointer items-center gap-1.5 text-[11.5px] text-[#1E293B]"
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() =>
                                  onChangeDraft((prev) => ({
                                    ...prev,
                                    variables: checked
                                      ? prev.variables.filter((v) => v !== c.name)
                                      : [...prev.variables, c.name],
                                  }))
                                }
                              />
                              <span>{c.name}</span>
                            </label>
                          );
                        })}
                    </div>
                  </div>
                ) : null}
              </div>

              {/* Advanced Statistical Parameters */}
              <div className="space-y-3 border-t border-[#DCE3EC] pt-3">
                <div>
                  <label className="mb-1 block text-[11.5px] font-semibold text-[#334155]">
                    检验水准 α（Significance Level）
                  </label>
                  <div className="flex items-center gap-1.5">
                    {[0.05, 0.01, 0.1].map((val) => (
                      <button
                        key={val}
                        type="button"
                        onClick={() =>
                          onChangeDraft((prev) => {
                            const effAlt = resolveEffectiveAlternative(
                              activeProtocol,
                              getGroupLevelCount(dataset, prev.group),
                              prev.alternative
                            );
                            return {
                              ...prev,
                              alpha: val,
                              alternative: effAlt,
                              ci_level: prev.ci_linked
                                ? computeLinkedCiLevel(val, effAlt)
                                : prev.ci_level,
                            };
                          })
                        }
                        className={`h-[26px] rounded-[2px] border px-2.5 font-mono text-[11px] tabular-nums ${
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
                        onChangeDraft((prev) => {
                          const effAlt = resolveEffectiveAlternative(
                            activeProtocol,
                            getGroupLevelCount(dataset, prev.group),
                            prev.alternative
                          );
                          return {
                            ...prev,
                            alpha: clamped,
                            alternative: effAlt,
                            ci_level: prev.ci_linked
                              ? computeLinkedCiLevel(clamped, effAlt)
                              : prev.ci_level,
                          };
                        });
                      }}
                      className="h-[26px] min-w-0 flex-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11px] tabular-nums"
                      aria-label="抽屉自定义检验水准 alpha"
                    />
                  </div>
                </div>

                {ciSupported ? (
                  <div>
                    <div className="mb-1 flex items-center justify-between">
                      <label className="text-[11.5px] font-semibold text-[#334155]">
                        置信区间水平（CI = {effectiveCiPct}%）
                      </label>
                      <label className="flex items-center gap-1 text-[11px] text-[#475569]">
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
                        />
                        与检验方向口径联动{effectiveAlternative !== "two-sided" ? " (1-2α)" : " (1-α)"}
                      </label>
                    </div>
                    <div className="flex gap-1.5">
                      {[0.9, 0.95, 0.99].map((ci) => {
                        const active =
                          Math.abs((draft.ci_linked ? linkedCi : draft.ci_level) - ci) < 0.001;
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
                            className={`h-[26px] flex-1 rounded-[2px] border font-mono text-[11px] tabular-nums ${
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
                  <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-2 py-1.5 text-[11px] text-[#64748B]">
                    当前协议不输出置信区间（CI），置信水平选项已自动停用。
                  </div>
                )}

                {roles.includes("group") && isTwoGroup ? (
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
                      参照组（Reference）
                    </label>
                    <select
                      value={refGrp}
                      onChange={(e) =>
                        onChangeDraft((prev) => ({
                          ...prev,
                          reference_levels: {
                            ...prev.reference_levels,
                            [draft.group]: e.target.value,
                          },
                        }))
                      }
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      {grpLevels.map((lv) => (
                        <option key={lv} value={lv}>
                          {lv}（对照组/参照）
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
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
                    className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px] disabled:bg-[#F1F5F9] disabled:text-[#64748B]"
                  >
                    {!altSupported ? (
                      <option value="two-sided">双侧检验 / 全模型检验</option>
                    ) : isCorr ? (
                      <>
                        <option value="two-sided">双侧检验（r ≠ 0）</option>
                        <option value="greater">单侧正相关（r &gt; 0）</option>
                        <option value="less">单侧负相关（r &lt; 0）</option>
                      </>
                    ) : isTwoGroup ? (
                      <>
                        <option value="two-sided">
                          双侧检验（{tgtGrp} ≠ {refGrp}）
                        </option>
                        <option value="greater">
                          单侧检验（{tgtGrp} &gt; {refGrp}）
                        </option>
                        <option value="less">
                          单侧检验（{tgtGrp} &lt; {refGrp}）
                        </option>
                      </>
                    ) : (
                      <option value="two-sided">双侧检验 / 全模型检验</option>
                    )}
                  </select>
                  {altSupported && draft.alternative !== "two-sided" ? (
                    <p className="mt-1 rounded-[2px] border border-[#B45309]/35 bg-[#fffbeb] px-2 py-1 text-[11px] text-[#92400E]">
                      口径提示：区间估计均为双侧置信区间；单侧 α={draft.alpha} 等价于双侧 {equivCiPct}% CI（1-2α），边界处请以单侧 P 值为准。
                    </p>
                  ) : null}
                </div>

                {(isLogistic || isChi2) && outLevels.length === 2 ? (
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-[#334155]">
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
                      className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[12px]"
                    >
                      {outLevels.map((lv) => (
                        <option key={lv} value={lv}>{lv}</option>
                      ))}
                    </select>
                  </div>
                ) : null}

                {catPredictors.length > 0 ? (
                  <div className="space-y-1.5">
                    <div className="text-[11.5px] font-medium text-[#334155]">
                      分类协变量参照水平（Reference Levels）
                    </div>
                    {catPredictors.map((pred) => {
                      const lvls = getLevels(dataset, pred);
                      if (lvls.length < 2) return null;
                      const curRef =
                        draft.reference_levels[pred] && lvls.includes(draft.reference_levels[pred])
                          ? draft.reference_levels[pred]
                          : lvls[0];
                      return (
                        <div key={pred} className="flex items-center justify-between gap-2">
                          <span className="truncate text-[11.5px] text-[#475569]">{pred}</span>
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
                            className="h-[26px] w-[160px] rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px]"
                          >
                            {lvls.map((lv) => (
                              <option key={lv} value={lv}>{lv}</option>
                            ))}
                          </select>
                        </div>
                      );
                    })}
                  </div>
                ) : null}

                <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F5F7FA] p-2.5">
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
                    />
                    启用 Python + {rLabel} 双引擎交叉验证
                  </label>
                  <p className="mt-0.5 text-[10.5px] text-[#64748B]">
                    容差标准：连续统计量 ≤ 1e-8，P 值 ≤ 1e-6。
                  </p>
                </div>

                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-[#475569]">
                    人工复核备注
                  </label>
                  <input
                    type="text"
                    value={draft.review_reason}
                    onChange={(e) =>
                      onChangeDraft((prev) => ({ ...prev, review_reason: e.target.value }))
                    }
                    placeholder="写入审计日志的可追溯说明"
                    className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11.5px]"
                  />
                </div>
              </div>
            </>
          ) : (
            <div className="space-y-1.5">
              <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-2.5 py-2 text-[11px] text-[#475569]">
                手动指定测量尺度将同步影响 Table 1 汇总与秩和检验（有序分类）、回归哑变量编码（无序/有序分类），并实时同步至方案卡。
              </div>
              <div className="divide-y divide-[#E2E8F0] border border-[#C9D3DF]">
                {usableCols.map((col) => {
                  const ov = dataset.scale_overrides?.[col.name];
                  const cur = ov ?? inferredScale(col);
                  return (
                    <div
                      key={col.name}
                      className="flex items-center justify-between gap-2 px-2.5 py-2"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-[#0F172A]">{col.name}</div>
                        <div className="text-[10.5px] tabular-nums text-[#64748B]">
                          缺失 {col.missing_count} · 唯一值 {col.unique_count}
                        </div>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        {(
                          [
                            ["continuous", "连续"],
                            ["nominal", "无序分类"],
                            ["ordinal", "有序分类"],
                          ] as const
                        ).map(([val, lbl]) => (
                          <button
                            key={val}
                            type="button"
                            onClick={() => onCycleScale(col.name, val)}
                            className={`rounded-[2px] border px-2 py-0.5 text-[11px] ${
                              cur === val
                                ? "border-[#16599C] bg-[#16599C] text-white font-medium"
                                : "border-[#C9D3DF] bg-white text-[#334155] hover:bg-[#EDF2F7]"
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex shrink-0 items-center justify-end border-t border-[#C9D3DF] bg-[#F5F7FA] px-4 py-2.5">
          <button
            type="button"
            onClick={onClose}
            className="h-[30px] rounded-[2px] bg-[#16599C] px-4 text-[12px] font-semibold text-white hover:bg-[#0F467E]"
          >
            应用并返回方案卡
          </button>
        </div>
      </div>
    </div>
  );
}
