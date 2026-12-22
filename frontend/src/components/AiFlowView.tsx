import { useRef } from "react";
import { Database, FileSpreadsheet, FolderOpen, Send, Table2 } from "lucide-react";
import type {
  DatasetPayload,
  ExecuteResponse,
  PlanRecommendation,
  ProtocolItem,
  SuggestedAnalysis,
} from "../types";
import type { AnalysisOrderDraft } from "./OrderConfigPane";
import { PlanConfirmCard } from "./PlanConfirmCard";
import { ReportViewPane } from "./ReportViewPane";

interface AiFlowViewProps {
  dataset: DatasetPayload | null;
  loadingData: boolean;
  protocols: ProtocolItem[];
  activeProtocol: ProtocolItem | null;
  cdssInput: string;
  cdssLoading: boolean;
  recommendation: PlanRecommendation | null;
  draft: AnalysisOrderDraft;
  rAvailable: boolean;
  rVersion?: string;
  executing: boolean;
  runData: ExecuteResponse | null;
  onUploadFile: (file: File) => void;
  onLoadDemo: () => void;
  onOpenDataQc: () => void;
  onCdssInputChange: (v: string) => void;
  onGeneratePlan: () => void;
  onPickSuggestion: (s: SuggestedAnalysis) => void;
  onExecute: () => void;
  onOpenExpertDrawer: () => void;
  onSelectProtocol: (p: ProtocolItem) => void;
  onApplyMissingCodes: (enabled: boolean, codes: string[]) => void;
  onApplyPrivacy: (enabled: boolean, mode: "redact" | "hash") => void;
}

