import { CheckCircle2, Play, SlidersHorizontal } from "lucide-react";
import type {
  DatasetPayload,
  PlanRecommendation,
  ProtocolItem,
  ScaleOverride,
} from "../types";
import {
  buildExecutionParams,
  formatRVersionLabel,
  getMissingRequiredRoles,
  resolveDefaultPositiveLabel,
} from "../utils/clinicalDefaults";
import type { AnalysisOrderDraft } from "./OrderConfigPane";

interface PlanConfirmCardProps {
  recommendation: PlanRecommendation | null;
  protocol: ProtocolItem | null;
  dataset: DatasetPayload;
  draft: AnalysisOrderDraft;
  rAvailable: boolean;
  rVersion?: string;
  executing: boolean;
  onExecute: () => void;
  onOpenExpertDrawer: () => void;
}

function getEffectiveScaleLabel(dataset: DatasetPayload, colName: string): string {
  const ov: ScaleOverride | undefined = dataset.scale_overrides?.[colName];
  if (ov === "continuous") return "连续";
  if (ov === "ordinal") return "有序分类";
  if (ov === "nominal") return "无序分类";
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (!prof) return "自动";
  if (prof.inferred_role === "continuous_normal" || prof.inferred_role === "continuous_skewed") {
    return "连续";
  }
  if (prof.inferred_role === "binary") return "二分类";
  if (prof.inferred_role === "categorical") return "无序分类";
  return "自动";
}

function getColumnLevels(dataset: DatasetPayload, colName: string): string[] {
  if (!colName) return [];
  const prof = dataset.profile.columns.find((c) => c.name === colName);
  if (prof?.categories && prof.categories.length > 0) return [...prof.categories].sort();
  return [];
}

