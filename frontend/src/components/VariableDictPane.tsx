import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { ColumnProfile, DatasetPayload, ProtocolItem, ScaleOverride } from "../types";

interface VariableDictPaneProps {
  dataset: DatasetPayload | null;
  activeProtocol: ProtocolItem | null;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onCycleScale: (colName: string, nextScale: ScaleOverride) => void;
  onAssignRole: (colName: string, role: "group" | "outcome" | "predictor" | "variable") => void;
}

function inferredToScale(col: ColumnProfile): ScaleOverride {
  if (col.inferred_role === "continuous_normal" || col.inferred_role === "continuous_skewed") {
    return "continuous";
  }
  return "nominal";
}

function nextScaleValue(cur: ScaleOverride): ScaleOverride {
  if (cur === "continuous") return "nominal";
  if (cur === "nominal") return "ordinal";
  return "continuous";
}

function scaleLabel(scale: ScaleOverride): { text: string; cls: string } {
  if (scale === "continuous") {
    return { text: "连续", cls: "border-[#93c5fd] bg-[#eff6ff] text-[#124076]" };
  }
  if (scale === "ordinal") {
    return { text: "有序分类", cls: "border-[#fcd34d] bg-[#fffbeb] text-[#92400e]" };
  }
  return { text: "无序分类", cls: "border-[#cbd5e1] bg-[#f8fafc] text-[#334155]" };
}

