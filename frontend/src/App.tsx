import { useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, X } from "lucide-react";
import {
  executeAnalysis,
  fetchBranding,
  fetchProtocols,
  fetchSystemInfo,
  loadDemoDataset,
  recommendPlan,
  togglePrivacy,
  updateDatasetMissingCodes,
  updateDatasetScales,
  uploadDataset,
} from "./api/client";
import { AiFlowView } from "./components/AiFlowView";
import { DataQcDrawer } from "./components/DataQcDrawer";
import { EmrHeaderBar } from "./components/EmrHeaderBar";
import { ExpertTuningDrawer } from "./components/ExpertTuningDrawer";
import { ModuleMenuBar } from "./components/ModuleMenuBar";
import { type AnalysisOrderDraft, OrderConfigPane } from "./components/OrderConfigPane";
import { ReportViewPane } from "./components/ReportViewPane";
import { SettingsDrawer } from "./components/SettingsDrawer";
import {
  buildExecutionParams,
  computeLinkedCiLevel,
  getGroupLevelCount,
  getMissingRequiredRoles,
  resolveEffectiveAlternative,
} from "./utils/clinicalDefaults";
import { createExecutionGuard, runGuardedExecution } from "./utils/executionGuard";
import { StatusFooterBar } from "./components/StatusFooterBar";
import { VariableDictPane } from "./components/VariableDictPane";
import type {
  BrandingConfig,
  DatasetPayload,
  ExecuteResponse,
  PlanRecommendation,
  ProtocolItem,
  ScaleOverride,
  SuggestedAnalysis,
  SystemInfo,
  UiMode,
  WorkbenchModule,
} from "./types";

const MODULE_DEFAULT_PROTOCOL: Record<string, string> = {
  baseline: "table1_clinical_v1",
  comparison: "auto_group_comparison_v1",
  contingency: "chi_square_fisher_v1",
  correlation_regression: "logistic_regression_v1",
};