export function AiFlowView({
  dataset,
  loadingData,
  protocols,
  activeProtocol,
  cdssInput,
  cdssLoading,
  recommendation,
  draft,
  rAvailable,
  rVersion,
  executing,
  runData,
  onUploadFile,
  onLoadDemo,
  onOpenDataQc,
  onCdssInputChange,
  onGeneratePlan,
  onPickSuggestion,
  onExecute,
  onOpenExpertDrawer,
  onSelectProtocol,
  onApplyMissingCodes,
  onApplyPrivacy,
}: AiFlowViewProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const suggestions = dataset?.suggested_analyses ?? [];
  const potentialCount = Object.keys(
    dataset?.cleaning_report.detected_potential_missing_codes ?? {}
  ).length;
  const mixedCount = dataset?.cleaning_report.mixed_type_columns?.length ?? 0;

  return (
    <div className="his-scroll flex-1 overflow-y-auto bg-[#E9EEF4]">
      <div className="mx-auto w-full max-w-[1120px] space-y-3.5 px-4 py-3.5">
        <input
          ref={fileRef}
          type="file"
          accept=".csv,.xlsx,.sav"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onUploadFile(f);
            e.target.value = "";
          }}
        />

        {/* Block 1: Compact Data Strip (or Empty Upload Card) */}
        {!dataset ? (
          <section className="rounded-[3px] border border-[#C9D3DF] bg-white p-6 text-center">
            <FileSpreadsheet className="mx-auto h-7 w-7 text-[#124076]" />
            <h2 className="mt-2 text-[14px] font-bold text-[#0F172A]">
              导入临床科研数据开始智能分析
            </h2>
            <p className="mt-1 text-[12px] text-[#475569]">
              支持 <span className="font-mono">.csv</span>（UTF-8 / GB18030 / GBK）、
              <span className="font-mono">.xlsx</span> 与 SPSS{" "}
              <span className="font-mono">.sav</span> 文件。数据全程本地计算，AI 规划仅读取字段画像。
            </p>
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
              <button
                type="button"
                disabled={loadingData}
                onClick={() => fileRef.current?.click()}
                className="flex h-[34px] items-center gap-1.5 rounded-[2px] border border-[#16599C] bg-white px-4 text-[12.5px] font-medium text-[#16599C] hover:bg-[#EDF2F7]"
              >
                <FolderOpen className="h-4 w-4" />
                选择本地数据文件
              </button>
              <button
                type="button"
                disabled={loadingData}
                onClick={onLoadDemo}
                className="flex h-[34px] items-center gap-1.5 rounded-[2px] bg-[#16599C] px-4 text-[12.5px] font-semibold text-white hover:bg-[#0F467E]"
              >
                <Database className="h-4 w-4" />
                一键体验临床护理演示集
              </button>
            </div>
          </section>
        ) : (
          <section className="flex flex-wrap items-center justify-between gap-2 rounded-[3px] border border-[#C9D3DF] bg-white px-3.5 py-2 text-[12px]">
            <div className="flex min-w-0 flex-wrap items-center gap-2.5">
              <span className="font-semibold text-[#124076]">{dataset.filename}</span>
              <span className="text-[#94A3B8]">|</span>
              <span className="font-mono tabular-nums text-[#334155]">
                N={dataset.row_count}
              </span>
              <span className="font-mono tabular-nums text-[#334155]">
                变量={dataset.col_count}
              </span>
              <span className="font-mono tabular-nums text-[#475569]">
                缺失 {dataset.profile.total_missing_cells} 处
              </span>
              {potentialCount > 0 || mixedCount > 0 ? (
                <span className="rounded-[2px] border border-[#B45309]/40 bg-[#fffbeb] px-1.5 py-0.5 text-[10.5px] font-medium text-[#92400E]">
                  质控提示 {potentialCount + mixedCount} 项
                </span>
              ) : null}
              {dataset.privacy_applied ? (
                <span className="rounded-[2px] border border-[#1B7A56]/40 bg-[#ecfdf5] px-1.5 py-0.5 text-[10.5px] font-medium text-[#1B7A56]">
                  已脱敏
                </span>
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                onClick={onOpenDataQc}
                className="flex h-[26px] items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-[#F5F7FA] px-2.5 text-[11.5px] font-medium text-[#1E293B] hover:border-[#16599C] hover:text-[#16599C]"
              >
                <Table2 className="h-3.5 w-3.5" />
                查看数据与质控
              </button>
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="h-[26px] rounded-[2px] border border-[#C9D3DF] bg-white px-2.5 text-[11.5px] text-[#475569] hover:border-[#16599C] hover:text-[#16599C]"
              >
                更换数据
              </button>
            </div>
          </section>
        )}

        {/* Block 2: AI Natural Language Input + Cold-Start One-Click Recommendation Cards */}
        {dataset ? (
          <section className="rounded-[3px] border border-[#C9D3DF] bg-white p-3.5">
            <div className="mb-1.5 flex items-center justify-between">
              <h2 className="text-[12.5px] font-bold text-[#124076]">
                描述你的临床研究问题
              </h2>
              <span className="text-[11px] text-[#64748B]">
                AI 仅负责匹配注册协议与变量映射 · Python/R 双引擎负责全部统计计算
              </span>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={cdssInput}
                onChange={(e) => onCdssInputChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && cdssInput.trim()) onGeneratePlan();
                }}
                placeholder="例如：比较干预组和对照组基线特征，或分析年龄、病程是否是再入院的独立危险因素"
                className="h-[36px] min-w-0 flex-1 rounded-[2px] border border-[#C9D3DF] bg-white px-3 text-[12.5px] text-[#0F172A] outline-none focus:border-[#16599C]"
              />
              <button
                type="button"
                disabled={!cdssInput.trim() || cdssLoading}
                onClick={onGeneratePlan}
                className="flex h-[36px] shrink-0 items-center gap-1.5 rounded-[2px] bg-[#16599C] px-4 text-[12.5px] font-semibold text-white hover:bg-[#0F467E] disabled:opacity-45"
              >
                <Send className="h-3.5 w-3.5" />
                {cdssLoading ? "匹配中..." : "生成分析方案"}
              </button>
            </div>

            {suggestions.length > 0 ? (
              <div className="mt-3">
                <div className="mb-1.5 text-[11px] font-medium text-[#64748B]">
                  基于当前数据结构自动推荐（点击即可生成方案确认卡）：
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  {suggestions.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => onPickSuggestion(s)}
                      className="flex flex-col items-start rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-2.5 text-left transition-colors hover:border-[#16599C] hover:bg-[#EDF2F7]"
                    >
                      <span className="rounded-[2px] border border-[#124076]/25 bg-white px-1.5 py-0 text-[10px] font-medium text-[#124076]">
                        {s.tag}
                      </span>
                      <div className="mt-1.5 text-[12px] font-semibold text-[#0F172A]">
                        {s.title}
                      </div>
                      <div className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-[#475569]">
                        {s.summary}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}
          </section>
        ) : null}

        {/* Block 3: Unsupported Design Notice OR Human-Readable Plan Confirmation Card */}
        {dataset && recommendation && recommendation.status === "needs_more_info" && !recommendation.recommended_protocol_id ? (
          <section className="rounded-[3px] border border-[#B45309]/50 bg-[#fffbeb] p-3.5 text-[12px]">
            <div className="font-bold text-[#92400E]">{recommendation.protocol_title_zh}</div>
            <p className="mt-1 text-[#78350F]">{recommendation.fallback_reason || recommendation.reason}</p>
            {recommendation.alternatives?.length ? (
              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <span className="text-[11px] text-[#92400E]">改用当前已支持的协议：</span>
                {recommendation.alternatives.map((altId) => {
                  const altProt = protocols.find((p) => p.id === altId);
                  if (!altProt) return null;
                  return (
                    <button
                      key={altId}
                      type="button"
                      onClick={() => onSelectProtocol(altProt)}
                      className="rounded-[2px] border border-[#16599C]/50 bg-white px-2.5 py-1 text-[11.5px] font-medium text-[#16599C] hover:bg-[#EDF2F7]"
                    >
                      {altProt.title_zh}
                    </button>
                  );
                })}
              </div>
            ) : null}
          </section>
        ) : dataset && activeProtocol && (recommendation || draft.group || draft.outcome || draft.predictors.length > 0) ? (
          <PlanConfirmCard
            recommendation={recommendation}
            protocol={activeProtocol}
            dataset={dataset}
            draft={draft}
            rAvailable={rAvailable}
            rVersion={rVersion}
            executing={executing}
            onExecute={onExecute}
            onOpenExpertDrawer={onOpenExpertDrawer}
          />
        ) : null}

        {/* Block 4: Clinical Statistical Report View (reuses V1.1 4-tab ReportViewPane) */}
        {runData ? (
          <section className="overflow-hidden rounded-[3px] border border-[#C9D3DF] bg-white">
            <ReportViewPane
              activeModule={activeProtocol?.menu_group ?? "comparison"}
              dataset={dataset}
              protocols={protocols}
              runData={runData}
              loadingData={loadingData}
              onSelectProtocol={onSelectProtocol}
              onApplyMissingCodes={onApplyMissingCodes}
              onApplyPrivacy={onApplyPrivacy}
              onLoadDemo={onLoadDemo}
            />
          </section>
        ) : null}
      </div>
    </div>
  );
}
