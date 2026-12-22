import type { SystemInfo } from "../types";

interface StatusFooterBarProps {
  statusText: string;
  systemInfo: SystemInfo | null;
}

export function StatusFooterBar({ statusText, systemInfo }: StatusFooterBarProps) {
  const privacy = systemInfo?.privacy_status;
  const privacyShort =
    privacy?.level === "offline"
      ? "离线纯协议"
      : privacy?.level === "local_llm"
        ? "本地零外泄模型"
        : privacy?.level === "cloud_schema_only"
          ? "脱敏画像模式"
          : "离线纯协议";

  const pyVer = systemInfo?.python_engine.version ?? "—";
  const rRaw = systemInfo?.r_engine.version ?? "";
  const rVerMatch = rRaw.match(/\d+\.\d+\.\d+/);
  const rVer = systemInfo?.r_engine.available
    ? rVerMatch
      ? rVerMatch[0]
      : "就绪"
    : "未检测";

  return (
    <footer className="flex h-[26px] shrink-0 items-center justify-between border-t border-[#C9D3DF] bg-[#EDF2F7] px-3 text-[11px] text-[#334155]">
      <div className="flex min-w-0 items-center gap-3">
        <span className="truncate font-medium text-[#1E293B]">{statusText}</span>
      </div>
      <div className="flex shrink-0 items-center divide-x divide-[#C9D3DF]">
        <span className="pr-2.5">
          隐私安全：
          <span
            className={
              privacy?.data_leaves_machine
                ? "font-semibold text-[#B45309]"
                : "font-semibold text-[#1B7A56]"
            }
          >
            {privacyShort}
          </span>
        </span>
        <span className="px-2.5 font-mono tabular-nums">Python {pyVer}</span>
        <span className="pl-2.5 font-mono tabular-nums">R {rVer}</span>
      </div>
    </footer>
  );
}
