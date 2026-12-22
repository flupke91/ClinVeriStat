"""End-to-end Python vs R dual-engine cross-validation report generator.

Outputs both Markdown and JSON reports under `examples/clinical_demo/` suitable
for competition papers, defense PPTs, and software copyright evidence.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from researchstat.branding import get_branding
from researchstat.engine import AnalysisRequest, is_r_available, python_engine_info, run_analysis
from researchstat.io import load_clinical_dataset
from researchstat.protocols import ProtocolRegistry
from researchstat.validation import cross_validate


def _load_nist_norris() -> pd.DataFrame:
    path = REPO_ROOT / "tests" / "fixtures" / "validation" / "nist_norris.dat"
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(
        idx for idx, line in enumerate(lines) if line.startswith("Data:       y          x")
    ) + 1
    rows = []
    for line in lines[start:]:
        parts = line.split()
        if len(parts) >= 2:
            rows.append((float(parts[0]), float(parts[1])))
    return pd.DataFrame(rows, columns=["y", "x"])


def _summarize_report(name: str, report) -> dict[str, Any]:
    max_rel = 0.0
    max_p_abs = 0.0
    for c in report.comparisons:
        if c.python_value is None or c.r_value is None:
            continue
        if c.kind.value == "p_value":
            max_p_abs = max(max_p_abs, abs(c.python_value - c.r_value))
        else:
            scale = max(abs(c.python_value), abs(c.r_value), 1e-300)
            max_rel = max(max_rel, abs(c.python_value - c.r_value) / scale)
    return {
        "scenario": name,
        "protocol_id": report.protocol_id,
        "selected_protocol_id": report.python_result.metadata.get("selected_protocol_id")
        or report.python_result.metadata.get("test_code")
        or report.protocol_id,
        "passed": report.passed,
        "comparisons": len(report.comparisons),
        "failed": len(report.failed_comparisons),
        "max_continuous_rel_diff": max_rel,
        "max_pvalue_abs_diff": max_p_abs,
        "python_version": report.python_result.engine.version,
        "r_version": report.r_result.engine.version,
    }


def main() -> int:
    demo_dir = Path(__file__).resolve().parent
    csv_path = demo_dir / "nursing_intervention_demo.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Missing demo dataset: {csv_path}. Run generate_demo_data.py first.")

    branding = get_branding()
    registry = ProtocolRegistry.load_clinical()
    loaded = load_clinical_dataset(csv_path)
    df = loaded.data

    # Table 1 (Python baseline summary)
    t1_result = run_analysis(
        AnalysisRequest(
            protocol_id="table1_clinical_v1",
            data=df,
            outcome="",
            group="护理分组",
        ),
        registry=registry,
    )

    r_ok = is_r_available()
    scenarios: list[tuple[str, AnalysisRequest]] = [
        (
            "定量资料自动分流（正态：干预后焦虑评分_SAS）",
            AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="干预后焦虑评分_SAS",
                group="护理分组",
            ),
        ),
        (
            "定量资料自动分流（偏态：住院总费用_元）",
            AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="住院总费用_元",
                group="护理分组",
            ),
        ),
        (
            "分类资料检验（护理分组 × 30天再入院）",
            AnalysisRequest(
                protocol_id="chi_square_fisher_v1",
                data=df,
                outcome="30天再入院",
                group="护理分组",
            ),
        ),
        (
            "相关性自动分流（住院天数 vs 住院总费用_元）",
            AnalysisRequest(
                protocol_id="auto_correlation_v1",
                data=df,
                outcome="住院总费用_元",
                predictors=("住院天数",),
            ),
        ),
        (
            "二元 Logistic 回归（30天再入院危险因素）",
            AnalysisRequest(
                protocol_id="logistic_regression_v1",
                data=df,
                outcome="30天再入院",
                predictors=("年龄", "干预后焦虑评分_SAS", "护理分组"),
            ),
        ),
        (
            "NIST StRD norris 认证回归基准",
            AnalysisRequest(
                protocol_id="linear_regression_v1",
                data=_load_nist_norris(),
                outcome="y",
                predictors=("x",),
            ),
        ),
    ]

    summaries: list[dict[str, Any]] = []
    if r_ok:
        for label, req in scenarios:
            rep = cross_validate(req, registry=registry)
            summaries.append(_summarize_report(label, rep))
    else:
        for label, req in scenarios:
            py_res = run_analysis(req, registry=registry)
            summaries.append(
                {
                    "scenario": label,
                    "protocol_id": req.protocol_id,
                    "selected_protocol_id": py_res.metadata.get("selected_protocol_id") or req.protocol_id,
                    "passed": None,
                    "comparisons": 0,
                    "failed": 0,
                    "max_continuous_rel_diff": None,
                    "max_pvalue_abs_diff": None,
                    "python_version": py_res.engine.version,
                    "r_version": "unavailable",
                }
            )

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "brand": branding.app_name,
        "dataset": csv_path.name,
        "rows": int(df.shape[0]),
        "columns": int(df.shape[1]),
        "cleaning_report": loaded.cleaning_report,
        "python_engine": python_engine_info().model_dump(),
        "r_available": r_ok,
        "table1_rows": len(t1_result.statistics.get("rows", [])),
        "cross_engine_results": summaries,
        "all_passed": all(s["passed"] is True for s in summaries) if r_ok else False,
    }

    json_out = demo_dir / "cross_validation_report.json"
    json_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md_lines = [
        f"# {branding.app_name} · Python / R 双引擎交叉验证对比报告",
        "",
        f"- **生成时间 (UTC)**：`{payload['generated_at']}`",
        f"- **演示数据集**：`{csv_path.name}`（{df.shape[0]} 例 × {df.shape[1]} 列）",
        f"- **脏数据清洗**：自动识别并清洗 `{loaded.cleaning_report['total_missing_tokens_replaced']}` 个明确缺失标记（`NA` / 空白；`999` 等疑似编码默认保留原值并提示）",
        f"- **Table 1 基线汇总**：共自动生成 `{payload['table1_rows']}` 行指标记录",
        f"- **R 双引擎状态**：{'已启用' if r_ok else '未检测到 Rscript'}",
        "",
        "| 临床验证场景 | 注册协议 | 实际分流/检验 | 比对项数 | 最大连续相对误差 | 最大 P 值绝对误差 | 结论 |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for s in summaries:
        rel_str = f"{s['max_continuous_rel_diff']:.2e}" if s["max_continuous_rel_diff"] is not None else "—"
        p_str = f"{s['max_pvalue_abs_diff']:.2e}" if s["max_pvalue_abs_diff"] is not None else "—"
        verdict = "通过" if s["passed"] is True else ("失败" if s["passed"] is False else "仅 Python")
        md_lines.append(
            f"| {s['scenario']} | `{s['protocol_id']}` | `{s['selected_protocol_id']}` | "
            f"{s['comparisons']} | {rel_str} | {p_str} | **{verdict}** |"
        )
    md_lines.append("")
    md_lines.append("> 验收阈值：连续型统计量相对误差 ≤ `1e-8`，P 值绝对误差 ≤ `1e-6`。")
    md_lines.append("")
    md_lines.append(branding.copyright_text)

    md_out = demo_dir / "cross_validation_report.md"
    md_out.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"Wrote {md_out} and {json_out}")
    print(f"All passed: {payload['all_passed']}")
    return 0 if (not r_ok or payload["all_passed"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
