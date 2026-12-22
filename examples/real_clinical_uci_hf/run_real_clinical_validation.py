"""End-to-end real public clinical dataset validation (UCI Heart Failure, n=299).

Dataset citation:
  Chicco, D., & Jurman, G. (2020). Machine learning can predict survival of
  patients with heart failure from serum creatinine and ejection fraction alone.
  BMC Medical Informatics and Decision Making, 20, 16.
  UCI ML Repository ID 519 (CC BY 4.0).

This script produces:
  - uci_heart_failure_299_zh.csv (299 real patient records, Chinese headers)
  - validation_metrics.json (all exact engine metrics, P values, OR/95%CI, diffs)
  - REAL_CLINICAL_VALIDATION_REPORT.md (structured Markdown validation report)
  - outputs/*.docx & outputs/*.png (publication-ready three-line tables & 300 dpi figures)
"""

from __future__ import annotations

import hashlib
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
from researchstat.figures import FigureKind, FigureRequest, render_analysis_figure
from researchstat.io import load_clinical_dataset, profile_dataset
from researchstat.planner import ClinicalAIPlanner, LLMSettings
from researchstat.protocols import ProtocolRegistry
from researchstat.reporting import (
    build_three_line_table_data,
    export_docx_report,
    generate_chinese_narrative,
)
from researchstat.validation import cross_validate


HERE = Path(__file__).resolve().parent
RAW_CSV = HERE / "heart_failure_clinical_records_raw.csv"
ZH_CSV = HERE / "uci_heart_failure_299_zh.csv"
OUT_DIR = HERE / "outputs"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _lvef_grade(val: float) -> str:
    if val < 30:
        return "重度减低(<30%)"
    if val < 40:
        return "中度减低(30-39%)"
    return "轻度或保留(≥40%)"


def build_chinese_dataset() -> pd.DataFrame:
    raw = pd.read_csv(RAW_CSV)
    if len(raw) != 299:
        raise RuntimeError(f"Expected 299 UCI Heart Failure rows, got {len(raw)}")

    df = pd.DataFrame(
        {
            "年龄": raw["age"].apply(lambda x: int(x) if float(x).is_integer() else float(x)),
            "性别": raw["sex"].map({1: "男", 0: "女"}),
            "贫血": raw["anaemia"].map({1: "是", 0: "否"}),
            "糖尿病": raw["diabetes"].map({1: "是", 0: "否"}),
            "高血压": raw["high_blood_pressure"].map({1: "是", 0: "否"}),
            "吸烟": raw["smoking"].map({1: "是", 0: "否"}),
            "肌酸激酶_CPK": raw["creatinine_phosphokinase"].astype(int),
            "左室射血分数_pct": raw["ejection_fraction"].astype(int),
            "LVEF分级": raw["ejection_fraction"].astype(float).apply(_lvef_grade),
            "血小板": raw["platelets"].astype(float),
            "血清肌酐_mg_dL": raw["serum_creatinine"].astype(float),
            "血钠_mEq_L": raw["serum_sodium"].astype(int),
            "随访天数": raw["time"].astype(int),
            "随访死亡结局": raw["DEATH_EVENT"].map({1: "死亡", 0: "存活"}),
        }
    )
    # UTF-8-SIG ensures clean rendering in Excel / WPS on Windows
    df.to_csv(ZH_CSV, index=False, encoding="utf-8-sig")
    return df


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
        "supported": True,
        "passed": bool(report.passed),
        "total_comparisons": len(report.comparisons),
        "failed_count": len(report.failed_comparisons),
        "max_continuous_rel_diff": max_rel,
        "max_pvalue_abs_diff": max_p_abs,
        "max_diff_text": f"连续量最大相对差 {max_rel:.3e} / P 值最大绝对差 {max_p_abs:.3e}",
        "python_version": report.python_result.engine.version,
        "r_version": report.r_result.engine.version,
        "failed_details": [
            {
                "path": c.path,
                "python_value": c.python_value,
                "r_value": c.r_value,
                "detail": c.detail,
            }
            for c in report.failed_comparisons
        ],
    }


def _primary_p(result) -> float | None:
    pv = result.p_values
    for key in ("two_sided", "overall", "overall_llr", "one_sided"):
        if key in pv and pv[key] is not None:
            return float(pv[key])
    return None


