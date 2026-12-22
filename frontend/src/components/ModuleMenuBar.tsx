import type { WorkbenchModule } from "../types";

interface ModuleMenuBarProps {
  activeModule: WorkbenchModule;
  protocolCount: number;
  onSelect: (mod: WorkbenchModule) => void;
}

export function ModuleMenuBar({
  activeModule,
  protocolCount,
  onSelect,
}: ModuleMenuBarProps) {
  const items: Array<{ id: WorkbenchModule; label: string }> = [
    { id: "data_qc", label: "数据视图与质控" },
    { id: "baseline", label: "基线特征 (Table 1)" },
    { id: "comparison", label: "组间比较 (t / ANOVA / 非参数)" },
    { id: "contingency", label: "列联表检验 (χ² / Fisher)" },
    { id: "correlation_regression", label: "相关与回归 (Pearson / Spearman / 线性 / Logistic)" },
    { id: "protocol_catalog", label: `全量协议库 (${protocolCount}项)` },
  ];

  return (
    <nav
      className="flex h-[34px] shrink-0 items-center overflow-x-auto border-b border-[#C9D3DF] bg-[#F5F7FA] px-2"
      aria-label="统计模块菜单"
    >
      <div className="flex h-full items-center gap-0.5">
        {items.map((item) => {
          const active = activeModule === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelect(item.id)}
              className={`flex h-full shrink-0 items-center border-b-2 px-3 text-[12px] font-medium whitespace-nowrap transition-colors ${
                active
                  ? "border-[#16599C] bg-white font-semibold text-[#124076]"
                  : "border-transparent text-[#334155] hover:bg-[#EDF2F7] hover:text-[#124076]"
              }`}
            >
              {item.label}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
