import { useEffect, useState } from "react";
import { AlertTriangle, X } from "lucide-react";
import type { DatasetPayload } from "../types";

interface DataQcDrawerProps {
  open: boolean;
  dataset: DatasetPayload | null;
  onClose: () => void;
  onApplyMissingCodes: (enabled: boolean, codes: string[]) => void;
  onApplyPrivacy: (enabled: boolean, mode: "redact" | "hash") => void;
}

export function DataQcDrawer({
  open,
  dataset,
  onClose,
  onApplyMissingCodes,
  onApplyPrivacy,
}: DataQcDrawerProps) {
  const [customMissingEnabled, setCustomMissingEnabled] = useState(false);
  const [customMissingText, setCustomMissingText] = useState("999, -99, -");

  useEffect(() => {
    const activeCodes = dataset?.cleaning_report.custom_missing_codes ?? [];
    if (activeCodes.length > 0) {
      setCustomMissingEnabled(true);
      setCustomMissingText(activeCodes.join(", "));
    } else {
      setCustomMissingEnabled(false);
    }
  }, [dataset?.dataset_id, dataset?.cleaning_report.custom_missing_codes]);

  if (!open || !dataset) return null;

  const potentialCodes = dataset.cleaning_report.detected_potential_missing_codes ?? {};
  const hasPotential = Object.keys(potentialCodes).length > 0;
  const mixedCols = dataset.cleaning_report.mixed_type_columns ?? [];

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#0f172a]/35">
      <div className="flex h-full w-[760px] max-w-[95vw] flex-col border-l border-[#C9D3DF] bg-white">
        <div className="flex h-[42px] shrink-0 items-center justify-between border-b border-[#0d2e56] bg-[#124076] px-4 text-white">
          <div className="flex items-center gap-2 text-[13px] font-semibold">
            <span>数据预览与质控</span>
            <span className="font-mono text-[11px] font-normal text-white/80">
              {dataset.filename}（N={dataset.row_count}, P={dataset.col_count}）
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[2px] p-1 text-white/80 hover:bg-white/15 hover:text-white"
            aria-label="关闭数据质控抽屉"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="his-scroll flex-1 space-y-3 overflow-auto p-3.5">
          {/* Summary strip */}
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
              <div className="text-[10.5px] text-[#64748B]">文件编码 / 哈希</div>
              <div className="font-mono text-[11.5px] font-semibold text-[#0F172A]">
                {dataset.encoding ?? "binary"} · {dataset.dataset_hash.slice(0, 8)}
              </div>
            </div>
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
              <div className="text-[10.5px] text-[#64748B]">缺失单元格</div>
              <div className="font-mono text-[12.5px] font-semibold tabular-nums text-[#0F172A]">
                {dataset.profile.total_missing_cells} ({(dataset.profile.overall_missing_rate * 100).toFixed(2)}%)
              </div>
            </div>
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
              <div className="text-[10.5px] text-[#64748B]">敏感标识列（PII）</div>
              <div className="truncate text-[11.5px] font-semibold text-[#1E293B]">
                {dataset.profile.sensitive_columns.length > 0
                  ? dataset.profile.sensitive_columns.join("、")
                  : "未检出"}
              </div>
            </div>
            <div className="rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] px-2.5 py-1.5">
              <div className="text-[10.5px] text-[#64748B]">隐私脱敏</div>
              <div className="mt-0.5 flex gap-1">
                <button
                  type="button"
                  onClick={() => onApplyPrivacy(true, "redact")}
                  className={`rounded-[2px] border px-1.5 py-0.5 text-[10.5px] ${
                    dataset.privacy_applied && dataset.privacy_mode === "redact"
                      ? "border-[#1B7A56] bg-[#1B7A56] text-white"
                      : "border-[#C9D3DF] bg-white text-[#334155]"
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
                      : "border-[#C9D3DF] bg-white text-[#334155]"
                  }`}
                >
                  哈希
                </button>
              </div>
            </div>
          </div>

          {/* 999 opt-in cleaning toggle (default OFF) */}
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
                    className="h-[24px] w-[130px] rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11px]"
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
                    className="h-[24px] rounded-[2px] border border-[#16599C] bg-white px-2 text-[11px] text-[#16599C]"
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
                  。默认按真实值保留。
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

          {/* 20-row preview table */}
          <div className="overflow-x-auto border border-[#C9D3DF]">
            <table className="w-full border-collapse text-left text-[11.5px]">
              <thead className="bg-[#EDF2F7] text-[#124076]">
                <tr className="border-b border-[#C9D3DF]">
                  <th className="px-2 py-1 font-mono font-semibold text-[#64748B]">#</th>
                  {dataset.columns.map((col) => (
                    <th
                      key={col}
                      className="border-l border-[#DCE3EC] px-2.5 py-1 font-semibold whitespace-nowrap"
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
        </div>

        <div className="flex shrink-0 items-center justify-end border-t border-[#C9D3DF] bg-[#F5F7FA] px-4 py-2">
          <button
            type="button"
            onClick={onClose}
            className="h-[28px] rounded-[2px] bg-[#16599C] px-4 text-[12px] font-semibold text-white hover:bg-[#0F467E]"
          >
            完成并关闭
          </button>
        </div>
      </div>
    </div>
  );
}