export default function App() {
  const [uiMode, setUiMode] = useState<UiMode>("ai_flow");
  const [branding, setBranding] = useState<BrandingConfig | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [protocols, setProtocols] = useState<ProtocolItem[]>([]);
  const [activeModule, setActiveModule] = useState<WorkbenchModule>("data_qc");
  const [dictCollapsed, setDictCollapsed] = useState(false);

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [expertDrawerOpen, setExpertDrawerOpen] = useState(false);
  const [dataQcOpen, setDataQcOpen] = useState(false);

  const [dataset, setDataset] = useState<DatasetPayload | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [statusText, setStatusText] = useState("就绪 — 请导入临床数据或一键体验护理演示集");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [cdssInput, setCdssInput] = useState("");
  const [cdssLoading, setCdssLoading] = useState(false);
  const [recommendation, setRecommendation] = useState<PlanRecommendation | null>(null);

  const [draft, setDraft] = useState<AnalysisOrderDraft>({
    final_protocol_id: "auto_group_comparison_v1",
    group: "",
    factor2: "",
    paired_by: "",
    outcome: "",
    predictors: [],
    variables: [],
    alpha: 0.05,
    ci_linked: true,
    ci_level: 0.95,
    alternative: "two-sided",
    positive_label: "",
    reference_levels: {},
    review_reason: "",
    cross_validate_r: true,
  });

  const [executing, setExecuting] = useState(false);
  const [runData, setRunData] = useState<ExecuteResponse | null>(null);

  useEffect(() => {
    Promise.all([fetchBranding(), fetchSystemInfo(), fetchProtocols()])
      .then(([brand, sys, prot]) => {
        setBranding(brand);
        setSystemInfo(sys);
        setProtocols(prot.protocols);
        document.title = `${brand.app_name} V1.2`;
        if (!sys.r_engine.available) {
          setDraft((prev) => ({ ...prev, cross_validate_r: false }));
        }
      })
      .catch((err) => setErrorMsg((err as Error).message));
  }, []);

  const activeProtocol = useMemo(
    () => protocols.find((p) => p.id === draft.final_protocol_id) ?? null,
    [protocols, draft.final_protocol_id]
  );
  const execGuardRef = useRef(createExecutionGuard());

  const invalidatePendingRun = () => {
    execGuardRef.current.invalidate();
    setRunData(null);
    setExecuting(false);
  };

  const updateDraft = (updater: (prev: AnalysisOrderDraft) => AnalysisOrderDraft) => {
    invalidatePendingRun();
    setDraft(updater);
  };

  const applyPlanToDraft = (rec: PlanRecommendation) => {
    invalidatePendingRun();
    if (!rec.recommended_protocol_id) return;
    const targetProt = protocols.find((p) => p.id === rec.recommended_protocol_id) ?? null;
    const effAlpha = rec.alpha ?? 0.05;
    const grpCount = getGroupLevelCount(dataset, rec.group ?? "");
    const effAlt = resolveEffectiveAlternative(
      targetProt,
      grpCount,
      rec.alternative ?? "two-sided"
    );
    const linkedCi = computeLinkedCiLevel(effAlpha, effAlt);
    const rawCi = rec.ci_level ?? linkedCi;
    const effCi =
      effAlt === "two-sided" && rec.alternative && rec.alternative !== "two-sided"
        ? linkedCi
        : rawCi;
    setDraft((prev) => ({
      ...prev,
      final_protocol_id: rec.recommended_protocol_id!,
      group: rec.group ?? "",
      factor2: rec.factor2 ?? "",
      paired_by: rec.paired_by ?? "",
      outcome: rec.outcome ?? "",
      predictors: rec.predictors ? [...rec.predictors] : [],
      variables: rec.variables ? [...rec.variables] : [],
      alpha: effAlpha,
      ci_level: effCi,
      ci_linked: Math.abs(effCi - linkedCi) < 0.001,
      alternative: effAlt,
      positive_label: rec.positive_label ?? rec.positive_event ?? "",
      reference_levels: rec.reference_levels ? { ...rec.reference_levels } : {},
    }));
    if (targetProt) setActiveModule(targetProt.menu_group);
    if (dataset && rec.scales && Object.keys(rec.scales).length > 0) {
      const mergedScales = { ...rec.scales, ...(dataset.scale_overrides ?? {}) };
      void updateDatasetScales(dataset.dataset_id, mergedScales)
        .then((ds) => setDataset(ds))
        .catch(() => {
          // non-fatal; keep recommendation applied
        });
    }
  };

  const initDraftFromDataset = (ds: DatasetPayload) => {
    const usable = ds.profile.columns.filter((c) => !c.is_sensitive_candidate);
    const firstCat = usable.find(
      (c) => c.inferred_role === "binary" || c.inferred_role === "categorical"
    );
    const firstCont = usable.find(
      (c) =>
        c.inferred_role === "continuous_skewed" || c.inferred_role === "continuous_normal"
    );
    const secondBin = usable.find(
      (c) => c.inferred_role === "binary" && c.name !== firstCat?.name
    );
    setDraft((prev) => ({
      ...prev,
      group: firstCat?.name ?? "",
      outcome: firstCont?.name ?? secondBin?.name ?? "",
      factor2: "",
      paired_by: "",
      predictors: [],
      variables: [],
      positive_label: "",
      reference_levels: {},
      alternative: "two-sided",
    }));
  };

  const handleUploadFile = async (file: File) => {
    invalidatePendingRun();
    setErrorMsg(null);
    setLoadingData(true);
    setStatusText(`正在解析数据文件：${file.name}...`);
    try {
      const ds = await uploadDataset(file, "");
      invalidatePendingRun();
      setDataset(ds);
      setRecommendation(null);
      initDraftFromDataset(ds);
      setActiveModule("data_qc");
      setStatusText(`已载入 ${ds.filename}（N=${ds.row_count}, P=${ds.col_count}）`);
    } catch (err) {
      setErrorMsg((err as Error).message);
      setStatusText("数据导入失败");
    } finally {
      setLoadingData(false);
    }
  };

  const handleLoadDemo = async () => {
    invalidatePendingRun();
    setErrorMsg(null);
    setLoadingData(true);
    setStatusText("正在载入内置临床护理模拟演示集...");
    try {
      const ds = await loadDemoDataset();
      invalidatePendingRun();
      setDataset(ds);
      setRecommendation(null);
      initDraftFromDataset(ds);
      setStatusText(`已载入演示数据集 ${ds.filename}（N=${ds.row_count}, P=${ds.col_count}）`);
    } catch (err) {
      setErrorMsg((err as Error).message);
      setStatusText("演示集载入失败");
    } finally {
      setLoadingData(false);
    }
  };

  const handleTogglePrivacy = async () => {
    if (!dataset) return;
    invalidatePendingRun();
    setErrorMsg(null);
    setLoadingData(true);
    try {
      const nextEnabled = !dataset.privacy_applied;
      const ds = await togglePrivacy(dataset.dataset_id, nextEnabled, "redact");
      invalidatePendingRun();
      setDataset(ds);
      setStatusText(
        ds.privacy_applied
          ? `已执行敏感标识列脱敏（${ds.masked_columns.join("、")}）`
          : "已恢复原始展示视图（未脱敏）"
      );
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setLoadingData(false);
    }
  };

  const handleApplyPrivacyMode = async (enabled: boolean, mode: "redact" | "hash") => {
    if (!dataset) return;
    invalidatePendingRun();
    setErrorMsg(null);
    setLoadingData(true);
    try {
      const ds = await togglePrivacy(dataset.dataset_id, enabled, mode);
      invalidatePendingRun();
      setDataset(ds);
      setStatusText(
        ds.privacy_applied
          ? `已按「${mode === "hash" ? "SHA-256 哈希" : "文字遮蔽"}」模式完成脱敏`
          : "已取消脱敏"
      );
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setLoadingData(false);
    }
  };

  const handleApplyMissingCodes = async (enabled: boolean, codes: string[]) => {
    if (!dataset) return;
    invalidatePendingRun();
    setErrorMsg(null);
    setLoadingData(true);
    try {
      const ds = await updateDatasetMissingCodes(dataset.dataset_id, enabled, codes);
      invalidatePendingRun();
      setDataset(ds);
      setStatusText(
        enabled
          ? `已应用自定义缺失编码清洗：${codes.join(", ")}`
          : "已关闭自定义缺失编码清洗（真实 999 等数值已保留）"
      );
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setLoadingData(false);
    }
  };

  const handleCycleScale = async (colName: string, nextScale: ScaleOverride) => {
    if (!dataset) return;
    invalidatePendingRun();
    setErrorMsg(null);
    const nextOverrides: Record<string, ScaleOverride> = {
      ...(dataset.scale_overrides ?? {}),
      [colName]: nextScale,
    };
    try {
      const ds = await updateDatasetScales(dataset.dataset_id, nextOverrides);
      invalidatePendingRun();
      setDataset(ds);
      const zh =
        nextScale === "continuous"
          ? "连续变量"
          : nextScale === "ordinal"
            ? "有序分类（等级资料）"
            : "无序分类变量";
      setStatusText(`已将变量「${colName}」测量尺度修正为：${zh}`);
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  const handleAssignRole = (
    colName: string,
    role: "group" | "outcome" | "predictor" | "variable"
  ) => {
    updateDraft((prev) => {
      if (role === "group") return { ...prev, group: colName };
      if (role === "outcome") return { ...prev, outcome: colName, positive_label: "" };
      if (role === "predictor") {
        if (prev.predictors.includes(colName)) return prev;
        return { ...prev, predictors: [...prev.predictors, colName] };
      }
      const exists = prev.variables.includes(colName);
      return {
        ...prev,
        variables: exists
          ? prev.variables.filter((v) => v !== colName)
          : [...prev.variables, colName],
      };
    });
  };

  const handleSelectModule = (mod: WorkbenchModule) => {
    setActiveModule(mod);
    const defId = MODULE_DEFAULT_PROTOCOL[mod];
    if (defId && protocols.some((p) => p.id === defId)) {
      updateDraft((prev) => ({
        ...prev,
        final_protocol_id: defId,
        alternative: "two-sided",
      }));
    }
  };

  const handleSelectProtocolFromCatalog = (p: ProtocolItem) => {
    updateDraft((prev) => ({
      ...prev,
      final_protocol_id: p.id,
      alternative: "two-sided",
    }));
    setActiveModule(p.menu_group);
    setStatusText(`已切换统计协议：${p.title_zh}（${p.id}）`);
  };

  const handleRunCdssMatch = async () => {
    if (!dataset || !cdssInput.trim()) return;
    invalidatePendingRun();
    setErrorMsg(null);
    setCdssLoading(true);
    setStatusText("正在基于脱敏字段画像生成分析方案...");
    try {
      const rec = await recommendPlan(dataset.dataset_id, cdssInput.trim());
      setRecommendation(rec);
      applyPlanToDraft(rec);
      if (rec.status === "needs_more_info") {
        setStatusText(`方案待补充信息：${rec.protocol_title_zh}`);
      } else {
        setStatusText(`方案已生成：${rec.protocol_title_zh}（待人工复核确认）`);
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setCdssLoading(false);
    }
  };

  const handlePickSuggestion = (suggestion: SuggestedAnalysis) => {
    invalidatePendingRun();
    setCdssInput(suggestion.query_text);
    setRecommendation(suggestion.plan);
    applyPlanToDraft(suggestion.plan);
    setStatusText(`已载入推荐方案：${suggestion.title}（待人工复核确认）`);
  };

  const handleExecute = async () => {
    if (!dataset || !activeProtocol) return;
    const missingRoles = getMissingRequiredRoles(activeProtocol, draft);
    if (missingRoles.length > 0) {
      setErrorMsg(`当前方案缺少必需变量：${missingRoles.join("、")}，请先在专家抽屉或变量栏补选后再执行。`);
      return;
    }
    const { effectiveAlternative, effectiveCiLevel } = buildExecutionParams(
      activeProtocol,
      dataset,
      draft
    );
    const requestPayload = {
      dataset_id: dataset.dataset_id,
      user_input: cdssInput || activeProtocol.title_zh,
      recommended_protocol_id:
        recommendation?.recommended_protocol_id ?? activeProtocol.id,
      final_protocol_id: activeProtocol.id,
      outcome: draft.outcome,
      group: draft.group || null,
      factor2: draft.factor2 || null,
      paired_by: draft.paired_by || null,
      predictors: draft.predictors,
      variables: draft.variables,
      positive_label: draft.positive_label || null,
      reference_label: draft.reference_levels[draft.group] || null,
      reference_levels: draft.reference_levels,
      scale_overrides: dataset.scale_overrides,
      alpha: draft.alpha,
      ci_level: effectiveCiLevel,
      alternative: effectiveAlternative,
      review_reason: draft.review_reason,
      cross_validate_r: draft.cross_validate_r && activeProtocol.dual_engine,
      generate_figure: true,
    };
    await runGuardedExecution(
      execGuardRef.current,
      () => executeAnalysis(requestPayload),
      {
        onStart: () => {
          setErrorMsg(null);
          setExecuting(true);
          setStatusText(`正在执行 ${activeProtocol.title_zh}...`);
        },
        onSuccess: (res) => {
          setRunData(res);
          if (activeModule === "data_qc" || activeModule === "protocol_catalog") {
            setActiveModule(activeProtocol.menu_group);
          }
          const badgeText =
            res.cross_engine_summary?.supported === false
              ? "单引擎汇总（口径/结构已核）"
              : res.cross_engine_summary?.fallback_to_python
                ? "R 异常已回退 Python 单引擎"
                : res.cross_engine_summary?.passed
                  ? "双引擎一致 PASS"
                  : "分析完成";
          setStatusText(`${activeProtocol.title_zh} 执行完成 · ${badgeText}`);
        },
        onError: (err) => {
          setErrorMsg((err as Error).message);
          setStatusText("分析执行失败，请检查变量与参数配置");
        },
        onFinishCurrent: () => {
          setExecuting(false);
        },
      }
    );
  };

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#E9EEF4] text-[#1E293B]">
      {/* 1. Minimalist Single-Layer Top Bar (42px) */}
      <EmrHeaderBar
        branding={branding}
        systemInfo={systemInfo}
        dataset={dataset}
        loadingData={loadingData}
        uiMode={uiMode}
        onChangeUiMode={(m) => {
          setUiMode(m);
          if (m === "pro_workbench" && runData && activeProtocol) {
            setActiveModule(activeProtocol.menu_group);
          }
        }}
        onUploadFile={handleUploadFile}
        onLoadDemo={handleLoadDemo}
        onTogglePrivacy={handleTogglePrivacy}
        onOpenSettings={() => setSettingsOpen(true)}
      />

      {/* Compact Inline Error Banner */}
      {errorMsg ? (
        <div className="flex shrink-0 items-center justify-between border-b border-[#C03221]/40 bg-[#fef2f2] px-3 py-1 text-[12px] text-[#991b1b]">
          <span className="flex items-center gap-1.5">
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-[#C03221]" />
            {errorMsg}
          </span>
          <button
            type="button"
            onClick={() => setErrorMsg(null)}
            className="rounded-[2px] p-0.5 hover:bg-[#fee2e2]"
            aria-label="关闭错误提示"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* 2. Mode Switch: Default AI Flow vs Lossless V1.1 Three-Pane Workbench */}
      {uiMode === "ai_flow" ? (
        <AiFlowView
          dataset={dataset}
          loadingData={loadingData}
          protocols={protocols}
          activeProtocol={activeProtocol}
          cdssInput={cdssInput}
          cdssLoading={cdssLoading}
          recommendation={recommendation}
          draft={draft}
          rAvailable={Boolean(systemInfo?.r_engine.available)}
          rVersion={systemInfo?.r_engine.version ?? undefined}
          executing={executing}
          runData={runData}
          onUploadFile={handleUploadFile}
          onLoadDemo={handleLoadDemo}
          onOpenDataQc={() => setDataQcOpen(true)}
          onCdssInputChange={setCdssInput}
          onGeneratePlan={handleRunCdssMatch}
          onPickSuggestion={handlePickSuggestion}
          onExecute={handleExecute}
          onOpenExpertDrawer={() => setExpertDrawerOpen(true)}
          onSelectProtocol={handleSelectProtocolFromCatalog}
          onApplyMissingCodes={handleApplyMissingCodes}
          onApplyPrivacy={handleApplyPrivacyMode}
        />
      ) : (
        <>
          <ModuleMenuBar
            activeModule={activeModule}
            protocolCount={protocols.length || 16}
            onSelect={handleSelectModule}
          />
          <div className="flex min-h-0 flex-1 overflow-hidden">
            <VariableDictPane
              dataset={dataset}
              activeProtocol={activeProtocol}
              collapsed={dictCollapsed}
              onToggleCollapse={() => setDictCollapsed((v) => !v)}
              onCycleScale={handleCycleScale}
              onAssignRole={handleAssignRole}
            />
            <OrderConfigPane
              activeModule={activeModule}
              protocols={protocols}
              dataset={dataset}
              rAvailable={Boolean(systemInfo?.r_engine.available)}
              cdssInput={cdssInput}
              cdssLoading={cdssLoading}
              recommendation={recommendation}
              draft={draft}
              executing={executing}
              onCdssInputChange={setCdssInput}
              onRunCdssMatch={handleRunCdssMatch}
              onApplyRecommendation={() => recommendation && applyPlanToDraft(recommendation)}
              onDismissRecommendation={() => setRecommendation(null)}
              onChangeDraft={updateDraft}
              onExecute={handleExecute}
            />
            <ReportViewPane
              activeModule={activeModule}
              dataset={dataset}
              protocols={protocols}
              runData={runData}
              loadingData={loadingData}
              onSelectProtocol={handleSelectProtocolFromCatalog}
              onApplyMissingCodes={handleApplyMissingCodes}
              onApplyPrivacy={handleApplyPrivacyMode}
              onLoadDemo={handleLoadDemo}
            />
          </div>
        </>
      )}

      {/* 3. Bottom Desktop Status Bar (26px) */}
      <StatusFooterBar statusText={statusText} systemInfo={systemInfo} />

      {/* On-Demand Drawers (Shared Losslessly) */}
      <ExpertTuningDrawer
        open={expertDrawerOpen}
        protocols={protocols}
        dataset={dataset}
        draft={draft}
        rAvailable={Boolean(systemInfo?.r_engine.available)}
        rVersion={systemInfo?.r_engine.version ?? undefined}
        onClose={() => setExpertDrawerOpen(false)}
        onChangeDraft={updateDraft}
        onCycleScale={handleCycleScale}
      />

      <DataQcDrawer
        open={dataQcOpen}
        dataset={dataset}
        onClose={() => setDataQcOpen(false)}
        onApplyMissingCodes={handleApplyMissingCodes}
        onApplyPrivacy={handleApplyPrivacyMode}
      />

      <SettingsDrawer
        open={settingsOpen}
        initialSettings={systemInfo?.llm_settings ?? null}
        privacyStatus={systemInfo?.privacy_status ?? null}
        onClose={() => setSettingsOpen(false)}
        onSaved={(llm_settings, privacy_status) => {
          setSystemInfo((prev) =>
            prev ? { ...prev, llm_settings, privacy_status } : prev
          );
          setStatusText(`模型配置已更新：${privacy_status.label}`);
        }}
      />
    </div>
  );
}