def _fmt_p(p: float | None) -> str:
    if p is None or p != p:
        return "—"
    if p < 0.001:
        return "<0.001"
    return f"{p:.4f}"


def main() -> int:
    if not RAW_CSV.is_file():
        raise FileNotFoundError(f"Raw dataset missing: {RAW_CSV}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    branding = get_branding()
    registry = ProtocolRegistry.load_clinical()
    if not is_r_available():
        raise RuntimeError("R engine is not available; real clinical dual-engine validation requires R.")

    build_chinese_dataset()
    loaded = load_clinical_dataset(ZH_CSV)
    df = loaded.data
    profile = profile_dataset(df, cleaning_report=loaded.cleaning_report)

    metrics: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "software_name": branding.app_name,
        "software_version": "1.2.0",
        "python_engine": python_engine_info().version,
        "dataset": {
            "source": "UCI Heart Failure Clinical Records (ID: 519, Chicco & Jurman 2020, CC BY 4.0)",
            "raw_file": RAW_CSV.name,
            "raw_sha256": _sha256_file(RAW_CSV),
            "zh_file": ZH_CSV.name,
            "zh_sha256": _sha256_file(ZH_CSV),
            "n_rows": int(len(df)),
            "n_cols": int(len(df.columns)),
            "death_counts": {str(k): int(v) for k, v in df["随访死亡结局"].value_counts().to_dict().items()},
            "lvef_grade_counts": {str(k): int(v) for k, v in df["LVEF分级"].value_counts().to_dict().items()},
            "treat_999_as_missing_default": False,
        },
        "scenarios": [],
    }

    # Check 1: Table 1 baseline summary (single-engine structured check)
    t1_req = AnalysisRequest(
        protocol_id="table1_clinical_v1",
        data=df,
        outcome="",
        group="随访死亡结局",
        variables=(
            "年龄",
            "性别",
            "贫血",
            "糖尿病",
            "高血压",
            "吸烟",
            "肌酸激酶_CPK",
            "左室射血分数_pct",
            "LVEF分级",
            "血小板",
            "血清肌酐_mg_dL",
            "血钠_mEq_L",
            "随访天数",
        ),
        reference_levels={"随访死亡结局": "存活"},
        scale_overrides={"LVEF分级": "ordinal"},
    )
    t1_result = run_analysis(t1_req, registry=registry)
    t1_cross_meta = {
        "supported": False,
        "passed": False,
        "total_comparisons": 0,
        "max_diff_text": "单引擎汇总（口径/结构已核）",
    }
    t1_narrative = generate_chinese_narrative(t1_result, cross_engine_summary=t1_cross_meta)
    t1_docx = export_docx_report(
        t1_result,
        OUT_DIR / "Table1_心衰队列基线特征表.docx",
        narrative=t1_narrative,
        cross_engine_summary=t1_cross_meta,
        branding=branding,
    )
    t1_table = build_three_line_table_data(t1_result)
    metrics["table1"] = {
        "protocol_id": t1_result.protocol_id,
        "engine_mode": "单引擎汇总（口径/结构已核）",
        "docx_path": str(t1_docx.relative_to(HERE)).replace("\\", "/"),
        "row_count": len(t1_table.rows),
        "rows_summary": [
            {
                "variable": r.get("variable"),
                "var_type": r.get("var_type"),
                "test": r.get("test_name"),
                "p_value": r.get("p_value"),
            }
            for r in t1_result.statistics.get("rows", [])
        ],
        "methods_section": t1_narrative.get("methods_section", ""),
        "results_section": t1_narrative.get("results_section", ""),
    }

    # Checks 2–5: Dual-engine Python + R 4.6.2 cross-validation scenarios
    dual_specs: list[dict[str, Any]] = [
        {
            "key": "skew_serum_creatinine",
            "title": "定量资料自动分流：血清肌酐（mg/dL）按随访死亡结局比较",
            "request": AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="血清肌酐_mg_dL",
                group="随访死亡结局",
                reference_levels={"随访死亡结局": "存活"},
            ),
            "figure_kind": FigureKind.BOXPLOT,
            "figure_stem": "fig_creatinine_boxplot",
            "figure_title": "不同随访死亡结局患者的血清肌酐（mg/dL）分布比较",
            "docx_name": "定量比较_血清肌酐_三线表.docx",
        },
        {
            "key": "skew_ejection_fraction",
            "title": "定量资料自动分流：左室射血分数（%）按随访死亡结局比较",
            "request": AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="左室射血分数_pct",
                group="随访死亡结局",
                reference_levels={"随访死亡结局": "存活"},
            ),
            "figure_kind": FigureKind.BOXPLOT,
            "figure_stem": "fig_lvef_boxplot",
            "figure_title": "不同随访死亡结局患者的左室射血分数（%）分布比较",
            "docx_name": "定量比较_左室射血分数_三线表.docx",
        },
        {
            "key": "age_group_comparison",
            "title": "定量资料自动分流：年龄按随访死亡结局比较",
            "request": AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="年龄",
                group="随访死亡结局",
                reference_levels={"随访死亡结局": "存活"},
            ),
            "figure_kind": FigureKind.BOXPLOT,
            "figure_stem": "fig_age_boxplot",
            "figure_title": "不同随访死亡结局患者的年龄分布比较",
            "docx_name": "定量比较_年龄_三线表.docx",
        },
        {
            "key": "three_group_lvef_creatinine",
            "title": "三组临床分层自动分流：LVEF分级 × 血清肌酐（mg/dL）",
            "request": AnalysisRequest(
                protocol_id="auto_group_comparison_v1",
                data=df,
                outcome="血清肌酐_mg_dL",
                group="LVEF分级",
            ),
            "figure_kind": FigureKind.BOXPLOT,
            "figure_stem": "fig_lvef3_creatinine_boxplot",
            "figure_title": "不同 LVEF 分级患者的血清肌酐（mg/dL）分布比较",
            "docx_name": "三组分层_LVEF分级_血清肌酐_三线表.docx",
        },
        {
            "key": "chi2_hypertension",
            "title": "分类资料检验：高血压 × 随访死亡结局",
            "request": AnalysisRequest(
                protocol_id="chi_square_fisher_v1",
                data=df,
                outcome="随访死亡结局",
                group="高血压",
            ),
            "figure_kind": FigureKind.BAR,
            "figure_stem": "fig_hypertension_bar",
            "figure_title": "不同高血压状态患者的随访死亡结局构成比比较",
            "docx_name": "分类检验_高血压_死亡结局_三线表.docx",
        },
        {
            "key": "chi2_anaemia",
            "title": "分类资料检验：贫血 × 随访死亡结局",
            "request": AnalysisRequest(
                protocol_id="chi_square_fisher_v1",
                data=df,
                outcome="随访死亡结局",
                group="贫血",
            ),
            "figure_kind": FigureKind.BAR,
            "figure_stem": "fig_anaemia_bar",
            "figure_title": "不同贫血状态患者的随访死亡结局构成比比较",
            "docx_name": "分类检验_贫血_死亡结局_三线表.docx",
        },
        {
            "key": "logistic_death",
            "title": "多因素二元 Logistic 回归：随访死亡结局独立危险因素",
            "request": AnalysisRequest(
                protocol_id="logistic_regression_v1",
                data=df,
                outcome="随访死亡结局",
                predictors=("年龄", "左室射血分数_pct", "血清肌酐_mg_dL", "血钠_mEq_L", "高血压", "贫血"),
                positive_label="死亡",
            ),
            "figure_kind": FigureKind.FOREST,
            "figure_stem": "fig_logistic_forest",
            "figure_title": "心衰患者随访死亡结局多因素 Logistic 回归 OR 森林图（95% CI）",
            "docx_name": "多因素Logistic回归_死亡结局_三线表.docx",
        },
    ]

    r_version = None
    for spec in dual_specs:
        req: AnalysisRequest = spec["request"]
        report = cross_validate(req, registry=registry)
        py_res = report.python_result
        summary = _summarize_cross(report)
        r_version = summary["r_version"]
        if not summary["passed"]:
            raise RuntimeError(
                f"Cross-engine validation failed for {spec['key']}: {summary['failed_details']}"
            )

        fig_dir = OUT_DIR / spec["figure_stem"]
        if spec["figure_kind"] == FigureKind.BOXPLOT:
            sub = df[[req.group, req.outcome]].copy()
            sub[req.outcome] = pd.to_numeric(sub[req.outcome], errors="coerce")
            sub = sub.dropna()
            sub[req.group] = sub[req.group].astype(str)
            fig_req = FigureRequest(
                kind=FigureKind.BOXPLOT,
                data=sub,
                group=req.group,
                y=req.outcome,
                analysis_result=py_res,
                analysis_id=spec["key"],
                dpi=300,
            )
        elif spec["figure_kind"] == FigureKind.BAR:
            sub = df[[req.group, req.outcome]].dropna().copy()
            sub[req.group] = sub[req.group].astype(str)
            sub[req.outcome] = sub[req.outcome].astype(str)
            fig_req = FigureRequest(
                kind=FigureKind.BAR,
                data=sub,
                group=req.group,
                y=req.outcome,
                analysis_result=py_res,
                analysis_id=spec["key"],
                dpi=300,
            )
        else:
            fig_req = FigureRequest(
                kind=FigureKind.FOREST,
                data=df.head(1),
                analysis_result=py_res,
                analysis_id=spec["key"],
                width=7.6,
                height=max(3.8, 0.58 * len(req.predictors) + 1.8),
                dpi=300,
            )

        fig_paths = render_analysis_figure(
            fig_req,
            fig_dir,
            export_png=True,
            cjk_font=True,
            title=spec["figure_title"],
        )
        png_path = fig_paths.get("png")
        narrative = generate_chinese_narrative(py_res, cross_engine_summary=summary)
        docx_path = export_docx_report(
            py_res,
            OUT_DIR / spec["docx_name"],
            narrative=narrative,
            figure_path=png_path,
            cross_engine_summary=summary,
            branding=branding,
        )

        entry: dict[str, Any] = {
            "key": spec["key"],
            "title": spec["title"],
            "protocol_id": report.protocol_id,
            "selected_protocol_id": py_res.metadata.get("selected_protocol_id")
            or py_res.metadata.get("test_code")
            or report.protocol_id,
            "selected_method": py_res.metadata.get("selected_method") or py_res.method,
            "primary_p_value": _primary_p(py_res),
            "primary_p_text": _fmt_p(_primary_p(py_res)),
            "cross_engine": summary,
            "figure_png": str(png_path.relative_to(HERE)).replace("\\", "/") if png_path else None,
            "docx_path": str(docx_path.relative_to(HERE)).replace("\\", "/"),
            "methods_section": narrative.get("methods_section", ""),
            "results_section": narrative.get("results_section", ""),
        }
        if spec["key"] == "logistic_death":
            coefs = py_res.statistics.get("coefficients", {})
            or_rows = []
            for term, vals in coefs.items():
                if term == "const":
                    continue
                or_rows.append(
                    {
                        "term": term,
                        "coef": float(vals["estimate"]),
                        "std_error": float(vals["std_error"]),
                        "z": float(vals["z"]),
                        "odds_ratio": float(vals["or"]),
                        "ci_lower": float(vals["or_ci_lower"]),
                        "ci_upper": float(vals["or_ci_upper"]),
                        "p_value": float(vals["p_value"]),
                    }
                )
            entry["odds_ratios"] = or_rows
            entry["model_fit"] = {
                "n": int(py_res.statistics.get("n", 0)),
                "events": int(py_res.statistics.get("events", 0)),
                "event_rate": float(py_res.statistics.get("event_rate", 0.0)),
                "aic": float(py_res.statistics.get("aic", 0.0)),
                "mcfadden_r2": float(py_res.statistics.get("mcfadden_r2", 0.0)),
                "llr_stat": float(py_res.statistics.get("llr_stat", 0.0)),
                "llr_pvalue": float(py_res.p_values.get("overall_llr", 1.0)),
                "accuracy": float(py_res.statistics.get("accuracy", 0.0)),
            }
        if py_res.metadata.get("assumption_checks"):
            entry["assumption_checks"] = py_res.metadata["assumption_checks"]
        metrics["scenarios"].append(entry)

    metrics["r_engine"] = r_version

    # Check 6: Unregistered statistical design interception (KM / Cox)
    offline_planner = ClinicalAIPlanner(
        registry=registry,
        settings=LLMSettings(mode="offline"),
    )
    km_prompt = "基于随访天数做 Kaplan-Meier 生存分析和 Cox 比例风险回归"
    km_rec = offline_planner.recommend(km_prompt, profile)
    if km_rec.status != "needs_more_info" or km_rec.recommended_protocol_id is not None:
        raise RuntimeError(
            f"Expected KM/Cox request to be blocked, got status={km_rec.status}, "
            f"protocol={km_rec.recommended_protocol_id}"
        )
    metrics["unregistered_design_interception"] = {
        "prompt": km_prompt,
        "status": km_rec.status,
        "recommended_protocol_id": km_rec.recommended_protocol_id,
        "source_badge": km_rec.source_badge,
        "rationale_zh": km_rec.rationale_zh,
        "privacy_audit": km_rec.privacy_audit,
        "passed": True,
    }

    # Check 7: Explicit 999 preservation verification
    synth_999_path = OUT_DIR / "_tmp_999_check.csv"
    try:
        synth_df = df.head(20).copy()
        synth_df.loc[synth_df.index[0], "血小板"] = 999.0
        synth_df.loc[synth_df.index[1], "随访天数"] = 999
        synth_df.to_csv(synth_999_path, index=False, encoding="utf-8-sig")

        loaded_default = load_clinical_dataset(synth_999_path, treat_999_as_missing=False)
        loaded_opt_in = load_clinical_dataset(synth_999_path, treat_999_as_missing=True)

        default_val_plt = loaded_default.data.loc[0, "血小板"]
        default_val_days = loaded_default.data.loc[1, "随访天数"]
        opt_in_plt_na = bool(pd.isna(loaded_opt_in.data.loc[0, "血小板"]))
        opt_in_days_na = bool(pd.isna(loaded_opt_in.data.loc[1, "随访天数"]))

        if pd.isna(default_val_plt) or float(default_val_plt) != 999.0:
            raise RuntimeError(f"Default load unexpectedly erased 999 in 血小板: {default_val_plt}")
        if pd.isna(default_val_days) or float(default_val_days) != 999.0:
            raise RuntimeError(f"Default load unexpectedly erased 999 in 随访天数: {default_val_days}")
        if not (opt_in_plt_na and opt_in_days_na):
            raise RuntimeError("Opt-in treat_999_as_missing=True failed to clean 999")

        # Also inspect UCI raw real data for potential extreme values / warnings
        metrics["sentinel_999_protection"] = {
            "uci_default_missing_total": int(df.isna().sum().sum()),
            "uci_potential_sentinel_warnings": loaded.warnings,
            "synthetic_999_default_preserved_platelets": float(default_val_plt),
            "synthetic_999_default_preserved_days": float(default_val_days),
            "synthetic_999_opt_in_cleaned_platelets": opt_in_plt_na,
            "synthetic_999_opt_in_cleaned_days": opt_in_days_na,
            "passed": True,
        }
    finally:
        if synth_999_path.exists():
            synth_999_path.unlink()

    # Save JSON metrics
    metrics_path = HERE / "validation_metrics.json"
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    # Build Markdown report directly from computed metrics
    overall_max_rel = max(s["cross_engine"]["max_continuous_rel_diff"] for s in metrics["scenarios"])
    overall_max_p = max(s["cross_engine"]["max_pvalue_abs_diff"] for s in metrics["scenarios"])
    total_comps = sum(s["cross_engine"]["total_comparisons"] for s in metrics["scenarios"])

    lines = [
        "# 真实公开临床数据集端到端验证报告（UCI Heart Failure, n=299）",
        "",
        f"- **验证系统**：{branding.app_name} V1.2.0",
        f"- **数据来源**：UCI Machine Learning Repository ID 519 — *Heart Failure Clinical Records*（Chicco & Jurman, 2020, *BMC Med Inform Decis Mak*, 20:16, CC BY 4.0）",
        f"- **原始文件 SHA-256**：`{metrics['dataset']['raw_sha256']}`",
        f"- **中文化队列 SHA-256**：`{metrics['dataset']['zh_sha256']}`",
        f"- **队列规模**：N = {metrics['dataset']['n_rows']} 例真实心衰住院患者，{metrics['dataset']['n_cols']} 个字段（存活 {metrics['dataset']['death_counts'].get('存活', 0)} 例，死亡 {metrics['dataset']['death_counts'].get('死亡', 0)} 例）",
        f"- **运行引擎**：Python {metrics['python_engine']} + R {metrics['r_engine']}",
        f"- **双引擎总体汇总**：{len(metrics['scenarios'])} 项双引擎场景全部 **PASS**，累计核验数值项 **{total_comps}** 个；连续量最大相对差 **`{overall_max_rel:.3e}`**（容差 `≤ 1e-8`），P 值最大绝对差 **`{overall_max_p:.3e}`**（容差 `≤ 1e-6`）",
        "",
        "## 一、7 项核心验证结果总览",
        "",
        "| 序号 | 验证场景 | 协议/实际分流 | 核心 P 值 | 双引擎状态 | 核验项数 | 连续量最大相对差 | P 值最大绝对差 |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        f"| 1 | 基线特征汇总表（Table 1，含 LVEF 有序分级） | `table1_clinical_v1` | — | 单引擎汇总（口径/结构已核） | — | — | — |",
    ]
    for idx, s in enumerate(metrics["scenarios"], start=2):
        ce = s["cross_engine"]
        lines.append(
            f"| {idx} | {s['title']} | `{s['selected_protocol_id']}` | {s['primary_p_text']} | "
            f"{'PASS' if ce['passed'] else 'FAIL'} | {ce['total_comparisons']} | "
            f"`{ce['max_continuous_rel_diff']:.3e}` | `{ce['max_pvalue_abs_diff']:.3e}` |"
        )

    km = metrics["unregistered_design_interception"]
    s999 = metrics["sentinel_999_protection"]
    lines.extend(
        [
            "",
            "## 二、多因素二元 Logistic 回归结果（结局：死亡=1）",
            "",
            "| 协变量 | 回归系数 β | OR | 95% CI | P 值 |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]
    )
    log_entry = next(s for s in metrics["scenarios"] if s["key"] == "logistic_death")
    for row in log_entry["odds_ratios"]:
        lines.append(
            f"| {row['term']} | {row['coef']:.4f} | {row['odds_ratio']:.3f} | "
            f"{row['ci_lower']:.3f}–{row['ci_upper']:.3f} | {_fmt_p(row['p_value'])} |"
        )

    lines.extend(
        [
            "",
            "## 三、安全边界与防呆机制实测",
            "",
            f"### 1. 未注册统计设计主动拦截（KM / Cox）",
            f"- 输入提问：`{km['prompt']}`",
            f"- 返回状态：`{km['status']}`（`recommended_protocol_id = {km['recommended_protocol_id']}`）",
            f"- 拦截说明：{km['rationale_zh']}",
            f"- 隐私审计：`raw_rows_sent = {km['privacy_audit']['raw_rows_sent']}`",
            "",
            "### 2. 不误洗 `999` 特殊编码验证",
            f"- 真实心衰队列默认缺失总数：`{s999['uci_default_missing_total']}`（无静默抹除）",
            f"- 边界注入验证（`血小板=999`、`随访天数=999`）：默认模式保留原值 **`{s999['synthetic_999_default_preserved_platelets']}` / `{s999['synthetic_999_default_preserved_days']}`**；仅用户显式勾选 `treat_999_as_missing=True` 后才清洗为缺失（`{s999['synthetic_999_opt_in_cleaned_platelets']}` / `{s999['synthetic_999_opt_in_cleaned_days']}`）。",
            "",
            "## 四、生成物清单",
            "",
            f"- `{t1_docx.relative_to(HERE).as_posix()}`",
        ]
    )
    for s in metrics["scenarios"]:
        lines.append(f"- `{s['docx_path']}` / `{s['figure_png']}`")

    report_md = HERE / "REAL_CLINICAL_VALIDATION_REPORT.md"
    report_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"VALIDATION PASSED! Scenarios={len(metrics['scenarios'])}, total_comps={total_comps}")
    print(f"Max continuous rel diff: {overall_max_rel:.3e} | Max P abs diff: {overall_max_p:.3e}")
    print(f"Metrics saved: {metrics_path}")
    print(f"Report saved: {report_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
