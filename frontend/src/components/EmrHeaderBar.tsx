import { useRef } from "react";
import { Database, FolderOpen, Settings, ShieldCheck } from "lucide-react";
import type { BrandingConfig, DatasetPayload, SystemInfo, UiMode } from "../types";

interface EmrHeaderBarProps {
  branding: BrandingConfig | null;
  systemInfo: SystemInfo | null;
  dataset: DatasetPayload | null;
  loadingData: boolean;
  uiMode: UiMode;
  onChangeUiMode: (mode: UiMode) => void;
  onUploadFile: (file: File) => void;
  onLoadDemo: () => void;
  onTogglePrivacy: () => void;
  onOpenSettings: () => void;
}

export function EmrHeaderBar({
  branding,
  systemInfo,
  dataset,
  loadingData,
  uiMode,
  onChangeUiMode,
  onUploadFile,
  onLoadDemo,
  onTogglePrivacy,
  onOpenSettings,
}: EmrHeaderBarProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const pyVer = systemInfo?.python_engine.version
    ? systemInfo.python_engine.version.split(".").slice(0, 2).join(".")
    : "3.12";
  const rRaw = systemInfo?.r_engine.version ?? "";
  const rVerMatch = rRaw.match(/\d+\.\d+\.\d+/);
  const rLabel = systemInfo?.r_engine.available
    ? `R ${rVerMatch ? rVerMatch[0] : "就绪"}`
    : "R 未检测";

  return (
    <header className="flex h-[42px] shrink-0 items-center justify-between border-b border-[#0d2e56] bg-[#124076] px-2.5 text-white">
      {/* Left: Brand + V1.2 + Mode Toggle Capsule */}
      <div className="flex min-w-0 items-center gap-2">
        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[2px] border border-white/30 bg-white/10 text-[11px] font-bold">
          循
        </div>
        <span className="truncate text-[12.5px] font-semibold tracking-tight">
          {branding?.app_name ?? "循证数核临床科研统计交叉验证系统"}
        </span>
        <span className="shrink-0 rounded-[2px] border border-white/35 bg-white/15 px-1.5 py-0.5 font-mono text-[10px] leading-none">
          V{branding?.app_version ?? "1.2.0"}
        </span>

        {/* Mode Switch Capsule */}
        <div className="ml-1 flex shrink-0 items-center rounded-[2px] border border-white/30 bg-[#0d335f] p-[2px]">
          <button
            type="button"
            onClick={() => onChangeUiMode("ai_flow")}
            className={`rounded-[2px] px-2 py-0.5 text-[11px] font-medium leading-none transition-colors ${
              uiMode === "ai_flow"
                ? "bg-white text-[#124076] font-semibold"
                : "text-white/85 hover:text-white"
            }`}
          >
            智能分析流
          </button>
          <button
            type="button"
            onClick={() => onChangeUiMode("pro_workbench")}
            className={`rounded-[2px] px-2 py-0.5 text-[11px] font-medium leading-none transition-colors ${
              uiMode === "pro_workbench"
                ? "bg-white text-[#124076] font-semibold"
                : "text-white/85 hover:text-white"
            }`}
          >
            专业工作台
          </button>
        </div>
      </div>

      {/* Middle: Dataset Summary Tag */}
      <div className="mx-2 hidden min-w-0 items-center justify-center lg:flex">
        <div className="flex max-w-full items-center divide-x divide-white/20 rounded-[2px] border border-white/20 bg-[#0d335f] px-2 py-0.5 text-[11px]">
          <span
            className="max-w-[160px] truncate pr-2 font-medium"
            title={dataset?.filename ?? "未载入数据集"}
          >
            {dataset ? dataset.filename : "未载入数据集"}
          </span>
          <span className="shrink-0 px-2 tabular-nums text-white/90">
            N={dataset ? dataset.row_count : "—"}
          </span>
          <span className="shrink-0 px-2 tabular-nums text-white/90">
            P={dataset ? dataset.col_count : "—"}
          </span>
          <span className="shrink-0 px-2">
            {dataset ? (
              dataset.privacy_applied ? (
                <span className="text-[#86efac]">已脱敏</span>
              ) : (
                <span className="text-[#fcd34d]">未脱敏</span>
              )
            ) : (
              <span className="text-white/60">待导入</span>
            )}
          </span>
          <span className="shrink-0 pl-2 font-mono text-[10.5px] text-white/85">
            Py {pyVer} · {rLabel}
          </span>
        </div>
      </div>

      {/* Right: Compact Tool Buttons */}
      <div className="flex shrink-0 items-center gap-1">
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.xlsx,.sav"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onUploadFile(f);
            e.target.value = "";
          }}
        />
        <button
          type="button"
          disabled={loadingData}
          onClick={() => fileInputRef.current?.click()}
          className="flex h-[26px] items-center gap-1 rounded-[2px] border border-white/30 bg-white/10 px-2 text-[11px] font-medium hover:bg-white/20 disabled:opacity-50"
        >
          <FolderOpen className="h-3.5 w-3.5" />
          导入
        </button>
        <button
          type="button"
          disabled={loadingData}
          onClick={onLoadDemo}
          className="flex h-[26px] items-center gap-1 rounded-[2px] border border-white/30 bg-white/10 px-2 text-[11px] font-medium hover:bg-white/20 disabled:opacity-50"
        >
          <Database className="h-3.5 w-3.5" />
          演示集
        </button>
        <button
          type="button"
          disabled={!dataset || loadingData}
          onClick={onTogglePrivacy}
          className={`flex h-[26px] items-center gap-1 rounded-[2px] border px-2 text-[11px] font-medium disabled:opacity-45 ${
            dataset?.privacy_applied
              ? "border-[#6ee7b7] bg-[#1B7A56] text-white hover:bg-[#166547]"
              : "border-white/30 bg-white/10 text-white hover:bg-white/20"
          }`}
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          {dataset?.privacy_applied ? "已脱敏" : "脱敏"}
        </button>
        <button
          type="button"
          onClick={onOpenSettings}
          className="flex h-[26px] items-center gap-1 rounded-[2px] border border-white/30 bg-white/10 px-2 text-[11px] font-medium hover:bg-white/20"
        >
          <Settings className="h-3.5 w-3.5" />
          设置
        </button>
      </div>
    </header>
  );
}
