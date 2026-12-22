import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Check, Copy, Download, FileArchive, FileText, Image as ImageIcon, Search } from "lucide-react";
import type {
  DatasetPayload,
  ExecuteResponse,
  ProtocolItem,
  WorkbenchModule,
} from "../types";

type ReportTab = "table" | "validation" | "figure" | "audit";

interface ReportViewPaneProps {
  activeModule: WorkbenchModule;
  dataset: DatasetPayload | null;
  protocols: ProtocolItem[];
  runData: ExecuteResponse | null;
  loadingData: boolean;
  onSelectProtocol: (protocol: ProtocolItem) => void;
  onApplyMissingCodes: (enabled: boolean, codes: string[]) => void;
  onApplyPrivacy: (enabled: boolean, mode: "redact" | "hash") => void;
  onLoadDemo: () => void;
}

export function ReportViewPane({
  activeModule,
  dataset,
  protocols,
  runData,
  loadingData,
  onSelectProtocol,
  onApplyMissingCodes,
  onApplyPrivacy,
  onLoadDemo,
}: ReportViewPaneProps) {
  const [reportTab, setReportTab] = useState<ReportTab>("table");
  const [copied, setCopied] = useState(false);
  const [catalogSearch, setCatalogSearch] = useState("");
  const [customMissingEnabled, setCustomMissingEnabled] = useState(false);
  const [customMissingText, setCustomMissingText] = useState("999, -99, -");
  const [auditView, setAuditView] = useState<"markdown" | "json">("markdown");

  useEffect(() => {
    const activeCodes = dataset?.cleaning_report.custom_missing_codes ?? [];
    if (activeCodes.length > 0) {
      setCustomMissingEnabled(true);
      setCustomMissingText(activeCodes.join(", "));
    } else {
      setCustomMissingEnabled(false);
    }
  }, [dataset?.dataset_id, dataset?.cleaning_report.custom_missing_codes]);

  const filteredCatalog = useMemo(() => {
    const q = catalogSearch.trim().toLowerCase();
    if (!q) return protocols;
    return protocols.filter(
      (p) =>
        p.id.toLowerCase().includes(q) ||
        p.title_zh.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q)
    );
  }, [protocols, catalogSearch]);

  const handleCopyText = async (txt: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  // --- View 1: 16-Protocol Full Registry Catalog ---
  if (activeModule === "protocol_catalog") {
    return (
      <main className="flex min-w-0 flex-1 flex-col bg-white">
        <div className="flex h-[32px] shrink-0 items-center justify-between border-b border-[#C9D3DF] bg-[#EDF2F7] px-3">
          <span className="text-[12px] font-semibold text-[#124076]">
            全量 YAML 统计协议注册库（共 {protocols.length} 项）
          </span>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-[#64748B]" />
            <input
              type="text"
              value={catalogSearch}
              onChange={(e) => setCatalogSearch(e.target.value)}
              placeholder="检索协议 ID / 名称 / 分类"
              className="h-[22px] w-[200px] rounded-[2px] border border-[#C9D3DF] bg-white pl-6 pr-2 text-[11px] outline-none focus:border-[#16599C]"
            />
          </div>
        </div>
        <div className="his-scroll flex-1 overflow-auto p-3">
          <div className="overflow-x-auto border border-[#C9D3DF]">
            <table className="w-full border-collapse text-left text-[11.5px]">
              <thead className="bg-[#F5F7FA] text-[#1E293B]">
                <tr className="border-b border-[#C9D3DF]">
                  <th className="px-2 py-1.5 font-semibold whitespace-nowrap">协议编号</th>
                  <th className="px-2 py-1.5 font-semibold whitespace-nowrap">规范名称</th>
                  <th className="px-1.5 py-1.5 font-semibold whitespace-nowrap">分类</th>
                  <th className="px-1.5 py-1.5 font-semibold whitespace-nowrap">单侧</th>
                  <th className="px-1.5 py-1.5 font-semibold whitespace-nowrap">引擎</th>
                  <th className="px-2 py-1.5 font-semibold whitespace-nowrap text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {filteredCatalog.map((p) => (
                  <tr key={p.id} className="hover:bg-[#F5F7FA]">
                    <td className="px-2 py-1.5 font-mono text-[10.5px] text-[#124076]">
                      <div>{p.id}</div>
                      <div className="text-[9.5px] text-[#64748B]">
                        角色: {p.required_roles.join(", ")}
                      </div>
                    </td>
                    <td className="px-2 py-1.5 font-medium text-[#0F172A]">
                      <span>{p.title_zh}</span>
                      {p.is_clinical_core ? (
                        <span className="ml-1 rounded-[2px] border border-[#16599C]/40 bg-[#eff6ff] px-1 text-[9.5px] font-normal text-[#16599C] whitespace-nowrap">
                          核心
                        </span>
                      ) : null}
                    </td>
                    <td className="px-1.5 py-1.5 text-[#334155] whitespace-nowrap">{p.category}</td>
                    <td className="px-1.5 py-1.5 whitespace-nowrap">
                      {p.supports_alternative ? (
                        <span className="text-[#1B7A56]">支持</span>
                      ) : (
                        <span className="text-[#64748B]">双侧</span>
                      )}
                    </td>
                    <td className="px-1.5 py-1.5 whitespace-nowrap">
                      {p.dual_engine ? (
                        <span className="font-mono text-[10.5px] text-[#124076]">Py+R</span>
                      ) : (
                        <span className="font-mono text-[10.5px] text-[#475569]">Py汇总</span>
                      )}
                    </td>
                    <td className="px-2 py-1.5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => onSelectProtocol(p)}
                        className="rounded-[2px] border border-[#16599C] bg-white px-2 py-0.5 text-[11px] font-medium text-[#16599C] hover:bg-[#16599C] hover:text-white"
                      >
                        选用
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </main>
    );
  }

  // --- View 2: Data View & Quality Control ---
  if (activeModule === "data_qc") {
    const potentialCodes = dataset?.cleaning_report.detected_potential_missing_codes ?? {};
    const hasPotential = Object.keys(potentialCodes).length > 0;
    const mixedCols = dataset?.cleaning_report.mixed_type_columns ?? [];

    return (
      <main className="flex min-w-0 flex-1 flex-col bg-white">
        <div className="flex h-[32px] shrink-0 items-center justify-between border-b border-[#C9D3DF] bg-[#EDF2F7] px-3">
          <span className="text-[12px] font-semibold text-[#124076]">
            数据视图与质控（前 20 行预览）
          </span>
          {dataset ? (
            <span className="font-mono text-[11px] tabular-nums whitespace-nowrap text-[#475569]">
              SHA-256: {dataset.dataset_hash.slice(0, 12)} · 编码: {dataset.encoding ?? "binary"}
            </span>
          ) : null}
        </div>

        <div className="his-scroll flex-1 space-y-3 overflow-auto p-3">
          {!dataset ? (
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-6 text-center">
              <div className="text-[13px] font-semibold text-[#1E293B]">
                当前未载入临床数据文件
              </div>
              <p className="mt-1 text-[12px] text-[#475569]">
                支持导入 .csv（UTF-8 / UTF-8-SIG / GB18030 / GBK）、.xlsx 及 SPSS .sav 文件，保留变量标签。
              </p>
              <button
                type="button"
                disabled={loadingData}
                onClick={onLoadDemo}
                className="mt-3 rounded-[2px] bg-[#16599C] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#0F467E]"
              >
                载入临床护理模拟演示集（N=120）
              </button>
            </div>
          ) : (
            <>
              {/* Compact QC Summary Strip */}
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
                  <div className="text-[10.5px] text-[#64748B]">样本量 / 变量数</div>
                  <div className="font-mono text-[13px] font-semibold tabular-nums text-[#0F172A]">
                    N={dataset.row_count} / P={dataset.col_count}
                  </div>
                </div>
                <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
                  <div className="text-[10.5px] text-[#64748B]">缺失单元格 / 缺失率</div>
                  <div className="font-mono text-[13px] font-semibold tabular-nums text-[#0F172A]">
                    {dataset.profile.total_missing_cells} ({(dataset.profile.overall_missing_rate * 100).toFixed(2)}%)
                  </div>
                </div>
                <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
                  <div className="text-[10.5px] text-[#64748B]">敏感标识列（PII）</div>
                  <div className="truncate text-[12px] font-semibold text-[#1E293B]">
                    {dataset.profile.sensitive_columns.length > 0
                      ? dataset.profile.sensitive_columns.join("、")
                      : "未检出"}
                  </div>
                </div>
                <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
                  <div className="text-[10.5px] text-[#64748B]">脱敏处理</div>
                  <div className="mt-0.5 flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => onApplyPrivacy(true, "redact")}
                      className={`rounded-[2px] border px-1.5 py-0.5 text-[10.5px] ${
                        dataset.privacy_applied && dataset.privacy_mode === "redact"
                          ? "border-[#1B7A56] bg-[#1B7A56] text-white"
                          : "border-[#C9D3DF] bg-white text-[#334155] hover:bg-[#EDF2F7]"
                      }`}
                    >
                      文字遮蔽
                    </button>
                    <button
                      type="button"
                      onClick={() => onApplyPrivacy(true, "hash")}
                      className={`rounded-[2px] border px-1.5 py-0.5 text-[10.5px] ${
                        dataset.privacy_applied && dataset.privacy_mode === "hash"
                          ? "border-[#1B7A56] bg-[#1B7A56] text-white"
                          : "border-[#C9D3DF] bg-white text-[#334155] hover:bg-[#EDF2F7]"
                      }`}
                    >
                      SHA-256 哈希
                    </button>
                  </div>
                </div>
              </div>

              {/* Opt-in Custom Missing Codes Control (default OFF to protect real 999 values) */}
              <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-2 text-[11.5px]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="flex items-center gap-1.5 font-medium text-[#1E293B]">
                    <input
                      type="checkbox"
                      checked={customMissingEnabled}
                      onChange={(e) => {
                        const checked = e.target.checked;
                        setCustomMissingEnabled(checked);
                        const codes = customMissingText
                          .split(/[,，;\s]+/)
                          .map((s) => s.trim())
                          .filter(Boolean);
                        onApplyMissingCodes(checked, codes);
                      }}
                    />
                    启用自定义缺失编码清洗（默认关闭，防止误删真实数值 999）
                  </label>
                  {customMissingEnabled ? (
                    <div className="flex items-center gap-1.5">
                      <input
                        type="text"
                        value={customMissingText}
                        onChange={(e) => setCustomMissingText(e.target.value)}
                        className="h-[24px] w-[140px] rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11px]"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          const codes = customMissingText
                            .split(/[,，;\s]+/)
                            .map((s) => s.trim())
                            .filter(Boolean);
                          onApplyMissingCodes(true, codes);
                        }}
                        className="h-[24px] rounded-[2px] border border-[#16599C] bg-white px-2 text-[11px] text-[#16599C] hover:bg-[#EDF2F7]"
                      >
                        应用
                      </button>
                    </div>
                  ) : null}
                </div>
                {hasPotential ? (
                  <div className="mt-1.5 flex items-start gap-1.5 text-[11px] text-[#92400E]">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#B45309]" />
                    <span>
                      检测到疑似自定义缺失编码：
                      {Object.entries(potentialCodes)
                        .map(
                          ([col, mp]) =>
                            `${col}(${Object.entries(mp)
                              .map(([tok, cnt]) => `${tok}×${cnt}`)
                              .join(",")})`
                        )
                        .join("；")}
                      。默认按真实值保留，如需清洗请勾选上方开关。
                    </span>
                  </div>
                ) : null}
                {mixedCols.length > 0 ? (
                  <div className="mt-1 text-[11px] text-[#C03221]">
                    混合类型列告警：
                    {mixedCols
                      .map((m) => `${m.column}（异常文本 ${m.invalid_count} 处）`)
                      .join("；")}
                  </div>
                ) : null}
              </div>

              {/* Compact Data Preview Table */}
              <div className="overflow-x-auto border border-[#C9D3DF]">
                <table className="w-full border-collapse text-left text-[11.5px]">
                  <thead className="bg-[#EDF2F7] text-[#124076]">
                    <tr className="border-b border-[#C9D3DF]">
                      <th className="px-2 py-1 font-mono font-semibold text-[#64748B]">#</th>
                      {dataset.columns.map((col) => (
                        <th
                          key={col}
                          className="px-2.5 py-1 font-semibold whitespace-nowrap border-l border-[#DCE3EC]"
                        >
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {dataset.preview_rows.map((row, rIdx) => (
                      <tr key={rIdx} className="hover:bg-[#F5F7FA]">
                        <td className="px-2 py-1 font-mono tabular-nums text-[#64748B]">
                          {rIdx + 1}
                        </td>
                        {dataset.columns.map((col) => {
                          const val = row[col];
                          const isNull = val === null || val === undefined || val === "";
                          return (
                            <td
                              key={col}
                              className={`border-l border-[#E2E8F0] px-2.5 py-1 tabular-nums whitespace-nowrap ${
                                isNull ? "text-[#B45309] italic" : "text-[#1E293B]"
                              }`}
                            >
                              {isNull ? "NA" : String(val)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </main>
    );
  }

  // --- View 3: Clinical Laboratory Statistical Report ---
  const cross = runData?.cross_engine_summary;
  const isSingleEngineTable1 =
    runData?.result.method === "table_one" || (cross && cross.supported === false);

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-white">
      {/* Top Report Header Bar */}
      <div className="flex min-h-[42px] shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#C9D3DF] bg-[#EDF2F7] px-3 py-1.5">
        {runData ? (
          <>
            <div className="flex min-w-0 flex-wrap items-center gap-2 text-[11.5px]">
              <span className="font-mono font-semibold text-[#124076]">
                {runData.result.protocol_id}
              </span>
              <span className="text-[#94A3B8]">|</span>
              <span className="font-mono tabular-nums text-[#475569]">
                {new Date(runData.timestamp).toLocaleString("zh-CN", { hour12: false })}
              </span>
              <span className="hidden font-mono text-[#64748B] xl:inline">
                SHA:{runData.dataset_hash.slice(0, 8)}
              </span>

              {/* Verification Stamp Badge */}
              {isSingleEngineTable1 ? (
                <span className="rounded-[2px] border border-[#124076]/40 bg-[#F5F7FA] px-2 py-0.5 text-[11px] font-semibold text-[#124076]">
                  单引擎汇总（口径/结构已核）
                </span>
              ) : cross?.fallback_to_python ? (
                <span className="rounded-[2px] border border-[#B45309]/60 bg-[#fffbeb] px-2 py-0.5 text-[11px] font-semibold text-[#92400E]">
                  R 执行失败，已回退 Python 单引擎
                </span>
              ) : cross?.passed === true ? (
                <span className="rounded-[2px] border border-[#1B7A56] bg-[#ecfdf5] px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums text-[#1B7A56]">
                  双引擎一致 PASS · 最大相对误差{" "}
                  {(cross.max_continuous_rel_diff ?? 0).toExponential(2)}
                </span>
              ) : cross?.passed === false ? (
                <span className="rounded-[2px] border border-[#C03221] bg-[#fef2f2] px-2 py-0.5 text-[11px] font-semibold text-[#C03221]">
                  双引擎校验未通过（失败 {cross.failed_count ?? 0} 项）
                </span>
              ) : (
                <span className="rounded-[2px] border border-[#C9D3DF] bg-white px-2 py-0.5 text-[11px] text-[#334155]">
                  Python 单引擎已执行
                </span>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
              <a
                href={runData.export_docx_url}
                className="flex h-[24px] items-center gap-1 rounded-[2px] border border-[#16599C] bg-white px-2 text-[11px] font-medium text-[#16599C] hover:bg-[#16599C] hover:text-white"
              >
                <FileText className="h-3 w-3" />
                导出 Word 三线表
              </a>
              {runData.figure_urls.png ? (
                <a
                  href={runData.figure_urls.png}
                  download={`${runData.result.protocol_id}_300dpi.png`}
                  className="flex h-[24px] items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11px] font-medium text-[#334155] hover:bg-[#F5F7FA]"
                >
                  <ImageIcon className="h-3 w-3" />
                  导出 300dpi 图
                </a>
              ) : null}
              <a
                href={runData.export_bundle_url}
                className="flex h-[24px] items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11px] font-medium text-[#334155] hover:bg-[#F5F7FA]"
              >
                <FileArchive className="h-3 w-3" />
                打包审计 ZIP
              </a>
            </div>
          </>
        ) : (
          <span className="text-[12px] font-semibold text-[#124076]">
            临床统计检验报告区
          </span>
        )}
      </div>

      {/* Internal Report Tabs */}
      {runData ? (
        <div className="flex h-[30px] shrink-0 items-center overflow-x-auto border-b border-[#C9D3DF] bg-[#F5F7FA] px-2">
          {(
            [
              ["table", "标准三线表与结果描述"],
              ["validation", "双引擎校验与决策溯源"],
              ["figure", "出版级图表 (300dpi)"],
              ["audit", "审计记录 (JSON/MD)"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setReportTab(id)}
              className={`h-full border-b-2 px-3 text-[11.5px] font-medium whitespace-nowrap ${
                reportTab === id
                  ? "border-[#16599C] bg-white font-semibold text-[#124076]"
                  : "border-transparent text-[#475569] hover:text-[#124076]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      ) : null}

      {/* Report Content */}
      <div className="his-scroll flex-1 overflow-auto p-3.5">
        {!runData ? (
          <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-6 text-center">
            <div className="text-[13px] font-semibold text-[#1E293B]">
              尚未生成统计检验报告
            </div>
            <p className="mt-1 text-[12px] text-[#475569]">
              请在左侧确认数据集与变量角色，在中栏核对协议与高级参数后点击「人工复核确认并执行分析」。
            </p>
          </div>
        ) : reportTab === "table" ? (
          <div className="space-y-4">
            {/* Standard Chinese Medical Three-Line Table */}
            <div>
              <div className="mb-2 text-center text-[13.5px] font-bold text-[#0F172A]">
                {runData.three_line_table.title}
              </div>
              <div className="overflow-x-auto">
                <table className="three-line-table">
                  <thead>
                    <tr>
                      {runData.three_line_table.headers.map((h, i) => (
                        <th key={i}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {runData.three_line_table.rows.map((row, rIdx) => (
                      <tr key={rIdx}>
                        {row.map((cell, cIdx) => (
                          <td key={cIdx}>{cell}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {runData.three_line_table.footnotes.length > 0 ? (
                <div className="mt-1.5 space-y-0.5 text-[11px] leading-relaxed text-[#475569]">
                  {runData.three_line_table.footnotes.map((fn, i) => (
                    <div key={i}>{fn}</div>
                  ))}
                </div>
              ) : null}
            </div>

            {/* Deterministic Chinese Paper Prose */}
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-3">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-[12px] font-semibold text-[#124076]">
                  统计学方法与结果描述（确定性模板生成）
                </span>
                <button
                  type="button"
                  onClick={() => handleCopyText(runData.narrative.full_text)}
                  className="flex items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 py-0.5 text-[11px] text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                >
                  {copied ? (
                    <>
                      <Check className="h-3 w-3 text-[#1B7A56]" />
                      已复制
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      复制全文
                    </>
                  )}
                </button>
              </div>
              <div className="space-y-2 text-[12.5px] leading-relaxed text-[#1E293B]">
                <p>
                  <strong className="font-semibold text-[#0F172A]">【统计学方法】</strong>
                  {runData.narrative.methods_section}
                </p>
                <p>
                  <strong className="font-semibold text-[#0F172A]">【结果】</strong>
                  {runData.narrative.results_section}
                </p>
              </div>
            </div>
          </div>
        ) : reportTab === "validation" ? (
          <div className="space-y-4">
            {/* Prerequisite Decision Trace */}
            <div>
              <div className="mb-1.5 text-[12px] font-semibold text-[#124076]">
                前置假设检验与自动分流溯源
              </div>
              {runData.result.decision_trace.length > 0 ? (
                <div className="overflow-x-auto border border-[#C9D3DF]">
                  <table className="w-full border-collapse text-left text-[12px]">
                    <thead className="bg-[#F5F7FA]">
                      <tr className="border-b border-[#C9D3DF]">
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">阶段</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">检验项</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">统计量</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">P 值</th>
                        <th className="px-2.5 py-1.5 font-semibold">判定与分流依据</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {runData.result.decision_trace.map((step, i) => (
                        <tr key={i}>
                          <td className="px-2.5 py-1.5 font-medium whitespace-nowrap text-[#124076]">
                            {step.stage}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono text-[11px] whitespace-nowrap text-[#475569]">
                            {step.check_name}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums whitespace-nowrap">
                            {step.statistic !== null ? step.statistic.toFixed(4) : "—"}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums whitespace-nowrap">
                            {step.p_value !== null ? step.p_value.toFixed(4) : "—"}
                          </td>
                          <td className="px-2.5 py-1.5 text-[#1E293B]">{step.decision}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-3 py-2 text-[12px] text-[#475569]">
                  当前协议按固定模型执行，无前置分支切换步骤。
                </div>
              )}
            </div>

            {/* Dual-Engine Comparison Table */}
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-[12px] font-semibold text-[#124076]">
                  Python vs R 交叉验证数值明细
                </span>
                {cross?.max_diff_text ? (
                  <span className="font-mono text-[11px] tabular-nums text-[#475569]">
                    {cross.max_diff_text}
                  </span>
                ) : null}
              </div>

              {isSingleEngineTable1 ? (
                <div className="rounded-[2px] border border-[#124076]/30 bg-[#F5F7FA] px-3 py-2 text-[12px] text-[#124076]">
                  {cross?.message ??
                    "Table 1 综合汇总表采用 Python 单引擎汇总模式（已完成正态性与理论频数判定）。如需对单指标执行 R 双引擎交叉验证，请切换至组间比较或列联表协议。"}
                </div>
              ) : cross?.fallback_to_python ? (
                <div className="rounded-[2px] border border-[#B45309]/50 bg-[#fffbeb] px-3 py-2 text-[12px] text-[#92400E]">
                  {cross.message ?? "R 双引擎交叉验证执行失败，当前报告为 Python 单引擎结果，未标记为双引擎 PASS。"}
                </div>
              ) : cross && cross.comparisons.length > 0 ? (
                <div className="overflow-x-auto border border-[#C9D3DF]">
                  <table className="w-full border-collapse text-left text-[11.5px]">
                    <thead className="bg-[#F5F7FA]">
                      <tr className="border-b border-[#C9D3DF]">
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">指标路径</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">Python 引擎</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">R 引擎</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">误差明细</th>
                        <th className="px-2.5 py-1.5 font-semibold whitespace-nowrap">状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {cross.comparisons.map((c, i) => (
                        <tr key={i} className="hover:bg-[#F8FAFC]">
                          <td className="px-2.5 py-1 font-mono text-[11px] whitespace-nowrap">
                            {c.path}
                          </td>
                          <td className="px-2.5 py-1 font-mono tabular-nums whitespace-nowrap">
                            {c.python_value !== null ? c.python_value.toPrecision(10) : "—"}
                          </td>
                          <td className="px-2.5 py-1 font-mono tabular-nums whitespace-nowrap">
                            {c.r_value !== null ? c.r_value.toPrecision(10) : "—"}
                          </td>
                          <td className="px-2.5 py-1 font-mono text-[11px] tabular-nums whitespace-nowrap text-[#475569]">
                            {c.detail}
                          </td>
                          <td className="px-2.5 py-1 whitespace-nowrap">
                            <span
                              className={`rounded-[2px] border px-1.5 py-0 text-[10.5px] font-semibold ${
                                c.passed
                                  ? "border-[#1B7A56] bg-[#ecfdf5] text-[#1B7A56]"
                                  : "border-[#C03221] bg-[#fef2f2] text-[#C03221]"
                              }`}
                            >
                              {c.passed ? "一致" : "偏差"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] px-3 py-2 text-[12px] text-[#475569]">
                  {cross?.message ?? "当前未启用双引擎交叉验证。"}
                </div>
              )}
            </div>
          </div>
        ) : reportTab === "figure" ? (
          <div>
            {runData.figure_urls.png ? (
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-end gap-1.5">
                  {(["svg", "pdf", "tiff", "png"] as const).map((fmt) =>
                    runData.figure_urls[fmt] ? (
                      <a
                        key={fmt}
                        href={runData.figure_urls[fmt]}
                        download={`${runData.result.protocol_id}_300dpi.${fmt}`}
                        className="flex h-[24px] items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11px] uppercase text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                      >
                        <Download className="h-3 w-3" />
                        {fmt}
                      </a>
                    ) : null
                  )}
                </div>
                <div className="flex justify-center overflow-x-auto border border-[#C9D3DF] bg-white p-3">
                  <img
                    src={runData.figure_urls.png}
                    alt="300 dpi 出版级统计图"
                    className="max-h-[460px] max-w-full object-contain"
                  />
                </div>
              </div>
            ) : (
              <div className="rounded-[2px] border border-[#DCE3EC] bg-[#F8FAFC] p-5 text-center text-[12px] text-[#475569]">
                当前统计协议未生成图形输出（如多元回归系数或列联表），可通过「导出 Word 三线表」或「打包审计 ZIP」获取完整报告。
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex gap-1">
                <button
                  type="button"
                  onClick={() => setAuditView("markdown")}
                  className={`h-[24px] rounded-[2px] border px-2.5 text-[11px] font-medium ${
                    auditView === "markdown"
                      ? "border-[#16599C] bg-[#16599C] text-white"
                      : "border-[#C9D3DF] bg-white text-[#334155]"
                  }`}
                >
                  审计报告 (Markdown)
                </button>
                <button
                  type="button"
                  onClick={() => setAuditView("json")}
                  className={`h-[24px] rounded-[2px] border px-2.5 text-[11px] font-medium ${
                    auditView === "json"
                      ? "border-[#16599C] bg-[#16599C] text-white"
                      : "border-[#C9D3DF] bg-white text-[#334155]"
                  }`}
                >
                  结构化记录 (JSON)
                </button>
              </div>
              <button
                type="button"
                onClick={() =>
                  handleCopyText(
                    auditView === "markdown"
                      ? runData.audit_markdown ?? ""
                      : JSON.stringify(runData.audit_record ?? {}, null, 2)
                  )
                }
                className="flex h-[24px] items-center gap-1 rounded-[2px] border border-[#C9D3DF] bg-white px-2 text-[11px] text-[#334155] hover:border-[#16599C]"
              >
                <Copy className="h-3 w-3" />
                复制
              </button>
            </div>
            <pre className="his-scroll max-h-[520px] overflow-auto rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-3 font-mono text-[11.5px] leading-relaxed text-[#1E293B]">
              {auditView === "markdown"
                ? runData.audit_markdown || "暂无审计 Markdown 摘要。"
                : JSON.stringify(runData.audit_record ?? {}, null, 2)}
            </pre>
          </div>
        )}
      </div>
    </main>
  );
}
