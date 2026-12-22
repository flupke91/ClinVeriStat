"""Chinese Medical Association standard three-line table Word (.docx) exporter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Inches, Pt, RGBColor
from pydantic import BaseModel, Field

from ..branding import BrandingConfig, get_branding
from ..engine.models import AnalysisResult


class ThreeLineTable(BaseModel):
    title: str
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    footnotes: list[str] = Field(default_factory=list)
    caption: str = ""


def format_p_value(p: float | None) -> str:
    if p is None:
        return "—"
    try:
        val = float(p)
    except (TypeError, ValueError):
        return "—"
    if val != val:  # NaN
        return "—"
    if val < 0.001:
        return "<0.001"
    return f"{val:.3f}"


def _fmt_num(v: Any, digits: int = 3) -> str:
    if v is None:
        return "—"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f != f:
        return "—"
    return f"{f:.{digits}f}"


def _ci_pct(result: AnalysisResult) -> int:
    alpha = float(result.parameters.get("alpha", 0.05))
    ci_level = float(result.parameters.get("ci_level", 1.0 - alpha))
    return int(round(ci_level * 100))


def _alt_label(result: AnalysisResult, *, corr: bool = False) -> str:
    alt = str(result.parameters.get("alternative", "two-sided")).lower()
    if alt == "two-sided":
        return "双侧检验"
    if corr:
        return "单侧正相关检验（r>0）" if alt == "greater" else "单侧负相关检验（r<0）"
    target = result.metadata.get("target_group") or "目标组"
    ref = result.metadata.get("reference_group") or "参照组"
    op = ">" if alt == "greater" else "<"
    return f"单侧检验（{target} {op} {ref}）"


def _fmt_p_clause(p: float | None, prefix: str = "P") -> str:
    p_str = format_p_value(p)
    return f"{prefix}{p_str}" if p_str.startswith("<") else f"{prefix}={p_str}"


def _one_sided_ci_note(result: AnalysisResult) -> str | None:
    alt = str(result.parameters.get("alternative", "two-sided")).lower()
    if alt == "two-sided":
        return None
    alpha = float(result.parameters.get("alpha", 0.05))
    equiv_pct = round(max(0.0, 1.0 - 2.0 * alpha) * 100.0, 2)
    equiv_str = f"{equiv_pct:g}%"
    return (
        f"单侧检验口径说明：区间估计均为双侧置信区间；单侧检验水准 α={alpha} "
        f"等价于双侧 {equiv_str} CI（1-2α），临界边界处以单侧 P 值为准。"
    )
def _primary_p(pvals: dict[str, Any]) -> float | None:
    if "two_sided" in pvals:
        return pvals.get("two_sided")
    if "one_sided" in pvals:
        return pvals.get("one_sided")
    if "overall" in pvals:
        return pvals.get("overall")
    return None


def build_three_line_table_data(result: AnalysisResult) -> ThreeLineTable:
    """Convert any AnalysisResult into a structured Chinese medical three-line table."""
    method = result.method
    stats = result.statistics
    pvals = result.p_values
    eff = result.effect_size
    meta = result.metadata
    alpha = float(result.parameters.get("alpha", 0.05))
    ci_pct = _ci_pct(result)
    alt_txt = _alt_label(result, corr=method in {"auto_correlation", "pearson_correlation", "spearman_correlation"})

    if method == "table_one":
        groups: list[str] = list(stats.get("groups", []))
        counts: dict[str, int] = dict(stats.get("group_counts", {}))
        total_n = stats.get("total_n", "")
        headers = [
            "基线特征",
            f"总体 (n={total_n})",
            *[f"{g} (n={counts.get(g, '')})" for g in groups],
            "统计量",
            "P 值",
        ]
        rows: list[list[str]] = []
        used_tests: set[str] = set()
        for r in stats.get("rows", []):
            vtype = r.get("var_type")
            if vtype == "categorical":
                used_tests.add(r.get("test_method", ""))
                sname = str(r.get("statistic_name", ""))
                sval = r.get("statistic_value")
                if sval is not None:
                    if sname == "chi2_yates":
                        stat_str = f"χ²={_fmt_num(sval, 2)}*"
                    elif sname == "chi2":
                        stat_str = f"χ²={_fmt_num(sval, 2)}"
                    else:
                        stat_str = f"{sname}={_fmt_num(sval, 2)}"
                else:
                    stat_str = sname or "—"
                rows.append(
                    [
                        str(r["variable"]),
                        r.get("summary_overall", ""),
                        *[r.get("group_summaries", {}).get(g, "—") for g in groups],
                        stat_str,
                        format_p_value(r.get("p_value")),
                    ]
                )
            elif vtype == "categorical_level":
                rows.append(
                    [
                        f"　{r['level']}",
                        r.get("summary_overall", ""),
                        *[r.get("group_summaries", {}).get(g, "—") for g in groups],
                        "",
                        "",
                    ]
                )
            else:
                used_tests.add(r.get("test_method", ""))
                sname = str(r.get("statistic_name", ""))
                sval = r.get("statistic_value")
                if sval is not None:
                    digits = 1 if sname == "U" and abs(float(sval)) >= 100 else 2
                    stat_str = f"{sname}={_fmt_num(sval, digits)}"
                else:
                    stat_str = sname or "—"
                dist_tag = " (x̄±s)" if r.get("distribution") == "normal" else " [M(P25,P75)]"
                rows.append(
                    [
                        f"{r['variable']}{dist_tag}",
                        r.get("summary_overall", ""),
                        *[r.get("group_summaries", {}).get(g, "—") for g in groups],
                        stat_str,
                        format_p_value(r.get("p_value")),
                    ]
                )
        used_tests.discard("")
        has_yates = any(r.get("statistic_name") == "chi2_yates" for r in stats.get("rows", []))
        has_ordinal = bool(meta.get("has_ordinal")) or any(r.get("distribution") == "ordinal" for r in stats.get("rows", []))
        fn_list = [
            "注：正态分布连续变量以均值±标准差（x̄±s）表示，偏态分布以中位数（四分位数间距）[M(P25, P75)] 表示，分类变量以例数（百分比）[n(%)] 表示。",
            f"组间比较方法：{'、'.join(sorted(used_tests)) or '自动匹配'}。"
            + (" * 表示采用 Yates 连续性校正 χ² 值。" if has_yates else ""),
        ]
        if has_ordinal:
            fn_list.append("等级（有序分类）资料采用 Mann-Whitney U / Kruskal-Wallis H 秩和检验进行组间比较。")
        fn_list.append(
            f"检验水准 α = {alpha}；缺失值处理策略：完全案例分析（complete-case）。"
        )
        return ThreeLineTable(
            title=f"表 1  不同 {stats.get('group_column', '分组')} 患者基线特征比较",
            headers=headers,
            rows=rows,
            footnotes=fn_list,
        )

    if method == "auto_group_comparison":
        sel_id = meta.get("selected_protocol_id", "")
        sel_label = meta.get("selected_method_label", sel_id)
        groups = list(meta.get("groups", []))
        desc = stats.get("group_descriptives", {})
        outcome = meta.get("outcome", "指标")
        all_normal = bool(meta.get("all_normal", False))
        summary_col = "x̄±s" if all_normal else "M (P25, P75)"
        headers = ["分组", "样本量 (n)", summary_col, "检验统计量", "P 值", "效应量"]
        rows = []
        if "t" in stats:
            ci_lo = stats.get("mean_diff_ci_lower")
            ci_hi = stats.get("mean_diff_ci_upper")
            stat_txt = f"t={_fmt_num(stats.get('t'), 3)} (df={_fmt_num(stats.get('df'), 1)})"
            p_txt = format_p_value(_primary_p(pvals))
            eff_txt = (
                f"d={_fmt_num(eff.get('cohens_d'), 3)}"
                + (f"\n均数差 {ci_pct}% CI: {_fmt_num(ci_lo, 2)}～{_fmt_num(ci_hi, 2)}" if ci_lo is not None and ci_hi is not None else "")
            )
        elif "U" in stats:
            stat_txt = f"U={_fmt_num(stats.get('U'), 1)}"
            p_txt = format_p_value(_primary_p(pvals))
            eff_txt = f"r={_fmt_num(eff.get('rank_biserial'), 3)}"
        elif "F" in stats:
            stat_txt = f"F={_fmt_num(stats.get('F'), 3)} (df={stats.get('df1')},{stats.get('df2')})"
            p_txt = format_p_value(pvals.get("overall"))
            eff_txt = f"η²={_fmt_num(eff.get('eta_squared'), 3)}"
        else:
            stat_txt = f"H={_fmt_num(stats.get('H'), 3)} (df={stats.get('df')})"
            p_txt = format_p_value(pvals.get("overall"))
            eff_txt = f"ε²={_fmt_num(eff.get('epsilon_squared'), 3)}"

        for idx, g in enumerate(groups):
            gd = desc.get(g, {})
            if all_normal:
                val_txt = f"{_fmt_num(gd.get('mean'), 2)} ± {_fmt_num(gd.get('sd'), 2)}"
            else:
                val_txt = f"{_fmt_num(gd.get('median'), 2)} ({_fmt_num(gd.get('q1'), 2)}, {_fmt_num(gd.get('q3'), 2)})"
            rows.append(
                [
                    str(g),
                    str(gd.get("n", "—")),
                    val_txt,
                    stat_txt if idx == 0 else "",
                    p_txt if idx == 0 else "",
                    eff_txt if idx == 0 else "",
                ]
            )
        used_ad = any(a.name.startswith("anderson_darling:") for a in result.assumptions)
        norm_tag = "Anderson-Darling 正态性检验（n>5000）" if used_ad else "Shapiro-Wilk 正态性检验"
        alt_notes = [
            f"注：经前置 {norm_tag}与 Levene 方差齐性检验后，自动采用 {sel_label}；{alt_txt}，检验水准 α = {alpha}。",
            f"决策依据：{meta.get('branch_reason', '')}",
        ]
        os_note = _one_sided_ci_note(result)
        if os_note:
            alt_notes.append(os_note)
        return ThreeLineTable(
            title=f"表  不同 {meta.get('group_column', '分组')} 的 {outcome} 组间比较",
            headers=headers,
            rows=rows,
            footnotes=alt_notes,
        )

    if method == "chi_square_fisher":
        col_labels: list[str] = list(stats.get("col_labels", []))
        c_rows = stats.get("contingency_rows", [])
        test_label = meta.get("test_label", "卡方/Fisher 检验")
        headers = [str(meta.get("group_column", "分组")), *[f"{meta.get('outcome', '结局')}={c}" for c in col_labels], "合计", "统计量", "P 值"]
        rows = []
        stat_txt = (
            f"χ²={_fmt_num(stats.get('statistic'), 3)} (df={stats.get('df')})"
            if stats.get("statistic") is not None
            else "Fisher"
        )
        p_txt = format_p_value(pvals.get("two_sided"))
        for idx, r in enumerate(c_rows):
            cells = r.get("cells", {})
            rows.append(
                [
                    str(r["row_label"]),
                    *[f"{cells.get(c, {}).get('count', 0)} ({cells.get(c, {}).get('row_pct', 0):.1f}%)" for c in col_labels],
                    str(r.get("total", 0)),
                    stat_txt if idx == 0 else "",
                    p_txt if idx == 0 else "",
                ]
            )
        return ThreeLineTable(
            title=f"表  {meta.get('group_column', '分组')} 与 {meta.get('outcome', '结局')} 的列联表比较 [n(%)]",
            headers=headers,
            rows=rows,
            footnotes=[
                f"注：检验方法为 {test_label}；Cramér's V = {_fmt_num(eff.get('cramers_v'), 3)}；检验水准 α = {alpha}。",
                f"决策依据：{meta.get('branch_reason', '')}",
            ],
        )

    if method in {"auto_correlation", "pearson_correlation", "spearman_correlation"}:
        x_name = meta.get("x", "X")
        y_name = meta.get("y", "Y")
        if "r" in stats:
            coef_name, coef_val = "Pearson r", stats.get("r")
        else:
            coef_name, coef_val = "Spearman ρ", stats.get("rho")
        corr_notes = [
            f"注：{meta.get('branch_reason', '按协议完成双变量相关性检验。')}{alt_txt}，检验水准 α = {alpha}。",
        ]
        os_note = _one_sided_ci_note(result)
        if os_note:
            corr_notes.append(os_note)
        r_lo = stats.get("r_ci_lower")
        r_hi = stats.get("r_ci_upper")
        if r_lo is not None and r_hi is not None:
            headers = ["变量对", "样本量 (n)", "相关系数类型", "相关系数", f"{ci_pct}% CI", "P 值"]
            row = [
                f"{x_name} vs {y_name}",
                str(stats.get("n", "—")),
                coef_name,
                _fmt_num(coef_val, 3),
                f"{_fmt_num(r_lo, 3)}～{_fmt_num(r_hi, 3)}",
                format_p_value(_primary_p(pvals)),
            ]
        else:
            headers = ["变量对", "样本量 (n)", "相关系数类型", "相关系数", "P 值"]
            row = [
                f"{x_name} vs {y_name}",
                str(stats.get("n", "—")),
                coef_name,
                _fmt_num(coef_val, 3),
                format_p_value(_primary_p(pvals)),
            ]
        return ThreeLineTable(
            title=f"表  {x_name} 与 {y_name} 相关性分析结果",
            headers=headers,
            rows=[row],
            footnotes=corr_notes,
        )

    if method == "logistic_regression":
        coefs: dict[str, dict[str, Any]] = stats.get("coefficients", {})
        headers = ["变量", "β", "SE", "Wald z", f"OR ({ci_pct}% CI)", "P 值"]
        rows = []
        for name, c in coefs.items():
            label = "截距 (Intercept)" if name == "const" else name
            or_ci = f"{_fmt_num(c.get('or'), 3)} ({_fmt_num(c.get('or_ci_lower'), 3)}～{_fmt_num(c.get('or_ci_upper'), 3)})"
            rows.append(
                [
                    label,
                    _fmt_num(c.get("estimate"), 3),
                    _fmt_num(c.get("std_error"), 3),
                    _fmt_num(c.get("z"), 3),
                    or_ci,
                    format_p_value(c.get("p_value")),
                ]
            )
        pred_refs: dict[str, str] = dict(meta.get("predictor_references") or {})
        ref_note = (
            "分类协变量参照水平：" + "；".join(f"{k}={v}" for k, v in pred_refs.items()) + "。"
            if pred_refs
            else ""
        )
        diag_bits = [
            f"AIC={_fmt_num(stats.get('aic'), 2)}",
            f"McFadden R²={_fmt_num(stats.get('mcfadden_r2'), 3)}",
            f"似然比检验 {_fmt_p_clause(pvals.get('overall_llr'))}",
        ]
        if stats.get("auc") is not None:
            diag_bits.append(f"ROC-AUC (C-statistic)={_fmt_num(stats.get('auc'), 3)}")
        if stats.get("epv") is not None:
            epv_v = float(stats["epv"])
            diag_bits.append(f"EPV={epv_v:.2f}" + ("（<10，提示过拟合风险）" if epv_v < 10 else ""))
        if stats.get("max_vif") is not None:
            mv = float(stats["max_vif"])
            vtag = "（≥10，严重共线性）" if mv >= 10 else ("（5～10，中度共线性）" if mv >= 5 else "")
            diag_bits.append(f"最大 VIF={mv:.2f}{vtag}")
        fn_lr = [
            f"注：阳性结局={meta.get('positive_label', '1')}，对照参照={meta.get('reference_label', '0')}；n={stats.get('n', '—')}，事件数={stats.get('events', '—')}；检验水准 α = {alpha}，置信水平 {ci_pct}%。",
            "模型拟合与诊断指标：" + "，".join(diag_bits) + "。",
        ]
        if ref_note:
            fn_lr.append(ref_note)
        return ThreeLineTable(
            title=f"表  {meta.get('outcome', '结局')} 影响因素的二元 Logistic 回归分析",
            headers=headers,
            rows=rows,
            footnotes=fn_lr,
        )

    if method == "linear_regression":
        coefs = stats.get("coefficients", {})
        headers = ["变量", "B", "SE", "t", f"{ci_pct}% CI", "P 值"]
        rows = []
        for name, c in coefs.items():
            label = "截距 (Intercept)" if name == "const" else name
            ci_str = f"{_fmt_num(c.get('ci_lower'), 3)}～{_fmt_num(c.get('ci_upper'), 3)}"
            rows.append(
                [
                    label,
                    _fmt_num(c.get("estimate"), 3),
                    _fmt_num(c.get("std_error"), 3),
                    _fmt_num(c.get("t"), 3),
                    ci_str,
                    format_p_value(c.get("p_value")),
                ]
            )
        pred_refs = dict(meta.get("predictor_references") or {})
        lin_vif_frag = ""
        if stats.get("max_vif") is not None:
            mv = float(stats["max_vif"])
            vtag = "（≥10，严重共线性）" if mv >= 10 else ("（5～10，中度共线性）" if mv >= 5 else "")
            lin_vif_frag = f"，最大 VIF={mv:.2f}{vtag}"
        fn_lin = [
            f"注：R²={_fmt_num(stats.get('r_squared'), 3)}，调整后 R²={_fmt_num(stats.get('adjusted_r_squared'), 3)}，F={_fmt_num(stats.get('f_statistic'), 3)}，整体 {_fmt_p_clause(pvals.get('overall_f'))}{lin_vif_frag}；检验水准 α = {alpha}，置信水平 {ci_pct}%。",
        ]
        if pred_refs:
            fn_lin.append("分类协变量参照水平：" + "；".join(f"{k}={v}" for k, v in pred_refs.items()) + "。")
        return ThreeLineTable(
            title=f"表  {meta.get('outcome', '连续结局')} 线性回归分析结果",
            headers=headers,
            rows=rows,
            footnotes=fn_lin,
        )

    if method == "descriptive":
        ci_lo = stats.get("ci_lower", stats.get("ci95_lower"))
        ci_hi = stats.get("ci_upper", stats.get("ci95_upper"))
        return ThreeLineTable(
            title=f"表  {meta.get('variable', '指标')} 描述性统计结果",
            headers=["指标", "n", "x̄±s", f"均值 {ci_pct}% CI", "M (P25, P75)", "最小值～最大值"],
            rows=[
                [
                    str(meta.get("variable", "指标")),
                    str(stats.get("n", "—")),
                    f"{_fmt_num(stats.get('mean'), 2)} ± {_fmt_num(stats.get('std'), 2)}",
                    f"{_fmt_num(ci_lo, 2)}～{_fmt_num(ci_hi, 2)}",
                    f"{_fmt_num(stats.get('median'), 2)} ({_fmt_num(stats.get('q1'), 2)}, {_fmt_num(stats.get('q3'), 2)})",
                    f"{_fmt_num(stats.get('min'), 2)}～{_fmt_num(stats.get('max'), 2)}",
                ]
            ],
            footnotes=[f"注：置信水平 {ci_pct}%（α = {alpha}）；缺失值策略：完全案例分析。"],
        )

    if method == "independent_t_test":
        groups = list(meta.get("groups", ["组1", "组2"]))
        label = "Welch 独立样本 t 检验" if "welch" in result.protocol_id else "独立样本 Student t 检验"
        t_notes = [f"注：检验方法为 {label}；{alt_txt}，检验水准 α = {alpha}。"]
        os_note = _one_sided_ci_note(result)
        if os_note:
            t_notes.append(os_note)
        ci_lo = stats.get("mean_diff_ci_lower")
        ci_hi = stats.get("mean_diff_ci_upper")
        if ci_lo is not None and ci_hi is not None:
            headers = ["分组", "n", "x̄±s", "均数差 (组1-组2)", f"{ci_pct}% CI", "t (df)", "P 值", "Cohen's d"]
            rows = [
                [str(groups[0]), str(stats.get("n_group1", "—")), f"{_fmt_num(stats.get('mean_group1'), 2)} ± {_fmt_num(stats.get('sd_group1'), 2)}", _fmt_num(stats.get("mean_difference"), 3), f"{_fmt_num(ci_lo, 3)}～{_fmt_num(ci_hi, 3)}", f"{_fmt_num(stats.get('t'), 3)} ({_fmt_num(stats.get('df'), 1)})", format_p_value(_primary_p(pvals)), _fmt_num(eff.get("cohens_d"), 3)],
                [str(groups[1]) if len(groups) > 1 else "组2", str(stats.get("n_group2", "—")), f"{_fmt_num(stats.get('mean_group2'), 2)} ± {_fmt_num(stats.get('sd_group2'), 2)}", "", "", "", "", ""],
            ]
        else:
            headers = ["分组", "n", "x̄±s", "均数差 (组1-组2)", "t (df)", "P 值", "Cohen's d"]
            rows = [
                [str(groups[0]), str(stats.get("n_group1", "—")), f"{_fmt_num(stats.get('mean_group1'), 2)} ± {_fmt_num(stats.get('sd_group1'), 2)}", _fmt_num(stats.get("mean_difference"), 3), f"{_fmt_num(stats.get('t'), 3)} ({_fmt_num(stats.get('df'), 1)})", format_p_value(_primary_p(pvals)), _fmt_num(eff.get("cohens_d"), 3)],
                [str(groups[1]) if len(groups) > 1 else "组2", str(stats.get("n_group2", "—")), f"{_fmt_num(stats.get('mean_group2'), 2)} ± {_fmt_num(stats.get('sd_group2'), 2)}", "", "", "", ""],
            ]
        return ThreeLineTable(
            title=f"表  {meta.get('outcome', '指标')} {label}结果",
            headers=headers,
            rows=rows,
            footnotes=t_notes,
        )

    if method == "paired_t_test":
        groups = list(meta.get("groups", ["组1", "组2"]))
        pt_notes = [f"注：{alt_txt}，检验水准 α = {alpha}。"]
        os_note = _one_sided_ci_note(result)
        if os_note:
            pt_notes.append(os_note)
        ci_lo = stats.get("mean_diff_ci_lower")
        ci_hi = stats.get("mean_diff_ci_upper")
        if ci_lo is not None and ci_hi is not None:
            headers = ["比较方向", "配对数 (n)", "差值 x̄±s", f"差值 {ci_pct}% CI", "t (df)", "P 值", "Cohen's d"]
            rows = [[f"{groups[0]} - {groups[1] if len(groups) > 1 else '组2'}", str(stats.get("n_pairs", "—")), f"{_fmt_num(stats.get('mean_difference'), 3)} ± {_fmt_num(stats.get('sd_difference'), 3)}", f"{_fmt_num(ci_lo, 3)}～{_fmt_num(ci_hi, 3)}", f"{_fmt_num(stats.get('t'), 3)} ({_fmt_num(stats.get('df'), 1)})", format_p_value(_primary_p(pvals)), _fmt_num(eff.get("cohens_d"), 3)]]
        else:
            headers = ["比较方向", "配对数 (n)", "差值 x̄±s", "t (df)", "P 值", "Cohen's d"]
            rows = [[f"{groups[0]} - {groups[1] if len(groups) > 1 else '组2'}", str(stats.get("n_pairs", "—")), f"{_fmt_num(stats.get('mean_difference'), 3)} ± {_fmt_num(stats.get('sd_difference'), 3)}", f"{_fmt_num(stats.get('t'), 3)} ({_fmt_num(stats.get('df'), 1)})", format_p_value(_primary_p(pvals)), _fmt_num(eff.get("cohens_d"), 3)]]
        return ThreeLineTable(
            title=f"表  {meta.get('outcome', '指标')} 配对样本 t 检验结果",
            headers=headers,
            rows=rows,
            footnotes=pt_notes,
        )

    if method == "mann_whitney_u":
        groups = list(meta.get("groups", ["组1", "组2"]))
        mw_notes = [f"注：{alt_txt}，检验水准 α = {alpha}。"]
        os_note = _one_sided_ci_note(result)
        if os_note:
            mw_notes.append(os_note)
        return ThreeLineTable(
            title=f"表  {meta.get('outcome', '指标')} Mann-Whitney U 秩和检验结果",
            headers=["比较方向", "n₁ / n₂", "U 统计量", "P 值", "秩双列相关 r"],
            rows=[[f"{groups[0]} vs {groups[1] if len(groups) > 1 else '组2'}", f"{stats.get('n_group1', '—')} / {stats.get('n_group2', '—')}", _fmt_num(stats.get("U"), 1), format_p_value(_primary_p(pvals)), _fmt_num(eff.get("rank_biserial"), 3)]],
            footnotes=mw_notes,
        )

    if method == "one_way_anova":
        return ThreeLineTable(
            title="表  单因素方差分析（ANOVA）结果",
            headers=["变异来源", "离均差平方和 (SS)", "自由度 (df)", "均方 (MS)", "F 值", "P 值", "η²"],
            rows=[
                ["组间", _fmt_num(stats.get("ss_between"), 3), str(stats.get("df1", "—")), _fmt_num(stats.get("ms_between"), 3), _fmt_num(stats.get("F"), 3), format_p_value(pvals.get("overall")), _fmt_num(eff.get("eta_squared"), 3)],
                ["组内", _fmt_num(stats.get("ss_within"), 3), str(stats.get("df2", "—")), _fmt_num(stats.get("ms_within"), 3), "", "", ""],
                ["总计", _fmt_num(stats.get("ss_total"), 3), str(int(stats.get("df1", 0)) + int(stats.get("df2", 0))), "", "", "", ""],
            ],
            footnotes=[f"注：事后两两比较采用 Tukey HSD 法；检验水准 α = {alpha}。"],
        )

    if method == "two_way_anova":
        return ThreeLineTable(
            title="表  双因素方差分析（Type III SS）结果",
            headers=["效应项", "SS", "df", "F 值", "P 值", "偏 η²"],
            rows=[
                [f"主效应：{meta.get('factor1', '因子1')}", _fmt_num(stats.get("ss_factor1"), 3), str(stats.get("df_factor1", "—")), _fmt_num(stats.get("F_factor1"), 3), format_p_value(pvals.get("factor1")), _fmt_num(eff.get("partial_eta_squared_factor1"), 3)],
                [f"主效应：{meta.get('factor2', '因子2')}", _fmt_num(stats.get("ss_factor2"), 3), str(stats.get("df_factor2", "—")), _fmt_num(stats.get("F_factor2"), 3), format_p_value(pvals.get("factor2")), _fmt_num(eff.get("partial_eta_squared_factor2"), 3)],
                ["交互效应", _fmt_num(stats.get("ss_interaction"), 3), str(stats.get("df_interaction", "—")), _fmt_num(stats.get("F_interaction"), 3), format_p_value(pvals.get("interaction")), _fmt_num(eff.get("partial_eta_squared_interaction"), 3)],
                ["残差", _fmt_num(stats.get("residual_ss"), 3), str(stats.get("residual_df", "—")), "", "", ""],
            ],
            footnotes=[f"注：采用 Type III 平方和分解；检验水准 α = {alpha}。"],
        )

    if method == "kruskal_wallis":
        return ThreeLineTable(
            title="表  Kruskal-Wallis H 检验结果",
            headers=["检验方法", "总样本量 (n)", "H 统计量", "df", "P 值", "效应量 ε²"],
            rows=[["Kruskal-Wallis H", str(stats.get("n_total", "—")), _fmt_num(stats.get("H"), 3), str(stats.get("df", "—")), format_p_value(pvals.get("overall")), _fmt_num(eff.get("epsilon_squared"), 3)]],
            footnotes=[f"注：事后两两比较采用 Dunn 检验（Holm 校正）；检验水准 α = {alpha}。"],
        )

    # Generic fallback for other V1 protocols (t-test, ANOVA, MWU, KW, descriptive)
    rows = [[k, _fmt_num(v, 4) if isinstance(v, (int, float)) else str(v)] for k, v in stats.items() if not isinstance(v, (dict, list))]
    for pk, pv in pvals.items():
        if isinstance(pv, (int, float)):
            rows.append([f"P ({pk})", format_p_value(pv)])
    for ek, ev in eff.items():
        rows.append([f"效应量 ({ek})", _fmt_num(ev, 4)])
    return ThreeLineTable(
        title=f"表  {result.protocol_id} 统计分析结果",
        headers=["指标", "数值"],
        rows=rows,
        footnotes=[f"注：计算引擎 {result.engine.name} {result.engine.version}，协议 ID：{result.protocol_id}。"],
    )


def _set_run_font(run, *, east_asia: str = "SimSun", ascii_font: str = "Times New Roman", size_pt: float = 10.5, bold: bool = False, color: RGBColor | None = None) -> None:
    run.font.name = ascii_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), ascii_font)
    r_fonts.set(qn("w:hAnsi"), ascii_font)
    r_fonts.set(qn("w:eastAsia"), east_asia)


def _visual_width(text: str) -> float:
    """Estimate rendered character width (CJK chars count as 2.0, ASCII as 1.0)."""
    total = 0.0
    for ch in str(text):
        code = ord(ch)
        if code > 0x7F and ch not in {"±", "²", "×", "～", "—", "α", "β", "χ", "η", "ε", "ρ", "μ", "≥", "≤", "ū", "̄"}:
            total += 2.0
        else:
            total += 1.0
    return total


def _compute_col_widths_dxa(
    headers: list[str], rows: list[list[str]], total_dxa: int = 9638
) -> list[int]:
    """Allocate content-weighted column widths in dxa (17.0 cm A4 content width)."""
    n_cols = len(headers)
    if n_cols == 0:
        return []
    weights: list[float] = []
    for c_idx in range(n_cols):
        max_w = _visual_width(headers[c_idx])
        for row in rows:
            if c_idx < len(row):
                max_w = max(max_w, _visual_width(row[c_idx]))
        # Give header/variable column a comfortable floor and prevent numeric/stat cols from wrapping mid-number
        is_stat_col = "统计量" in headers[c_idx]
        floor = 15.0 if c_idx == 0 else (13.5 if is_stat_col else 8.0)
        cap = 30.0 if c_idx == 0 else 24.0
        weights.append(min(max(max_w + 2.0, floor), cap))
    min_col_w = min(700, max(1, total_dxa // n_cols))
    base_total = min_col_w * n_cols
    remaining = max(0, total_dxa - base_total)
    sum_w = sum(weights) or float(n_cols)
    widths = [min_col_w + int(remaining * w / sum_w) for w in weights]
    drift = total_dxa - sum(widths)
    for idx in range(drift):
        widths[idx % n_cols] += 1
    assert all(w > 0 for w in widths) and sum(widths) == total_dxa
    return widths


def _apply_fixed_layout_and_widths(table, col_widths_dxa: list[int]) -> None:
    """Enforce exact column widths, repeat header row, and prevent mid-row page splits."""
    total_dxa = sum(col_widths_dxa)
    tbl = table._tbl
    tbl_pr = tbl.tblPr

    # Fixed table width & layout so Word and WPS never squash Chinese headers
    for tag in ("w:tblW", "w:tblLayout"):
        existing = tbl_pr.find(qn(tag))
        if existing is not None:
            tbl_pr.remove(existing)
    tbl_pr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{total_dxa}" w:type="dxa"/>'))
    tbl_pr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))

    # Rebuild tblGrid explicitly
    old_grid = tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl.remove(old_grid)
    grid_xml = f'<w:tblGrid {nsdecls("w")}>' + "".join(
        f'<w:gridCol w:w="{w}"/>' for w in col_widths_dxa
    ) + "</w:tblGrid>"
    tbl_pr.addnext(parse_xml(grid_xml))

    for row_idx, row in enumerate(table.rows):
        tr_pr = row._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
        if row_idx == 0 and tr_pr.find(qn("w:tblHeader")) is None:
            tr_pr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
        for c_idx, cell in enumerate(row.cells):
            tc_pr = cell._tc.get_or_add_tcPr()
            old_w = tc_pr.find(qn("w:tcW"))
            if old_w is not None:
                tc_pr.remove(old_w)
            tc_pr.append(
                parse_xml(f'<w:tcW {nsdecls("w")} w:w="{col_widths_dxa[c_idx]}" w:type="dxa"/>')
            )


def _apply_three_line_borders(table) -> None:
    """Apply strict Chinese Medical Association three-line borders (no vertical lines)."""
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    borders_xml = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '  <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        '  <w:left w:val="none"/>'
        '  <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        '  <w:right w:val="none"/>'
        '  <w:insideH w:val="none"/>'
        '  <w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    tbl_pr.append(borders_xml)

    # Clear cell borders everywhere, then add 0.75pt bottom border on header row
    for row_idx, row in enumerate(table.rows):
        for cell in row.cells:
            tc_pr = cell._tc.get_or_add_tcPr()
            old_b = tc_pr.find(qn("w:tcBorders"))
            if old_b is not None:
                tc_pr.remove(old_b)
            if row_idx == 0:
                cb = parse_xml(
                    f'<w:tcBorders {nsdecls("w")}>'
                    '  <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
                    '  <w:left w:val="none"/>'
                    '  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
                    '  <w:right w:val="none"/>'
                    "</w:tcBorders>"
                )
            elif row_idx == len(table.rows) - 1:
                cb = parse_xml(
                    f'<w:tcBorders {nsdecls("w")}>'
                    '  <w:top w:val="none"/>'
                    '  <w:left w:val="none"/>'
                    '  <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
                    '  <w:right w:val="none"/>'
                    "</w:tcBorders>"
                )
            else:
                cb = parse_xml(
                    f'<w:tcBorders {nsdecls("w")}>'
                    '  <w:top w:val="none"/>'
                    '  <w:left w:val="none"/>'
                    '  <w:bottom w:val="none"/>'
                    '  <w:right w:val="none"/>'
                    "</w:tcBorders>"
                )
            tc_pr.append(cb)
            # Subtle cell padding
            old_mar = tc_pr.find(qn("w:tcMar"))
            if old_mar is not None:
                tc_pr.remove(old_mar)
            tc_pr.append(
                parse_xml(
                    f'<w:tcMar {nsdecls("w")}>'
                    '  <w:top w:w="48" w:type="dxa"/>'
                    '  <w:bottom w:w="48" w:type="dxa"/>'
                    '  <w:left w:w="75" w:type="dxa"/>'
                    '  <w:right w:w="75" w:type="dxa"/>'
                    "</w:tcMar>"
                )
            )


def export_docx_report(
    result: AnalysisResult,
    output_path: str | Path,
    *,
    narrative: dict[str, str] | None = None,
    figure_path: str | Path | None = None,
    cross_engine_summary: dict[str, Any] | None = None,
    branding: BrandingConfig | None = None,
) -> Path:
    """Export a publication-ready Word (.docx) document with strict three-line table."""
    branding = branding or get_branding()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()

    # Explicit A4 page size & balanced margins (usable width = 17.0 cm = 9638 dxa)
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)

    hdr_p = section.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hdr_run = hdr_p.add_run(branding.export_header)
    _set_run_font(hdr_run, size_pt=9, color=RGBColor(0x55, 0x62, 0x70))

    ftr_p = section.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    ftr_run = ftr_p.add_run(branding.copyright_text)
    _set_run_font(ftr_run, size_pt=8.5, color=RGBColor(0x6B, 0x72, 0x80))

    # Document Title
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(6)
    t_run = title_p.add_run(f"{branding.app_name} · 统计学分析报告")
    _set_run_font(t_run, size_pt=16, bold=True, color=RGBColor(0x0F, 0x2B, 0x46))

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(14)
    s_run = sub_p.add_run(
        f"分析协议：{result.protocol_id}　｜　主引擎：{result.engine.name} {result.engine.version}"
        + (f"　｜　{branding.institution_name}" if branding.institution_name else "")
    )
    _set_run_font(s_run, size_pt=9.5, color=RGBColor(0x47, 0x55, 0x69))

    # Table caption
    table_data = build_three_line_table_data(result)
    cap_p = doc.add_paragraph()
    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_p.paragraph_format.space_before = Pt(6)
    cap_p.paragraph_format.space_after = Pt(4)
    cap_p.paragraph_format.keep_with_next = True
    c_run = cap_p.add_run(table_data.title)
    _set_run_font(c_run, size_pt=11, bold=True)

    # Build Word three-line table with fixed A4 content-weighted column widths
    n_cols = len(table_data.headers)
    word_table = doc.add_table(rows=1 + len(table_data.rows), cols=n_cols)
    word_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    word_table.autofit = False
    col_widths_dxa = _compute_col_widths_dxa(table_data.headers, table_data.rows, total_dxa=9638)

    for c_idx, h_text in enumerate(table_data.headers):
        cell = word_table.cell(0, c_idx)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT if c_idx == 0 else WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.15
        r = p.add_run(str(h_text))
        _set_run_font(r, size_pt=9.0, bold=True)

    for r_idx, row_vals in enumerate(table_data.rows, start=1):
        for c_idx, val in enumerate(row_vals):
            cell = word_table.cell(r_idx, c_idx)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if c_idx == 0 else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(str(val))
            _set_run_font(r, size_pt=9.0)

    _apply_fixed_layout_and_widths(word_table, col_widths_dxa)
    _apply_three_line_borders(word_table)

    # Footnotes
    for fn in table_data.footnotes:
        fp = doc.add_paragraph()
        fp.paragraph_format.space_before = Pt(2)
        fp.paragraph_format.space_after = Pt(2)
        fr = fp.add_run(fn)
        _set_run_font(fr, size_pt=8.5, color=RGBColor(0x37, 0x41, 0x51))

    # Deterministic Chinese narrative sections
    if narrative:
        for heading, key in (
            ("一、统计学方法", "methods_section"),
            ("二、结果描述", "results_section"),
        ):
            content = narrative.get(key)
            if not content:
                continue
            hp = doc.add_paragraph()
            hp.paragraph_format.space_before = Pt(10)
            hp.paragraph_format.space_after = Pt(3)
            hp.paragraph_format.keep_with_next = True
            hr = hp.add_run(heading)
            _set_run_font(hr, size_pt=11.5, bold=True, color=RGBColor(0x0F, 0x2B, 0x46))

            bp = doc.add_paragraph()
            bp.paragraph_format.first_line_indent = Pt(21)
            bp.paragraph_format.line_spacing = 1.35
            br = bp.add_run(content)
            _set_run_font(br, size_pt=10.5)

    # Engine validation / summary section (optional)
    if cross_engine_summary:
        is_single_engine = cross_engine_summary.get("supported") is False
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(10)
        hp.paragraph_format.space_after = Pt(3)
        hp.paragraph_format.keep_with_next = True
        hr = hp.add_run(
            "三、计算引擎与统计口径说明" if is_single_engine else "三、Python / R 双引擎交叉验证记录"
        )
        _set_run_font(hr, size_pt=11.5, bold=True, color=RGBColor(0x0F, 0x2B, 0x46))

        detail_p = doc.add_paragraph()
        if is_single_engine:
            dr = detail_p.add_run(
                "引擎模式：单引擎汇总（口径/结构已核）；本表为多变量基线汇总表，"
                "未直接执行 R 交叉验证。如需双引擎数值一致性核验，可切换至「定量资料自动防呆比较」或「列联表卡方/Fisher」协议执行。"
            )
        elif cross_engine_summary.get("fallback_to_python"):
            dr = detail_p.add_run(
                f"交叉验证状态：R 执行失败，已回退 Python 单引擎；"
                f"回退原因：{cross_engine_summary.get('message', 'R 引擎执行异常')}。"
            )
        elif cross_engine_summary.get("passed"):
            status = "通过（一致性认证）"
            dr = detail_p.add_run(
                f"交叉验证状态：{status}；对比指标数：{cross_engine_summary.get('total_comparisons', 0)}；"
                f"最大数值差异：{cross_engine_summary.get('max_diff_text', '—')}。"
            )
        else:
            status = "未通过/未启用"
            dr = detail_p.add_run(
                f"交叉验证状态：{status}；对比指标数：{cross_engine_summary.get('total_comparisons', 0)}；"
                f"最大数值差异：{cross_engine_summary.get('max_diff_text', '—')}。"
            )
        _set_run_font(dr, size_pt=10)

    # Embedded 300 dpi figure (optional)
    if figure_path is not None and Path(figure_path).is_file():
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(10)
        hp.paragraph_format.space_after = Pt(3)
        hp.paragraph_format.keep_with_next = True
        hr = hp.add_run("附图（300 dpi 出版级预览）")
        _set_run_font(hr, size_pt=11.5, bold=True, color=RGBColor(0x0F, 0x2B, 0x46))

        img_p = doc.add_paragraph()
        img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        img_p.add_run().add_picture(str(figure_path), width=Inches(5.6))

    doc.save(str(out))
    return out
