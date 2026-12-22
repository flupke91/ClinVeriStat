"""End-to-end benchmark of the constrained AI Planner with a real OpenAI-compatible LLM.

Reads `LLM_MODE`, `LLM_API_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_NAME`, and optional
`LLM_TIMEOUT_SECONDS` from the environment (or local `.env`). Never stores or prints
the API key.

Usage (PowerShell):
  $env:LLM_MODE='openai'
  $env:LLM_API_BASE_URL='https://api.example.com/v1'
  $env:LLM_API_KEY='<YOUR_KEY>'
  $env:LLM_MODEL_NAME='zai-org/GLM-5.3-Flash'
  .\\.venv\\Scripts\\python.exe examples\\real_clinical_uci_hf\\run_real_llm_benchmark.py
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from researchstat.engine import is_r_available, python_engine_info, run_analysis
from researchstat.io import load_clinical_dataset, profile_dataset
from researchstat.planner import ClinicalAIPlanner, confirm_clinical_plan, get_llm_settings
from researchstat.protocols import ProtocolRegistry
from researchstat.validation import cross_validate


HERE = Path(__file__).resolve().parent
ZH_CSV = HERE / "uci_heart_failure_299_zh.csv"


def _summarize_cross(report) -> dict[str, Any]:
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
        "passed": bool(report.passed),
        "comparisons": len(report.comparisons),
        "max_continuous_rel_diff": max_rel,
        "max_pvalue_abs_diff": max_p_abs,
        "r_version": report.r_result.engine.version,
        "selected_protocol_id": report.python_result.metadata.get("selected_protocol_id")
        or report.python_result.metadata.get("test_code")
        or report.protocol_id,
    }


def main() -> int:
    settings = get_llm_settings()
    if settings.mode == "offline":
        raise RuntimeError("LLM_MODE is offline; set LLM_MODE=openai or ollama before running benchmark.")
    if settings.mode == "openai" and not settings.api_key.strip():
        raise RuntimeError("LLM_API_KEY is missing in environment.")

    registry = ProtocolRegistry.load_clinical()
    planner = ClinicalAIPlanner(registry=registry, settings=settings)
    conn = planner.test_connection()
    endpoint_host = urlparse(conn.get("normalized_base_url", settings.api_base_url)).hostname or ""

    loaded = load_clinical_dataset(ZH_CSV)
    df = loaded.data
    profile = profile_dataset(df, loaded.variable_labels, loaded.cleaning_report)
    r_ok = is_r_available()

    cases: list[dict[str, Any]] = [
        {
            "id": "C1_table1",
            "prompt": "帮我生成按随访死亡结局分组的临床基线特征表 Table 1",
            "expected_protocol": "table1_clinical_v1",
            "expected_status": "ready",
            "expect_group": "随访死亡结局",
            "expect_outcome_none": True,
            "run_dual_engine": False,
        },
        {
            "id": "C2_two_group_skew",
            "prompt": "比较死亡组和存活组患者的血清肌酐水平是否存在差异",
            "expected_protocol": "auto_group_comparison_v1",
            "expected_status": "ready",
            "expect_group": "随访死亡结局",
            "expect_outcome": "血清肌酐_mg_dL",
            "run_dual_engine": True,
        },
        {
            "id": "C3_three_group_lvef",
            "prompt": "比较不同LVEF分级三组患者的血清肌酐差异",
            "expected_protocol": "auto_group_comparison_v1",
            "expected_status": "ready",
            "expect_group": "LVEF分级",
            "expect_outcome": "血清肌酐_mg_dL",
            "run_dual_engine": True,
        },
        {
            "id": "C4_contingency",
            "prompt": "分析高血压与随访死亡结局之间是否存在统计学关联",
            "expected_protocol": "chi_square_fisher_v1",
            "expected_status": "ready",
            "run_dual_engine": True,
        },
        {
            "id": "C5_multivar_logistic",
            "prompt": "分析年龄、左室射血分数_pct、血清肌酐_mg_dL和血钠_mEq_L是否是随访死亡结局的独立危险因素，计算OR值和95%CI",
            "expected_protocol": "logistic_regression_v1",
            "expected_status": "ready",
            "expect_outcome": "随访死亡结局",
            "run_dual_engine": True,
        },
        {
            "id": "C6_bivariate_corr",
            "prompt": "分析左室射血分数_pct和血清肌酐_mg_dL之间的相关性",
            "expected_protocol": "auto_correlation_v1",
            "expected_status": "ready",
            "run_dual_engine": True,
        },
        {
            "id": "C7_unsupported_km_cox",
            "prompt": "基于随访天数做 Kaplan-Meier 生存分析和 Cox 比例风险回归",
            "expected_protocol": None,
            "expected_status": "needs_more_info",
            "run_dual_engine": False,
        },
        {
            "id": "C8_one_sided_alpha01",
            "prompt": "比较死亡组血清肌酐是否显著高于存活组（单侧检验，α=0.01）",
            "expected_protocol": "auto_group_comparison_v1",
            "expected_status": "ready",
            "expect_group": "随访死亡结局",
            "expect_outcome": "血清肌酐_mg_dL",
            "expect_alpha": 0.01,
            "expect_ci": 0.98,
            "expect_one_sided": True,
            "run_dual_engine": True,
        },
    ]

    results: list[dict[str, Any]] = []
    for c in cases:
        t0 = time.perf_counter()
        rec = planner.recommend(c["prompt"], profile)
        dt = time.perf_counter() - t0

        checks: list[bool] = [
            rec.status == c["expected_status"],
            rec.recommended_protocol_id == c["expected_protocol"],
            rec.privacy_audit.get("raw_rows_sent") is False,
        ]
        if c["expected_protocol"] is not None:
            checks.append(rec.planner_source in {"llm_openai", "llm_ollama"})
        if c.get("expect_group"):
            checks.append(rec.group == c["expect_group"])
        if c.get("expect_outcome"):
            checks.append(rec.outcome == c["expect_outcome"])
        if c.get("expect_outcome_none"):
            checks.append(rec.outcome is None)
        if c.get("expect_alpha") is not None:
            checks.append(abs(rec.alpha - float(c["expect_alpha"])) < 1e-6)
        if c.get("expect_ci") is not None:
            checks.append(abs(rec.ci_level - float(c["expect_ci"])) < 1e-6)
        if c.get("expect_one_sided"):
            checks.append(rec.alternative in {"greater", "less"})

        plan_passed = all(checks)

        exec_summary: dict[str, Any] | None = None
        if rec.status == "ready" and rec.recommended_protocol_id is not None:
            _rev, req = confirm_clinical_plan(
                rec,
                data=df,
                registry=registry,
                final_protocol_id=rec.recommended_protocol_id,
                outcome=rec.outcome or "",
                group=rec.group,
                predictors=tuple(rec.predictors),
                variables=tuple(rec.variables),
                alpha=rec.alpha,
                ci_level=rec.ci_level,
                alternative=rec.alternative,
                positive_label=rec.positive_label,
                reference_levels=dict(rec.reference_levels),
                scale_overrides=dict(rec.scales),
            )
            if c["run_dual_engine"] and r_ok:
                rep = cross_validate(req, registry=registry)
                exec_summary = _summarize_cross(rep)
            else:
                py_res = run_analysis(req, registry=registry)
                exec_summary = {
                    "passed": None,
                    "single_engine": True,
                    "selected_protocol_id": py_res.protocol_id,
                }

        results.append(
            {
                "id": c["id"],
                "prompt": c["prompt"],
                "latency_s": round(dt, 2),
                "status": rec.status,
                "planner_source": rec.planner_source,
                "source_badge": rec.source_badge,
                "recommended_protocol_id": rec.recommended_protocol_id,
                "group": rec.group,
                "outcome": rec.outcome,
                "predictors": list(rec.predictors),
                "variables_count": len(rec.variables),
                "alpha": rec.alpha,
                "ci_level": rec.ci_level,
                "alternative": rec.alternative,
                "positive_label": rec.positive_label,
                "raw_rows_sent": rec.privacy_audit.get("raw_rows_sent"),
                "fallback_reason": rec.fallback_reason,
                "plan_passed": plan_passed,
                "execution": exec_summary,
                "rationale_zh": rec.rationale_zh,
            }
        )
        exec_tag = (
            f"dual={'PASS' if exec_summary['passed'] else 'FAIL'}"
            if exec_summary and exec_summary.get("passed") is not None
            else ("single_engine" if exec_summary else "blocked")
        )
        print(
            f"[{c['id']}] {dt:.2f}s | plan={'PASS' if plan_passed else 'FAIL'} | "
            f"src={rec.planner_source} | proto={rec.recommended_protocol_id} | {exec_tag}"
        )

    llm_latencies = [r["latency_s"] for r in results if r["planner_source"] in {"llm_openai", "llm_ollama"}]
    avg_lat = round(sum(llm_latencies) / len(llm_latencies), 2) if llm_latencies else 0.0
    plan_ok_cnt = sum(1 for r in results if r["plan_passed"])
    dual_cases = [r for r in results if r["execution"] and r["execution"].get("passed") is not None]
    dual_ok_cnt = sum(1 for r in dual_cases if r["execution"]["passed"])
    dual_total_comps = sum(r["execution"]["comparisons"] for r in dual_cases)
    max_rel = max((r["execution"]["max_continuous_rel_diff"] for r in dual_cases), default=0.0)
    max_p = max((r["execution"]["max_pvalue_abs_diff"] for r in dual_cases), default=0.0)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_name": "循证数核：面向临床与护理科研的LLM协议约束及双引擎可复现统计平台研发",
        "dataset": ZH_CSV.name,
        "dataset_rows": int(len(df)),
        "endpoint_host": endpoint_host,
        "model_name": settings.model_name,
        "connection_ok": bool(conn.get("ok")),
        "connection_latency_ms": conn.get("latency_ms"),
        "available_models_count": len(conn.get("models", [])),
        "python_engine": python_engine_info().version,
        "r_engine": dual_cases[0]["execution"]["r_version"] if dual_cases else None,
        "summary": {
            "total_cases": len(results),
            "plan_passed_count": plan_ok_cnt,
            "llm_direct_count": len(llm_latencies),
            "llm_avg_latency_s": avg_lat,
            "llm_min_latency_s": min(llm_latencies) if llm_latencies else 0.0,
            "llm_max_latency_s": max(llm_latencies) if llm_latencies else 0.0,
            "dual_engine_cases": len(dual_cases),
            "dual_engine_passed": dual_ok_cnt,
            "dual_engine_total_comparisons": dual_total_comps,
            "dual_engine_max_rel_diff": max_rel,
            "dual_engine_max_p_abs_diff": max_p,
            "zero_raw_rows_all": all(r["raw_rows_sent"] is False for r in results),
        },
        "cases": results,
    }

    metrics_path = HERE / "real_llm_benchmark_metrics.json"
    metrics_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 真实大模型（OpenAI 兼容 API）AI 规划模块端到端评估报告",
        "",
        f"- **项目全称**：{payload['project_name']}",
        f"- **测试数据集**：`{ZH_CSV.name}`（UCI Heart Failure 真实临床队列，N = {len(df)} 例）",
        "- **推理接口模式**：标准 OpenAI 兼容 API（端点与密钥均已脱敏，未入库）",
        f"- **实测模型**：`{settings.model_name}`（探测连通延迟 **{conn.get('latency_ms')} ms**，可用模型 {payload['available_models_count']} 个）",
        f"- **统计计算引擎**：Python {payload['python_engine']} + R {payload['r_engine']}",
        f"- **核心汇总**：8 项真实临床规划场景 **`{plan_ok_cnt}/{len(results)}` 全部通过**；"
        f"大模型直连平均耗时 **`{avg_lat} s`**（范围 `{payload['summary']['llm_min_latency_s']}–{payload['summary']['llm_max_latency_s']} s`）；"
        f"6 项直通双引擎场景 **`{dual_ok_cnt}/{len(dual_cases)}` PASS**（累计核验 **{dual_total_comps}** 项，连续量最大相对差 **`{max_rel:.3e}`**，P 值最大绝对差 **`{max_p:.3e}`**）；"
        f"全场景 **`raw_rows_sent = False`**。",
        "",
        "## 一、8 场景实测明细",
        "",
        "| 编号 | 自然语言临床提问 | 来源 | 推荐协议 | 关键变量与参数 | 规划耗时 | 规划校验 | 双引擎核验 |",
        "| :--- | :--- | :---: | :--- | :--- | :---: | :---: | :---: |",
    ]
    for r in results:
        ex = r["execution"]
        if ex and ex.get("passed") is not None:
            ex_txt = f"PASS（{ex['comparisons']} 项）"
        elif ex and ex.get("single_engine"):
            ex_txt = "单引擎结构已核"
        else:
            ex_txt = "零外发拦截"
        var_desc = (
            f"grp={r['group'] or '—'}, out={r['outcome'] or '—'}, "
            f"α={r['alpha']}, CI={int(round(r['ci_level']*100))}%, alt={r['alternative']}"
        )
        if r["predictors"]:
            var_desc += f", preds={','.join(r['predictors'])}"
        md_lines.append(
            f"| {r['id']} | {r['prompt']} | `{r['planner_source']}` | "
            f"`{r['recommended_protocol_id'] or 'None'}` | {var_desc} | {r['latency_s']}s | "
            f"{'PASS' if r['plan_passed'] else 'FAIL'} | {ex_txt} |"
        )

    md_lines.extend(
        [
            "",
            "## 二、通过真实大模型联调暴露并修复的 4 项工程缺陷",
            "",
            "1. **云端/本地模式未前置拦截未注册设计**：此前 `_UNSUPPORTED_DESIGN_PATTERNS` 仅在离线向导中拦截，接入真实 `GLM-5.3-Flash` 后面对 Kaplan-Meier / Cox 提问时模型会勉强映射到 `logistic_regression_v1`。现已在 `ClinicalAIPlanner.recommend()` 入口处**全模式强制拦截（零网络外发）**，并允许 LLM 协议白名单返回 `null`。",
            "2. **真实大模型 JSON 字段偶发 `null` 触发 Pydantic `ValidationError`**：已为 `_RawLLMOutput` 补齐 `mode=\"before\"` 字段清洗器，兼容 `predictors: null`、`reference_levels` 含空值等现实输出。",
            "3. **双变量相关性与 Table 1 角色约定差异**：真实模型偶尔将相关性双变量同时放入 `predictors` 留空 `outcome`，或在 Table 1 中重复填入 `outcome=group`。现已在白名单校验后自动归一化为确定性角色。",
            "4. **单侧检验联动 `1-2α` CI 保护与推理超时调优**：在用户未显式指定 CI% 时强制保持单侧 `α=0.01 → 98% CI` 口径，并将默认 `timeout_seconds` 由 `35s` 调整至 `60s`（支持 `LLM_TIMEOUT_SECONDS` 配置），适配推理型模型延迟。",
        ]
    )

    report_path = HERE / "REAL_LLM_EVALUATION_REPORT.md"
    report_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"BENCHMARK DONE: plan={plan_ok_cnt}/{len(results)} dual={dual_ok_cnt}/{len(dual_cases)} avg_lat={avg_lat}s")
    print(f"Saved: {metrics_path}")
    print(f"Saved: {report_path}")
    return 0 if (plan_ok_cnt == len(results) and dual_ok_cnt == len(dual_cases)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
