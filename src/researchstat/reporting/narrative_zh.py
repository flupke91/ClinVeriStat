"""Deterministic Chinese medical statistics methods & results text templates.

Zero LLM hallucination: every number, statistic, test name, and P value is
formatted strictly from the verified AnalysisResult object.
"""

from __future__ import annotations

from typing import Any

from ..engine.models import AnalysisResult
from .docx_three_line import format_p_value


def _p_phrase(p: float | None, alpha: float = 0.05) -> str:
    if p is None:
        return "P 值未计算"
    p_str = format_p_value(p)
    sig = "差异具有统计学意义" if p < alpha else "差异无统计学意义"
    cmp_txt = f"P{p_str}" if p_str.startswith("<") else f"P={p_str}"
    return f"{cmp_txt}（{sig}）"


def generate_chinese_narrative(
    result: AnalysisResult,
    cross_engine_summary: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Generate paste-ready Chinese paper prose strictly from structured results."""
    alpha = float(result.parameters.get("alpha", 0.05))
    ci_level = float(result.parameters.get("ci_level", 1.0 - alpha))
    ci_pct = int(round(ci_level * 100))
    alt = str(result.parameters.get("alternative", "two-sided")).lower()
    method = result.method
    stats = result.statistics
    pvals = result.p_values
    eff = result.effect_size
    meta = result.metadata

    def _primary_p() -> float | None:
        if "two_sided" in pvals:
            return pvals.get("two_sided")
        if "one_sided" in pvals:
            return pvals.get("one_sided")
        if "overall" in pvals:
            return pvals.get("overall")
        return None

    if alt == "two-sided":
        alt_desc = "双侧检验"
        one_sided_note = ""
    elif method in {"auto_correlation", "pearson_correlation", "spearman_correlation"}:
        alt_desc = "单侧正相关检验（r>0）" if alt == "greater" else "单侧负相关检验（r<0）"
        equiv_pct = round(max(0.0, 1.0 - 2.0 * alpha) * 100.0, 2)
        one_sided_note = f"（注：区间估计为双侧区间；单侧 α={alpha} 等价于双侧 {equiv_pct:g}% CI，即 1-2α。）"
    else:
        tgt = meta.get("target_group") or "目标组"
        ref = meta.get("reference_group") or "参照组"
        op = ">" if alt == "greater" else "<"
        alt_desc = f"单侧检验（{tgt} {op} {ref}）"
        equiv_pct = round(max(0.0, 1.0 - 2.0 * alpha) * 100.0, 2)
        one_sided_note = f"（注：区间估计为双侧区间；单侧 α={alpha} 等价于双侧 {equiv_pct:g}% CI，即 1-2α。）"

    decision_note = ""
    if result.decision_trace:
        decision_note = "；".join(
            step.decision for step in result.decision_trace if step.decision
        )

    methods_section = (
        f"采用协议约束统计分析平台（协议编号：{result.protocol_id}，"
        f"主计算引擎：{result.engine.name} {result.engine.version}）进行数据分析。"
        f"采用{alt_desc}，以 P<{alpha} 为差异有统计学意义。{one_sided_note}"
    )
    results_section = ""

    if method == "table_one":
        used_ad = any(a.name.startswith("anderson_darling:") for a in result.assumptions)
        norm_name = "Anderson-Darling 大样本正态性检验（n>5000 自动切换）" if used_ad else "Shapiro-Wilk 正态性检验"
        groups = list(stats.get("groups", []))
        group_counts = stats.get("group_counts", {})
        grp_desc = "、".join(
            f"{g if str(g).endswith('组') else f'{g}组'}（n={group_counts.get(g, 0)}）"
            for g in groups
        )
        has_ordinal = bool(meta.get("has_ordinal")) or any(
            r.get("distribution") == "ordinal" for r in stats.get("rows", [])
        )
        ord_clause = "等级（有序分类）资料采用 Mann-Whitney U 或 Kruskal-Wallis H 秩和检验。" if has_ordinal else ""
        methods_section = (
            f"采用协议约束统计分析平台（{result.protocol_id}）进行基线特征分析。"
            f"计量资料先经 {norm_name}，符合正态分布者以均值±标准差（x̄±s）表示，"
            "组间比较采用独立样本 t 检验、Welch t 检验或单因素方差分析；"
            "非正态分布者以中位数（四分位数）[M(P25, P75)] 表示，组间比较采用 Mann-Whitney U 或 Kruskal-Wallis H 检验。"
            f"计数资料以例数（百分比）[n(%)] 表示，组间比较依据理论频数自动选用 Pearson χ²、Yates 连续性校正 χ² 或 Fisher 精确检验。{ord_clause}"
            f"检验水准 α={alpha}。"
        )
        sig_vars = []
        for r in stats.get("rows", []):
            p_v = r.get("p_value")
            if p_v is not None and p_v < alpha:
                p_fmt = format_p_value(p_v)
                p_txt = f"P{p_fmt}" if p_fmt.startswith("<") else f"P={p_fmt}"
                sig_vars.append(f"{r['variable']}（{p_txt}）")
        results_section = (
            f"共纳入有效样本 {stats.get('total_n', 0)} 例，分为 {grp_desc}。"
            + (
                f"组间比较显示，以下基线特征差异具有统计学意义：{'、'.join(sig_vars)}。"
                if sig_vars
                else f"各组间主要基线特征差异均无统计学意义（均 P≥{alpha}），基线均衡性良好。"
            )
        )

    elif method == "auto_group_comparison":
        used_ad = any(a.name.startswith("anderson_darling:") for a in result.assumptions)
        norm_name = "Anderson-Darling 正态性检验（因样本量 n>5000 自动切换）" if used_ad else "Shapiro-Wilk 正态性检验"
        outcome = meta.get("outcome", "指标")
        grp_col = meta.get("group_column", "分组")
        sel_label = meta.get("selected_method_label", meta.get("selected_protocol_id", ""))
        methods_section = (
            f"比较不同 {grp_col} 的 {outcome} 前，强制执行 {norm_name} 与 Levene 方差齐性检验。"
            f"{meta.get('branch_reason', '')}采用{alt_desc}，检验水准 α={alpha}。{one_sided_note}"
        )
        if "t" in stats:
            ci_lo = stats.get("mean_diff_ci_lower")
            ci_hi = stats.get("mean_diff_ci_upper")
            ci_frag = (
                f"（均数差 {stats.get('mean_difference', 0.0):.3f}，{ci_pct}% CI：{ci_lo:.3f}～{ci_hi:.3f}）"
                if ci_lo is not None and ci_hi is not None
                else ""
            )
            results_section = (
                f"经自动防呆检验分流，选用 {sel_label} 对不同 {grp_col} 的 {outcome} 进行比较。"
                f"结果显示：t={stats['t']:.3f}（df={stats['df']:.1f}）{ci_frag}，"
                f"{_p_phrase(_primary_p(), alpha)}，"
                f"效应量 Cohen's d={eff.get('cohens_d', 0.0):.3f}。"
            )
        elif "U" in stats:
            results_section = (
                f"经自动防呆检验分流，选用 {sel_label} 对不同 {grp_col} 的 {outcome} 进行比较。"
                f"结果显示：U={stats['U']:.1f}，"
                f"{_p_phrase(_primary_p(), alpha)}，"
                f"秩双列相关效应量 r={eff.get('rank_biserial', 0.0):.3f}。"
            )
        elif "F" in stats:
            results_section = (
                f"经自动防呆检验分流，选用 {sel_label} 对不同 {grp_col} 的 {outcome} 进行比较。"
                f"结果显示：F={stats['F']:.3f}（df={stats['df1']}, {stats['df2']}），"
                f"{_p_phrase(pvals.get('overall'), alpha)}，"
                f"效应量 η²={eff.get('eta_squared', 0.0):.3f}。"
            )
        else:
            results_section = (
                f"经自动防呆检验分流，选用 {sel_label} 对不同 {grp_col} 的 {outcome} 进行比较。"
                f"结果显示：H={stats.get('H', 0.0):.3f}（df={stats.get('df', 0)}），"
                f"{_p_phrase(pvals.get('overall'), alpha)}，"
                f"效应量 ε²={eff.get('epsilon_squared', 0.0):.3f}。"
            )

    elif method == "chi_square_fisher":
        test_label = meta.get("test_label", "卡方/Fisher 精确检验")
        methods_section = (
            f"对 {meta.get('group_column', '分组')} 与 {meta.get('outcome', '结局')} 构建列联表，"
            f"核验样本量与理论频数后采用 {test_label} 进行组间比较。{meta.get('branch_reason', '')}"
            f"检验水准 α={alpha}。"
        )
        stat_frag = (
            f"χ²={stats['statistic']:.3f}（df={stats['df']}），"
            if stats.get("statistic") is not None
            else ""
        )
        results_section = (
            f"共纳入 {stats.get('n_total', 0)} 例有效样本。"
            f"{test_label} 结果显示：{stat_frag}{_p_phrase(pvals.get('two_sided'), alpha)}，"
            f"效应量 Cramér's V={eff.get('cramers_v', 0.0):.3f}。"
        )

    elif method in {"auto_correlation", "pearson_correlation", "spearman_correlation"}:
        x_name = meta.get("x", "X")
        y_name = meta.get("y", "Y")
        is_pearson = "r" in stats
        coef_label = "Pearson r" if is_pearson else "Spearman ρ"
        coef_val = stats.get("r", stats.get("rho", 0.0))
        methods_section = (
            f"对 {x_name} 与 {y_name} 进行双变量相关性分析。"
            f"{meta.get('branch_reason', '')}采用{alt_desc}，检验水准 α={alpha}。{one_sided_note}"
        )
        direction = "正" if coef_val > 0 else ("负" if coef_val < 0 else "零")
        r_lo = stats.get("r_ci_lower")
        r_hi = stats.get("r_ci_upper")
        r_ci_frag = (
            f"，{ci_pct}% CI：{r_lo:.3f}～{r_hi:.3f}"
            if r_lo is not None and r_hi is not None
            else ""
        )
        results_section = (
            f"相关性分析（n={stats.get('n', 0)}）显示，{x_name} 与 {y_name} 呈{direction}相关"
            f"（{coef_label}={coef_val:.3f}{r_ci_frag}），{_p_phrase(_primary_p(), alpha)}。"
        )

    elif method == "logistic_regression":
        outcome = meta.get("outcome", "结局")
        pos_lbl = meta.get("positive_label", "1")
        ref_lbl = meta.get("reference_label", "0")
        pred_refs = dict(meta.get("predictor_references") or {})
        ref_clause = (
            "分类协变量参照水平设定为：" + "、".join(f"{k}={v}" for k, v in pred_refs.items()) + "。"
            if pred_refs
            else ""
        )
        methods_section = (
            f"以 {outcome}（{pos_lbl}=1，{ref_lbl}=0）为因变量，纳入 "
            f"{'、'.join(meta.get('predictors', []))} 构建二元 Logistic 回归模型，"
            f"计算偏回归系数（β）、标准误（SE）、Wald z 值、优势比（OR）及其 {ci_pct}% 置信区间（{ci_pct}% CI）。"
            f"{ref_clause}检验水准 α={alpha}。"
        )
        sig_items = []
        for name, c in stats.get("coefficients", {}).items():
            if name == "const":
                continue
            if c.get("p_value", 1.0) < alpha:
                p_fmt = format_p_value(c["p_value"])
                p_txt = f"P{p_fmt}" if p_fmt.startswith("<") else f"P={p_fmt}"
                sig_items.append(
                    f"{name}（OR={c['or']:.3f}，{ci_pct}% CI：{c['or_ci_lower']:.3f}～{c['or_ci_upper']:.3f}，"
                    f"{p_txt}）"
                )
        llr_p = format_p_value(pvals.get("overall_llr"))
        llr_p_txt = f"P{llr_p}" if llr_p.startswith("<") else f"P={llr_p}"
        lr_diag = ""
        if stats.get("auc") is not None:
            lr_diag += f"，区分度 ROC-AUC={float(stats['auc']):.3f}"
        if stats.get("epv") is not None:
            epv_v = float(stats["epv"])
            lr_diag += f"，EPV={epv_v:.2f}" + ("（<10，存在过拟合风险）" if epv_v < 10 else "")
        if stats.get("max_vif") is not None:
            mv = float(stats["max_vif"])
            vtag = "（≥10，严重多重共线性）" if mv >= 10 else ("（5～10，中度多重共线性）" if mv >= 5 else "")
            lr_diag += f"，最大 VIF={mv:.2f}{vtag}"
        results_section = (
            f"模型共纳入 {stats.get('n', 0)} 例样本（阳性事件 {stats.get('events', 0)} 例，"
            f"发生率 {stats.get('event_rate', 0.0) * 100:.1f}%），整体似然比检验 "
            f"χ²={stats.get('llr_stat', 0.0):.3f}，{llr_p_txt}，"
            f"AIC={stats.get('aic', 0.0):.2f}，McFadden R²={stats.get('mcfadden_r2', 0.0):.3f}{lr_diag}。"
            + (
                f"具有统计学意义的关联因素为：{'；'.join(sig_items)}。"
                if sig_items
                else "多因素分析中未发现达到统计学显著性的独立影响因素。"
            )
        )

    elif method == "linear_regression":
        pred_refs = dict(meta.get("predictor_references") or {})
        ref_clause = (
            "分类协变量参照水平：" + "、".join(f"{k}={v}" for k, v in pred_refs.items()) + "。"
            if pred_refs
            else ""
        )
        methods_section = (
            f"以 {meta.get('outcome', '连续结局')} 为因变量构建普通最小二乘（OLS）线性回归模型，"
            f"计算偏回归系数（B）、标准误（SE）、t 值及 {ci_pct}% 置信区间（{ci_pct}% CI）。"
            f"{ref_clause}检验水准 α={alpha}。"
        )
        lin_diag = ""
        if stats.get("max_vif") is not None:
            mv = float(stats["max_vif"])
            vtag = "（≥10，严重多重共线性）" if mv >= 10 else ("（5～10，中度多重共线性）" if mv >= 5 else "")
            lin_diag = f"，最大 VIF={mv:.2f}{vtag}"
        results_section = (
            f"线性回归模型（n={stats.get('n', 0)}）整体检验 F={stats.get('f_statistic', 0.0):.3f}，"
            f"{_p_phrase(pvals.get('overall_f'), alpha)}，R²={stats.get('r_squared', 0.0):.3f}，"
            f"调整后 R²={stats.get('adjusted_r_squared', 0.0):.3f}{lin_diag}。"
        )
    elif method == "descriptive":
        ci_lo = stats.get("ci_lower", stats.get("ci95_lower"))
        ci_hi = stats.get("ci_upper", stats.get("ci95_upper"))
        methods_section = f"对连续变量 {meta.get('variable', '指标')} 进行描述性统计，计算均值±标准差、{ci_pct}% 置信区间及中位数（四分位数）。"
        results_section = (
            f"有效样本 n={stats.get('n', 0)}，均值±标准差为 {stats.get('mean', 0.0):.2f}±{stats.get('std', 0.0):.2f}"
            + (f"（{ci_pct}% CI：{ci_lo:.2f}～{ci_hi:.2f}）" if ci_lo is not None and ci_hi is not None else "")
            + f"，中位数（P25, P75）为 {stats.get('median', 0.0):.2f}（{stats.get('q1', 0.0):.2f}, {stats.get('q3', 0.0):.2f}）。"
        )
    elif method == "independent_t_test":
        lbl = "Welch 独立样本 t 检验" if "welch" in result.protocol_id else "独立样本 Student t 检验"
        ci_lo = stats.get("mean_diff_ci_lower")
        ci_hi = stats.get("mean_diff_ci_upper")
        ci_frag = (
            f"（{ci_pct}% CI：{ci_lo:.3f}～{ci_hi:.3f}）"
            if ci_lo is not None and ci_hi is not None
            else ""
        )
        results_section = (
            f"{lbl}结果显示（{alt_desc}）：均数差={stats.get('mean_difference', 0.0):.3f}{ci_frag}，"
            f"t={stats.get('t', 0.0):.3f}（df={stats.get('df', 0.0):.1f}），{_p_phrase(_primary_p(), alpha)}，"
            f"效应量 Cohen's d={eff.get('cohens_d', 0.0):.3f}。"
        )
    elif method == "paired_t_test":
        ci_lo = stats.get("mean_diff_ci_lower")
        ci_hi = stats.get("mean_diff_ci_upper")
        ci_frag = (
            f"（{ci_pct}% CI：{ci_lo:.3f}～{ci_hi:.3f}）"
            if ci_lo is not None and ci_hi is not None
            else ""
        )
        results_section = (
            f"配对样本 t 检验结果显示（n={stats.get('n_pairs', 0)} 对，{alt_desc}）："
            f"均数差={stats.get('mean_difference', 0.0):.3f}±{stats.get('sd_difference', 0.0):.3f}{ci_frag}，"
            f"t={stats.get('t', 0.0):.3f}（df={stats.get('df', 0.0):.1f}），{_p_phrase(_primary_p(), alpha)}，"
            f"效应量 Cohen's d={eff.get('cohens_d', 0.0):.3f}。"
        )
    elif method == "mann_whitney_u":
        results_section = (
            f"Mann-Whitney U 秩和检验结果显示（{alt_desc}）：U={stats.get('U', 0.0):.1f}，"
            f"{_p_phrase(_primary_p(), alpha)}，秩双列相关效应量 r={eff.get('rank_biserial', 0.0):.3f}。"
        )
    elif method == "one_way_anova":
        results_section = (
            f"单因素方差分析（n={stats.get('n_total', 0)}）结果显示：F={stats.get('F', 0.0):.3f}"
            f"（df={stats.get('df1', 0)}, {stats.get('df2', 0)}），{_p_phrase(pvals.get('overall'), alpha)}，"
            f"效应量 η²={eff.get('eta_squared', 0.0):.3f}。"
        )
    elif method == "two_way_anova":
        results_section = (
            f"双因素方差分析（Type III SS，n={stats.get('n', 0)}）："
            f"{meta.get('factor1', '因子1')} F={stats.get('F_factor1', 0.0):.3f}（{_p_phrase(pvals.get('factor1'), alpha)}）；"
            f"{meta.get('factor2', '因子2')} F={stats.get('F_factor2', 0.0):.3f}（{_p_phrase(pvals.get('factor2'), alpha)}）；"
            f"交互效应 F={stats.get('F_interaction', 0.0):.3f}（{_p_phrase(pvals.get('interaction'), alpha)}）。"
        )
    elif method == "kruskal_wallis":
        results_section = (
            f"Kruskal-Wallis H 检验（n={stats.get('n_total', 0)}）结果显示：H={stats.get('H', 0.0):.3f}"
            f"（df={stats.get('df', 0)}），{_p_phrase(pvals.get('overall'), alpha)}，"
            f"效应量 ε²={eff.get('epsilon_squared', 0.0):.3f}。"
        )
    else:
        first_p = next((v for v in pvals.values() if isinstance(v, (int, float))), None)
        results_section = f"已按协议 {result.protocol_id} 完成分析，{_p_phrase(first_p, alpha)}。"

    if cross_engine_summary:
        if cross_engine_summary.get("supported") is False:
            results_section += " [引擎校验状态：单引擎汇总（口径/结构已核）；单指标检验可切换至组间比较或列联表协议执行 R 双引擎验证。]"
        elif cross_engine_summary.get("fallback_to_python"):
            results_section += f" [引擎校验状态：{cross_engine_summary.get('message', 'R 执行失败，已回退 Python 单引擎')}。]"
        elif cross_engine_summary.get("passed"):
            results_section += (
                f" [双引擎交叉验证：Python 与 R 一致性检验通过，"
                f"共比对 {cross_engine_summary.get('total_comparisons', 0)} 项数值指标。]"
            )
        else:
            results_section += " [双引擎交叉验证：请查看审计报告核实差异项或本地 R 环境状态。]"

    full_text = f"【统计学方法】{methods_section}\n\n【结果】{results_section}"
    return {
        "methods_section": methods_section,
        "results_section": results_section,
        "decision_note": decision_note,
        "full_text": full_text,
    }