export function PlanConfirmCard({
  recommendation,
  protocol,
  dataset,
  draft,
  rAvailable,
  rVersion,
  executing,
  onExecute,
  onOpenExpertDrawer,
}: PlanConfirmCardProps) {
  if (!protocol) return null;

  const isTable1 = protocol.method === "table_one";
  const isLogistic = protocol.method === "logistic_regression";
  const isChi2 = protocol.method === "chi_square_fisher";
  const isCorr =
    protocol.method === "auto_correlation" ||
    protocol.method === "pearson_correlation" ||
    protocol.method === "spearman_correlation";

  const grpLevels = getColumnLevels(dataset, draft.group);
  const outLevels = getColumnLevels(dataset, draft.outcome);
  const refGrp =
    grpLevels.length === 2
      ? draft.reference_levels[draft.group] && grpLevels.includes(draft.reference_levels[draft.group])
        ? draft.reference_levels[draft.group]
        : grpLevels[1]
      : "";
  const tgtGrp =
    grpLevels.length === 2 ? grpLevels.find((l) => l !== refGrp) ?? grpLevels[0] : "";

  const posEvent =
    (isLogistic || isChi2) && outLevels.length === 2
      ? draft.positive_label && outLevels.includes(draft.positive_label)
        ? draft.positive_label
        : resolveDefaultPositiveLabel(outLevels)
      : "";
  const ctrlEvent =
    posEvent && outLevels.length === 2
      ? outLevels.find((l) => l !== posEvent) ?? ""
      : "";

  const { effectiveAlternative: effectiveAlt, effectiveCiLevel } = buildExecutionParams(
    protocol,
    dataset,
    draft
  );
  const ciPct = Math.round(effectiveCiLevel * 100);
  const missingRoles = getMissingRequiredRoles(protocol, draft);

  const altSummary =
    effectiveAlt === "two-sided"
      ? protocol.supports_alternative
        ? "双侧检验"
        : "双侧 / 全模型检验"
      : isCorr
        ? effectiveAlt === "greater"
          ? "单侧正相关（r>0）"
          : "单侧负相关（r<0）"
        : grpLevels.length === 2
          ? `单侧检验（${tgtGrp} ${effectiveAlt === "greater" ? ">" : "<"} ${refGrp}）`
          : "双侧 / 全模型检验";

  const equivCiPct = (Math.max(0, 1 - 2 * draft.alpha) * 100).toFixed(1).replace(/\.0$/, "");
  const matchesRecommendation = Boolean(
    recommendation && recommendation.recommended_protocol_id === protocol.id
  );
  const sourceBadge = matchesRecommendation
    ? recommendation?.source_badge ||
      (recommendation?.planner_source === "llm_openai"
        ? "云端大模型规划（仅传脱敏画像）"
        : recommendation?.planner_source === "llm_ollama"
          ? "本地零外泄模型规划"
          : "规则引擎匹配（未配置大模型 Key）")
    : "已手动调整方法";

  const rLabel = formatRVersionLabel(rVersion);
  const willUseDualEngine = Boolean(protocol.dual_engine && draft.cross_validate_r && rAvailable);

  const refEntries = Object.entries(draft.reference_levels).filter(
    ([col, val]) => val && (col === draft.group || draft.predictors.includes(col))
  );

  return (
    <section className="rounded-[3px] border border-[#16599C]/50 bg-white">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#C9D3DF] bg-[#EDF2F7] px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <CheckCircle2 className="h-4 w-4 text-[#16599C]" />
          <h3 className="text-[13px] font-bold text-[#124076]">拟执行方案确认卡</h3>
          <span className="rounded-[2px] border border-[#124076]/25 bg-white px-2 py-0.5 text-[11px] font-medium text-[#124076]">
            {sourceBadge}
          </span>
        </div>
        <span className="rounded-[2px] border border-[#B45309]/40 bg-[#fffbeb] px-2 py-0.5 text-[10.5px] font-semibold text-[#B45309]">
          待人工复核确认
        </span>
      </div>

      {/* Body: 3 structured clinical blocks */}
      <div className="grid grid-cols-1 gap-3 p-3.5 md:grid-cols-3">
        {/* Block 1: Method & Rationale */}
        <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] p-2.5">
          <div className="text-[11px] font-semibold text-[#64748B]">1. 拟用方法与选择理由</div>
          <div className="mt-1 text-[13px] font-bold text-[#0F172A]">{protocol.title_zh}</div>
          <div className="font-mono text-[10.5px] text-[#124076]">{protocol.id}</div>
          <p className="mt-1.5 text-[11.5px] leading-relaxed text-[#334155]">
            {matchesRecommendation
              ? recommendation?.rationale_zh || recommendation?.reason || protocol.description
              : protocol.description}
          </p>
          {matchesRecommendation && recommendation?.fallback_reason ? (
            <div className="mt-1.5 rounded-[2px] border border-[#B45309]/30 bg-[#fffbeb] px-1.5 py-1 text-[10.5px] text-[#92400E]">
              {recommendation.fallback_reason}
            </div>
          ) : null}
          {matchesRecommendation && recommendation?.assumptions_to_check?.length ? (
            <div className="mt-1.5 text-[10.5px] text-[#475569]">
              前提核验：{recommendation.assumptions_to_check.join(" · ")}
            </div>
          ) : null}
        </div>

        {/* Block 2: Auto-Configured Variables & Scales */}
        <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] p-2.5 text-[11.5px]">
          <div className="text-[11px] font-semibold text-[#64748B]">2. 自动配置的变量与尺度</div>
          <div className="mt-1.5 space-y-1.5 text-[#1E293B]">
            {protocol.required_roles.includes("group") ? (
              <div>
                <span className="font-medium text-[#475569]">分组变量：</span>
                <span className="font-semibold">{draft.group || "未指定"}</span>
                {draft.group ? (
                  <span className="ml-1 rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] text-[#334155]">
                    {getEffectiveScaleLabel(dataset, draft.group)}
                  </span>
                ) : null}
                {refGrp ? (
                  <div className="text-[10.5px] text-[#64748B]">
                    参照组：{refGrp}（对比方向以 {tgtGrp} 为目标组）
                  </div>
                ) : null}
              </div>
            ) : null}

            {protocol.required_roles.includes("factor2") ? (
              <div>
                <span className="font-medium text-[#475569]">第二因子：</span>
                <span className="font-semibold">{draft.factor2 || "未指定"}</span>
              </div>
            ) : null}

            {protocol.required_roles.includes("paired_by") ? (
              <div>
                <span className="font-medium text-[#475569]">配对标识：</span>
                <span className="font-semibold">{draft.paired_by || "未指定"}</span>
              </div>
            ) : null}

            {protocol.required_roles.includes("outcome") ? (
              <div>
                <span className="font-medium text-[#475569]">结局变量：</span>
                <span className="font-semibold">{draft.outcome || "未指定"}</span>
                {draft.outcome ? (
                  <span className="ml-1 rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] text-[#334155]">
                    {getEffectiveScaleLabel(dataset, draft.outcome)}
                  </span>
                ) : null}
                {posEvent ? (
                  <div className="text-[10.5px] text-[#64748B]">
                    阳性结局 (=1)：{posEvent}；对照 (=0)：{ctrlEvent}
                  </div>
                ) : null}
              </div>
            ) : null}

            {protocol.required_roles.includes("predictors") ? (
              <div>
                <span className="font-medium text-[#475569]">自变量/协变量：</span>
                {draft.predictors.length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {draft.predictors.map((p) => (
                      <span
                        key={p}
                        className="rounded-[2px] border border-[#C9D3DF] bg-white px-1.5 py-0.5 text-[10.5px]"
                      >
                        {p} · {getEffectiveScaleLabel(dataset, p)}
                      </span>
                    ))}
                  </div>
                ) : (
                  <span className="text-[#C03221]">未指定</span>
                )}
              </div>
            ) : null}

            {isTable1 ? (
              <div className="text-[11px] text-[#334155]">
                纳入变量：
                {draft.variables.length > 0
                  ? `${draft.variables.join("、")}`
                  : "自动排除敏感列（PII）后纳入全部临床特征"}
              </div>
            ) : null}

            {refEntries.length > 0 ? (
              <div className="border-t border-[#DCE3EC] pt-1 text-[10.5px] text-[#475569]">
                参照水平：{refEntries.map(([k, v]) => `${k}=${v}`).join("；")}
              </div>
            ) : null}
          </div>
        </div>

        {/* Block 3: Statistical Caliber Summary */}
        <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] p-2.5 text-[11.5px]">
          <div className="text-[11px] font-semibold text-[#64748B]">3. 统计口径与校验策略</div>
          <dl className="mt-1.5 space-y-1 text-[#1E293B]">
            <div className="flex justify-between gap-2">
              <dt className="text-[#475569]">检验水准 α：</dt>
              <dd className="font-mono font-semibold tabular-nums">{draft.alpha}</dd>
            </div>
            {protocol.supports_ci_level ? (
              <div className="flex justify-between gap-2">
                <dt className="text-[#475569]">置信区间（双侧）：</dt>
                <dd className="font-mono font-semibold tabular-nums">{ciPct}% CI</dd>
              </div>
            ) : null}
            <div className="flex justify-between gap-2">
              <dt className="text-[#475569]">检验方向：</dt>
              <dd className="font-medium text-right">{altSummary}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[#475569]">缺失值策略：</dt>
              <dd>完全案例分析</dd>
            </div>
            <div className="flex justify-between gap-2 border-t border-[#DCE3EC] pt-1">
              <dt className="text-[#475569]">计算核验：</dt>
              <dd className="font-semibold text-[#1B7A56] text-right">
                {isTable1
                  ? "单引擎汇总（口径/结构已核）"
                  : willUseDualEngine
                    ? `Python + ${rLabel} 双引擎核验`
                    : "Python 单引擎"}
              </dd>
            </div>
          </dl>
          {effectiveAlt !== "two-sided" ? (
            <div className="mt-1.5 rounded-[2px] border border-[#B45309]/35 bg-[#fffbeb] px-1.5 py-1 text-[10px] text-[#92400E]">
              单侧 α={draft.alpha} 等价于双侧 {equivCiPct}% CI（1-2α），边界处以单侧 P 值为准。
            </div>
          ) : null}
        </div>
      </div>

      {/* Footer: Validation callout + 2 clear actions */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#C9D3DF] bg-[#F5F7FA] px-3.5 py-2.5">
        <div className="min-w-0 text-[11px]">
          {missingRoles.length > 0 ? (
            <span className="font-medium text-[#C03221]">
              缺少必需变量：{missingRoles.join("、")}，请点击右侧「微调变量与专业参数」补选后再执行。
            </span>
          ) : matchesRecommendation && recommendation?.status === "needs_more_info" ? (
            <span className="font-medium text-[#92400E]">
              {recommendation.fallback_reason || "请人工补齐或复核变量后执行。"}
            </span>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={onOpenExpertDrawer}
          className="flex h-[32px] items-center gap-1.5 rounded-[2px] border border-[#C9D3DF] bg-white px-3.5 text-[12px] font-medium text-[#1E293B] hover:border-[#16599C] hover:text-[#16599C]"
        >
          <SlidersHorizontal className="h-3.5 w-3.5" />
          微调变量与专业参数
        </button>
        <button
          type="button"
          disabled={executing || missingRoles.length > 0}
          onClick={onExecute}
          className="flex h-[32px] items-center gap-1.5 rounded-[2px] bg-[#16599C] px-4 text-[12.5px] font-semibold text-white hover:bg-[#0F467E] disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {executing
            ? "正在执行并核验..."
            : isTable1
              ? "确认并生成 Table 1"
              : willUseDualEngine
                ? "确认并双引擎计算"
                : "确认并执行计算"}
        </button>
        </div>
      </div>
    </section>
  );
}