export function VariableDictPane({
  dataset,
  activeProtocol,
  collapsed,
  onToggleCollapse,
  onCycleScale,
  onAssignRole,
}: VariableDictPaneProps) {
  const [filter, setFilter] = useState("");

  const filteredCols = useMemo(() => {
    const cols = dataset?.profile.columns ?? [];
    const q = filter.trim().toLowerCase();
    if (!q) return cols;
    return cols.filter(
      (c) => c.name.toLowerCase().includes(q) || c.label.toLowerCase().includes(q)
    );
  }, [dataset, filter]);

  const roles = activeProtocol?.required_roles ?? [];
  const showGroupBtn = roles.includes("group");
  const showOutcomeBtn = roles.includes("outcome");
  const showPredBtn = roles.includes("predictors");
  const showVarBtn = roles.includes("variables");

  if (collapsed) {
    return (
      <aside className="flex w-[34px] shrink-0 flex-col items-center border-r border-[#C9D3DF] bg-[#F5F7FA] py-2">
        <button
          type="button"
          onClick={onToggleCollapse}
          className="rounded-[2px] border border-[#C9D3DF] bg-white p-1 text-[#124076] hover:bg-[#EDF2F7]"
          title="展开变量字典"
          aria-label="展开变量字典"
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
        <div
          className="mt-3 text-[11px] font-semibold tracking-widest text-[#475569]"
          style={{ writingMode: "vertical-rl" }}
        >
          变量字典
        </div>
      </aside>
    );
  }

  return (
    <aside className="flex w-[212px] shrink-0 flex-col border-r border-[#C9D3DF] bg-white">
      {/* Pane Header */}
      <div className="flex h-[32px] shrink-0 items-center justify-between border-b border-[#C9D3DF] bg-[#EDF2F7] px-2.5">
        <span className="text-[12px] font-semibold text-[#124076]">
          变量字典
          {dataset ? (
            <span className="ml-1.5 font-mono text-[11px] font-normal tabular-nums text-[#475569]">
              ({dataset.col_count})
            </span>
          ) : null}
        </span>
        <button
          type="button"
          onClick={onToggleCollapse}
          className="rounded-[2px] p-0.5 text-[#475569] hover:bg-[#DCE3EC] hover:text-[#124076]"
          title="折叠变量字典"
          aria-label="折叠变量字典"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Filter Input */}
      <div className="shrink-0 border-b border-[#DCE3EC] bg-[#F8FAFC] p-1.5">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-[#64748B]" />
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="筛选变量名或标签"
            className="h-[24px] w-full rounded-[2px] border border-[#C9D3DF] bg-white pl-6 pr-2 text-[11.5px] text-[#1E293B] outline-none focus:border-[#16599C]"
          />
        </div>
        <div className="mt-1 px-0.5 text-[10.5px] text-[#64748B]">
          点击标签切换：连续 / 无序 / 有序
        </div>
      </div>

      {/* Dynamic Variable List */}
      <div className="his-scroll flex-1 overflow-y-auto">
        {!dataset ? (
          <div className="px-3 py-6 text-center text-[12px] text-[#64748B]">
            尚未载入数据集，请点击顶部「导入数据」或「载入护理演示集」。
          </div>
        ) : filteredCols.length === 0 ? (
          <div className="px-3 py-6 text-center text-[12px] text-[#64748B]">
            无匹配变量
          </div>
        ) : (
          <ul className="divide-y divide-[#E2E8F0]">
            {filteredCols.map((col) => {
              const override = dataset.scale_overrides?.[col.name];
              const effScale = override ?? inferredToScale(col);
              const badge = scaleLabel(effScale);
              const isSensitive = col.is_sensitive_candidate;
              return (
                <li
                  key={col.name}
                  className="px-2.5 py-1.5 text-[12px] hover:bg-[#F5F7FA]"
                >
                  <div className="flex items-start justify-between gap-1.5">
                    <span
                      className="min-w-0 truncate font-medium text-[#0F172A]"
                      title={col.label && col.label !== col.name ? `${col.name}（${col.label}）` : col.name}
                    >
                      {col.name}
                    </span>
                    <span className="shrink-0 font-mono text-[10.5px] tabular-nums text-[#64748B]">
                      缺{col.missing_count}
                    </span>
                  </div>

                  <div className="mt-1 flex items-center justify-between gap-1">
                    <div className="flex items-center gap-1">
                      {isSensitive ? (
                        <span className="rounded-[2px] border border-[#f59e0b]/50 bg-[#fffbeb] px-1 py-0 text-[10px] font-semibold text-[#B45309]">
                          PII
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onCycleScale(col.name, nextScaleValue(effScale))}
                          title={
                            override
                              ? "已手动覆盖测量尺度，点击继续切换"
                              : "自动推断尺度，点击可手动修正"
                          }
                          className={`rounded-[2px] border px-1 py-0 text-[10px] font-medium leading-[16px] ${badge.cls}`}
                        >
                          {badge.text}
                          {override ? "*" : ""}
                        </button>
                      )}
                      {col.inferred_role === "binary" && !override && !isSensitive ? (
                        <span className="rounded-[2px] border border-[#cbd5e1] bg-white px-1 py-0 text-[10px] leading-[16px] text-[#475569]">
                          二分类
                        </span>
                      ) : null}
                    </div>

                    {/* Quick Role Assign */}
                    {!isSensitive ? (
                      <div className="flex shrink-0 items-center gap-0.5">
                        {showGroupBtn ? (
                          <button
                            type="button"
                            onClick={() => onAssignRole(col.name, "group")}
                            className="rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] leading-[16px] text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                            title="设为分组变量"
                          >
                            组
                          </button>
                        ) : null}
                        {showOutcomeBtn ? (
                          <button
                            type="button"
                            onClick={() => onAssignRole(col.name, "outcome")}
                            className="rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] leading-[16px] text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                            title="设为结局/因变量"
                          >
                            结
                          </button>
                        ) : null}
                        {showPredBtn ? (
                          <button
                            type="button"
                            onClick={() => onAssignRole(col.name, "predictor")}
                            className="rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] leading-[16px] text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                            title="加入自变量/协变量"
                          >
                            协
                          </button>
                        ) : null}
                        {showVarBtn ? (
                          <button
                            type="button"
                            onClick={() => onAssignRole(col.name, "variable")}
                            className="rounded-[2px] border border-[#C9D3DF] bg-white px-1 text-[10px] leading-[16px] text-[#334155] hover:border-[#16599C] hover:text-[#16599C]"
                            title="加入/移出 Table 1 纳入变量"
                          >
                            纳
                          </button>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </aside>
  );
}
