"""Python implementation of the V1 statistical execution engine."""

from __future__ import annotations

import platform
from collections.abc import Mapping, Sequence
from dataclasses import replace as _dc_replace
from typing import Any

import numpy as np
import pandas as pd
import scipy
import scikit_posthocs as sp
import statsmodels.api as sm
from scipy import stats
from statsmodels.formula.api import ols
from statsmodels.stats.anova import anova_lm
from statsmodels.stats.multicomp import pairwise_tukeyhsd

from ..protocols.registry import ProtocolRegistry
from ..protocols.schema import Protocol, StatisticalMethod
from .models import (
    AnalysisRequest,
    AnalysisResult,
    AssumptionCheck,
    DecisionStep,
    EngineInfo,
)


class EngineError(Exception):
    """Base error for the execution engine."""


class InvalidAnalysisInputError(EngineError, ValueError):
    """Raised when an analysis request cannot be executed."""


class UnsupportedProtocolError(EngineError, ValueError):
    """Raised when a protocol method has no Python implementation."""


def python_engine_info() -> EngineInfo:
    libraries = {
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scipy": scipy.__version__,
        "statsmodels": sm.__version__,
        "scikit_posthocs": sp.__version__,
    }
    return EngineInfo(
        name="python",
        version=platform.python_version(),
        libraries=libraries,
    )


class PythonEngine:
    """Protocol-bound Python execution engine."""

    def run(
        self,
        request: AnalysisRequest,
        registry: ProtocolRegistry | None = None,
    ) -> AnalysisResult:
        return run_analysis(request, registry=registry)


def run_analysis(
    request: AnalysisRequest,
    registry: ProtocolRegistry | None = None,
) -> AnalysisResult:
    if registry is None:
        default_reg = ProtocolRegistry.load_default()
        if request.protocol_id in default_reg:
            registry = default_reg
        else:
            registry = ProtocolRegistry.load_clinical()
    protocol = registry.get(request.protocol_id)

    alpha = request.alpha if request.alpha is not None else protocol.alpha
    warnings: list[str] = []
    if request.alpha is not None and request.alpha != protocol.alpha:
        warnings.append(
            f"alpha overridden from {protocol.alpha} to {request.alpha}"
        )

    handlers: dict[StatisticalMethod, Any] = {
        StatisticalMethod.DESCRIPTIVE: _run_descriptive,
        StatisticalMethod.INDEPENDENT_T_TEST: _run_independent_t_test,
        StatisticalMethod.PAIRED_T_TEST: _run_paired_t_test,
        StatisticalMethod.ONE_WAY_ANOVA: _run_one_way_anova,
        StatisticalMethod.TWO_WAY_ANOVA: _run_two_way_anova,
        StatisticalMethod.MANN_WHITNEY_U: _run_mann_whitney_u,
        StatisticalMethod.KRUSKAL_WALLIS: _run_kruskal_wallis,
        StatisticalMethod.PEARSON_CORRELATION: _run_pearson,
        StatisticalMethod.SPEARMAN_CORRELATION: _run_spearman,
        StatisticalMethod.LINEAR_REGRESSION: _run_linear_regression,
        StatisticalMethod.TABLE_ONE: _run_table_one,
        StatisticalMethod.AUTO_GROUP_COMPARISON: _run_auto_group_comparison,
        StatisticalMethod.CHI_SQUARE_FISHER: _run_chi_square_fisher,
        StatisticalMethod.AUTO_CORRELATION: _run_auto_correlation,
        StatisticalMethod.LOGISTIC_REGRESSION: _run_logistic_regression,
    }

    handler = handlers.get(protocol.method)
    if handler is None:
        raise UnsupportedProtocolError(
            f"No Python handler for method: {protocol.method.value}"
        )

    result = handler(request, protocol, alpha)
    result.warnings = warnings + result.warnings
    return result


def _prepare_columns(
    request: AnalysisRequest,
    columns: Sequence[str],
    numeric_columns: Sequence[str] | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    missing = [column for column in columns if column not in request.data.columns]
    if missing:
        raise InvalidAnalysisInputError(
            f"Missing required columns: {', '.join(missing)}"
        )

    work = request.data.copy()
    num_targets = numeric_columns if numeric_columns is not None else [request.outcome]
    for col in num_targets:
        if col and col in work.columns:
            work[col] = pd.to_numeric(work[col], errors="coerce")

    before = len(work)
    work = work.dropna(subset=columns)
    warnings: list[str] = []
    dropped = before - len(work)
    if dropped:
        warnings.append(f"complete_case removed {dropped} row(s)")
    return work, warnings


def _effective_ci_level(request: AnalysisRequest, alpha: float) -> float:
    if request.ci_level is not None:
        val = float(request.ci_level)
        if not (0.5 <= val < 1.0):
            raise InvalidAnalysisInputError(
                f"ci_level 必须在 [0.50, 1.0) 范围内，当前为 {val}"
            )
        return val
    return round(1.0 - float(alpha), 10)


def _normalize_alternative(raw: str | None) -> str:
    val = (raw or "two-sided").strip().lower().replace("_", "-")
    if val not in {"two-sided", "less", "greater"}:
        raise InvalidAnalysisInputError(
            f"不支持的检验方向 alternative='{raw}'，仅允许 two-sided / less / greater"
        )
    return val


def _resolve_reference(request: AnalysisRequest, col_name: str | None) -> str | None:
    if not col_name:
        return None
    if request.reference_levels and col_name in request.reference_levels:
        val = str(request.reference_levels[col_name]).strip()
        if val:
            return val
    if col_name == request.group and request.reference_label:
        val = str(request.reference_label).strip()
        if val:
            return val
    return None


def _order_two_groups(
    labels: list[str],
    ref_label: str | None,
    warnings: list[str] | None = None,
    col_name: str = "",
) -> list[str]:
    """Ensure unambiguous 2-group order [target, reference] when reference is given."""
    if len(labels) == 2 and ref_label is not None:
        if ref_label in labels:
            target = next(lbl for lbl in labels if lbl != ref_label)
            return [target, ref_label]
        if warnings is not None:
            warnings.append(
                f"指定的参照组「{ref_label}」不在变量「{col_name or '分组'}」取值 {labels} 中，已回退默认参照组「{labels[1]}」。"
            )
    return labels


def _p_value_dict(alternative: str, p_value: float) -> dict[str, float]:
    key = "two_sided" if alternative == "two-sided" else "one_sided"
    return {key: float(p_value)}


def _encode_predictors_with_overrides(
    work: pd.DataFrame,
    predictors: Sequence[str],
    scale_overrides: Mapping[str, str],
    reference_levels: Mapping[str, str],
    warnings: list[str],
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Encode numeric & categorical predictors identically across Python and R."""
    design_cols: dict[str, pd.Series] = {}
    predictor_refs: dict[str, str] = {}
    for pred in predictors:
        s = work[pred]
        override = str(scale_overrides.get(pred, "")).strip().lower()
        force_cat = override in {"nominal", "ordinal"}
        force_cont = override == "continuous"

        is_cat = False
        if force_cat:
            is_cat = True
        elif force_cont:
            is_cat = False
        elif pd.api.types.is_bool_dtype(s) or pd.api.types.is_numeric_dtype(s):
            is_cat = False
        else:
            is_cat = True

        if not is_cat:
            if pd.api.types.is_bool_dtype(s):
                design_cols[pred] = s.astype(float)
            else:
                design_cols[pred] = pd.to_numeric(s, errors="coerce").astype(float)
        else:
            levels = sorted({str(v) for v in pd.unique(s.dropna())})
            if len(levels) < 2:
                warnings.append(f"分类自变量「{pred}」仅含 1 个水平，已自动忽略。")
                continue
            ref_req = reference_levels.get(pred)
            if ref_req is not None and str(ref_req) in levels:
                ref_lvl = str(ref_req)
            else:
                ref_lvl = levels[0]
                if ref_req is not None and str(ref_req).strip():
                    warnings.append(
                        f"协变量「{pred}」指定的参照水平「{ref_req}」不在实际取值 {levels} 中，已回退默认参照水平「{ref_lvl}」。"
                    )
            predictor_refs[pred] = ref_lvl
            for lvl in levels:
                if lvl == ref_lvl:
                    continue
                design_cols[f"{pred}_{lvl}"] = (s.astype(str) == lvl).astype(float)

    return pd.DataFrame(design_cols, index=work.index), predictor_refs


def _group_values(
    work: pd.DataFrame,
    group: str,
    outcome: str,
    min_groups: int = 2,
    ref_label: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, np.ndarray]:
    if group is None:
        raise InvalidAnalysisInputError("This protocol requires a group column")
    labels = sorted({str(value) for value in pd.unique(work[group])})
    labels = _order_two_groups(labels, ref_label, warnings=warnings, col_name=group)
    if len(labels) < min_groups:
        raise InvalidAnalysisInputError(
            f"Expected at least {min_groups} groups, found {len(labels)}"
        )
    groups: dict[str, np.ndarray] = {}
    for label in labels:
        mask = work[group].astype(str) == label
        values = work.loc[mask, outcome].to_numpy(dtype=float)
        if len(values) < 2:
            raise InvalidAnalysisInputError(
                f"Group '{label}' needs at least 2 observations"
            )
        groups[label] = values
    return groups


def _paired_wide(
    work: pd.DataFrame, request: AnalysisRequest
) -> pd.DataFrame:
    if request.group is None or request.paired_by is None:
        raise InvalidAnalysisInputError(
            "Paired analysis requires both group and paired_by columns"
        )
    dups = work.duplicated(subset=[request.paired_by, request.group], keep=False)
    if dups.any():
        raise InvalidAnalysisInputError(
            f"配对变量「{request.paired_by}」在同一分组「{request.group}」下存在重复记录，无法执行配对检验，请先清洗重复行。"
        )
    pivot = work.pivot_table(
        index=request.paired_by,
        columns=request.group,
        values=request.outcome,
        aggfunc="first",
    )
    pivot.columns = [str(column) for column in pivot.columns]
    pivot = pivot.dropna()
    if pivot.shape[1] != 2:
        raise InvalidAnalysisInputError(
            f"Paired analysis requires exactly 2 groups, found {pivot.shape[1]}"
        )
    if len(pivot) < 2:
        raise InvalidAnalysisInputError(
            "Paired analysis requires at least 2 complete pairs"
        )
    return pivot


def _anderson_darling_normality(values: np.ndarray) -> tuple[float, float]:
    """Anderson-Darling normality test with Stephens (1986) p-value.

    Used automatically when n > 5000 so neither Python nor R calls
    shapiro.test() beyond its valid sample-size limit. Matches R implementation
    to < 1e-12.
    """
    arr = np.sort(np.asarray(values, dtype=float))
    n = len(arr)
    mean = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1))
    if sd == 0.0:
        return float("inf"), 0.0
    z = (arr - mean) / sd
    p = np.clip(stats.norm.cdf(z), 1e-15, 1.0 - 1e-15)
    idx = np.arange(1, n + 1, dtype=float)
    a2 = float(-n - np.sum((2.0 * idx - 1.0) * (np.log(p) + np.log(1.0 - p[::-1]))) / n)
    aa = a2 * (1.0 + 0.75 / n + 2.25 / (n * n))
    if aa >= 0.6:
        p_val = np.exp(1.2937 - 5.709 * aa + 0.0186 * aa * aa)
    elif aa >= 0.34:
        p_val = np.exp(0.9177 - 4.279 * aa - 1.38 * aa * aa)
    elif aa >= 0.20:
        p_val = 1.0 - np.exp(-8.318 + 42.796 * aa - 59.938 * aa * aa)
    else:
        p_val = 1.0 - np.exp(-13.436 + 101.14 * aa - 223.73 * aa * aa)
    return a2, float(np.clip(p_val, 0.0, 1.0))


def _shapiro_checks(
    groups: Mapping[str, Sequence[float]], alpha: float
) -> list[AssumptionCheck]:
    checks: list[AssumptionCheck] = []
    for label, values in groups.items():
        arr = np.asarray(values, dtype=float)
        arr = arr[~np.isnan(arr)]
        if len(arr) < 3:
            checks.append(
                AssumptionCheck(
                    name=f"shapiro_wilk:{label}",
                    passed=None,
                    detail="n<3, test not computed",
                )
            )
            continue
        if np.allclose(arr, arr[0]):
            checks.append(
                AssumptionCheck(
                    name=f"shapiro_wilk:{label}",
                    passed=False,
                    detail="all values identical (zero variance)",
                )
            )
            continue
        if len(arr) > 5000:
            a2, p_value = _anderson_darling_normality(arr)
            checks.append(
                AssumptionCheck(
                    name=f"anderson_darling:{label}",
                    passed=bool(p_value >= alpha),
                    statistic=float(a2),
                    p_value=float(p_value),
                    detail="n>5000，已自动切换为 Anderson-Darling 正态性检验（避免 Shapiro-Wilk 大样本失真/崩溃）",
                )
            )
            continue
        statistic, p_value = stats.shapiro(arr)
        checks.append(
            AssumptionCheck(
                name=f"shapiro_wilk:{label}",
                passed=bool(p_value >= alpha),
                statistic=float(statistic),
                p_value=float(p_value),
            )
        )
    return checks


def _levene_check(
    groups: Mapping[str, Sequence[float]], alpha: float
) -> AssumptionCheck | None:
    if len(groups) < 2:
        return None
    if any(len(np.asarray(values, dtype=float)) < 3 for values in groups.values()):
        return AssumptionCheck(
            name="levene_equal_variance",
            passed=None,
            detail="requires at least 3 observations per group, test not computed",
        )
    statistic, p_value = stats.levene(
        *[np.asarray(values, dtype=float) for values in groups.values()],
        center="median",
    )
    return AssumptionCheck(
        name="levene_equal_variance",
        passed=bool(p_value >= alpha),
        statistic=float(statistic),
        p_value=float(p_value),
    )


def _assumption_warnings(
    checks: Sequence[AssumptionCheck], warnings: list[str]
) -> None:
    for check in checks:
        if check.passed is False:
            p_text = (
                f"p={check.p_value:.6g}" if check.p_value is not None else "n/a"
            )
            warnings.append(
                f"Assumption check '{check.name}' may be violated ({p_text})"
            )


def _build_result(
    protocol: Protocol,
    statistics: dict[str, Any],
    p_values: dict[str, Any],
    effect_size: dict[str, float],
    assumptions: Sequence[AssumptionCheck],
    warnings: Sequence[str],
    parameters: dict[str, Any],
    metadata: dict[str, Any],
    decision_trace: Sequence[DecisionStep] = (),
) -> AnalysisResult:
    return AnalysisResult(
        protocol_id=protocol.id,
        method=protocol.method.value,
        engine=python_engine_info(),
        statistics=statistics,
        p_values=p_values,
        effect_size=effect_size,
        assumptions=list(assumptions),
        decision_trace=list(decision_trace),
        warnings=list(warnings),
        parameters=parameters,
        metadata=metadata,
    )


def _run_descriptive(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    ci_level = _effective_ci_level(request, alpha)
    ci_alpha = 1.0 - ci_level
    work, warnings = _prepare_columns(request, [request.outcome])
    values = work[request.outcome].to_numpy(dtype=float)
    n = len(values)
    if n == 0:
        raise InvalidAnalysisInputError("Descriptive analysis needs at least 1 value")

    mean = float(np.mean(values))
    median = float(np.median(values))
    q1, q3 = np.percentile(values, [25, 75])
    statistics: dict[str, Any] = {
        "n": n,
        "mean": mean,
        "median": median,
        "std": float(np.std(values, ddof=1)),
        "q1": float(q1),
        "q3": float(q3),
        "min": float(np.min(values)),
        "max": float(np.max(values)),
    }
    if n >= 2:
        sem = stats.sem(values)
        t_crit = stats.t.ppf(1 - ci_alpha / 2, df=n - 1)
        ci_lo = float(mean - t_crit * sem)
        ci_hi = float(mean + t_crit * sem)
        statistics["sem"] = float(sem)
        statistics["ci95_lower"] = ci_lo
        statistics["ci95_upper"] = ci_hi
        statistics["ci_lower"] = ci_lo
        statistics["ci_upper"] = ci_hi
    else:
        warnings.append("Descriptive analysis with n=1 cannot compute SEM/CI")

    return _build_result(
        protocol=protocol,
        statistics=statistics,
        p_values={},
        effect_size={},
        assumptions=[],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "missing_policy": "complete_case",
        },
        metadata={"variable": request.outcome},
    )


def _run_independent_t_test(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    ref_label = _resolve_reference(request, request.group)
    work, warnings = _prepare_columns(request, [request.outcome, request.group])
    groups = _group_values(
        work, request.group, request.outcome, ref_label=ref_label, warnings=warnings
    )
    if len(groups) != 2:
        raise InvalidAnalysisInputError(
            "Independent t-test requires exactly 2 groups"
        )

    labels = list(groups)
    a, b = groups[labels[0]], groups[labels[1]]
    equal_var = protocol.assumptions.variance.value == "equal_variance"
    t_stat, p_value = stats.ttest_ind(a, b, equal_var=equal_var, alternative=alt)

    n1, n2 = len(a), len(b)
    mean1, mean2 = float(np.mean(a)), float(np.mean(b))
    sd1, sd2 = float(np.std(a, ddof=1)), float(np.std(b, ddof=1))

    if equal_var:
        df = n1 + n2 - 2
        pooled_sd = np.sqrt(
            ((n1 - 1) * sd1**2 + (n2 - 1) * sd2**2) / df
        )
        se_diff = float(pooled_sd * np.sqrt(1.0 / n1 + 1.0 / n2))
        cohens_d = (mean1 - mean2) / pooled_sd
    else:
        variance_numer = sd1**2 / n1 + sd2**2 / n2
        df = (
            variance_numer**2
            / ((sd1**2 / n1) ** 2 / (n1 - 1) + (sd2**2 / n2) ** 2 / (n2 - 1))
        )
        se_diff = float(np.sqrt(variance_numer))
        cohens_d = (mean1 - mean2) / np.sqrt((sd1**2 + sd2**2) / 2)

    mean_diff = float(mean1 - mean2)
    t_crit = float(stats.t.ppf(0.5 + ci_level / 2.0, df))
    mean_diff_ci_lower = float(mean_diff - t_crit * se_diff)
    mean_diff_ci_upper = float(mean_diff + t_crit * se_diff)

    assumptions = _shapiro_checks(
        {f"group:{labels[0]}": a, f"group:{labels[1]}": b}, alpha
    )
    if equal_var:
        levene = _levene_check(
            {f"group:{labels[0]}": a, f"group:{labels[1]}": b}, alpha
        )
        if levene is not None:
            assumptions.append(levene)
    _assumption_warnings(assumptions, warnings)

    return _build_result(
        protocol=protocol,
        statistics={
            "t": float(t_stat),
            "df": float(df),
            "mean_difference": mean_diff,
            "mean_diff_ci_lower": mean_diff_ci_lower,
            "mean_diff_ci_upper": mean_diff_ci_upper,
            "mean_group1": mean1,
            "mean_group2": mean2,
            "sd_group1": sd1,
            "sd_group2": sd2,
            "n_group1": n1,
            "n_group2": n2,
        },
        p_values=_p_value_dict(alt, float(p_value)),
        effect_size={"cohens_d": float(cohens_d)},
        assumptions=assumptions,
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
        },
        metadata={
            "groups": labels,
            "target_group": labels[0],
            "reference_group": labels[1],
            "outcome": request.outcome,
            "group_column": request.group,
        },
    )


def _run_paired_t_test(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    ref_label = _resolve_reference(request, request.group)
    work, warnings = _prepare_columns(
        request, [request.outcome, request.group, request.paired_by]
    )
    pivot = _paired_wide(work, request)
    labels = _order_two_groups(list(pivot.columns), ref_label, warnings=warnings, col_name=request.group)
    a = pivot[labels[0]].to_numpy(dtype=float)
    b = pivot[labels[1]].to_numpy(dtype=float)
    t_stat, p_value = stats.ttest_rel(a, b, alternative=alt)
    differences = a - b
    mean_diff = float(np.mean(differences))
    sd_diff = float(np.std(differences, ddof=1))
    se_diff = float(sd_diff / np.sqrt(len(differences)))
    t_crit = float(stats.t.ppf(0.5 + ci_level / 2.0, len(differences) - 1))
    mean_diff_ci_lower = float(mean_diff - t_crit * se_diff)
    mean_diff_ci_upper = float(mean_diff + t_crit * se_diff)
    cohens_d = float(mean_diff / sd_diff)

    assumptions = _shapiro_checks({"paired_differences": differences}, alpha)
    _assumption_warnings(assumptions, warnings)

    return _build_result(
        protocol=protocol,
        statistics={
            "t": float(t_stat),
            "df": float(len(a) - 1),
            "mean_difference": mean_diff,
            "mean_diff_ci_lower": mean_diff_ci_lower,
            "mean_diff_ci_upper": mean_diff_ci_upper,
            "sd_difference": sd_diff,
            "n_pairs": int(len(a)),
        },
        p_values=_p_value_dict(alt, float(p_value)),
        effect_size={"cohens_d": cohens_d},
        assumptions=assumptions,
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
        },
        metadata={
            "groups": labels,
            "target_group": labels[0],
            "reference_group": labels[1],
            "outcome": request.outcome,
            "group_column": request.group,
        },
    )


def _run_one_way_anova(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    ci_level = _effective_ci_level(request, alpha)
    work, warnings = _prepare_columns(request, [request.outcome, request.group])
    groups = _group_values(work, request.group, request.outcome)
    arrays = list(groups.values())
    labels = list(groups)
    f_stat, p_value = stats.f_oneway(*arrays)

    n_total = sum(len(values) for values in arrays)
    grand_mean = float(np.mean(np.concatenate(arrays)))
    ss_between = float(
        sum(len(values) * (float(np.mean(values)) - grand_mean) ** 2 for values in arrays)
    )
    ss_total = float(
        sum(((values - grand_mean) ** 2).sum() for values in arrays)
    )
    ss_within = ss_total - ss_between
    df1 = len(arrays) - 1
    df2 = n_total - len(arrays)
    eta_squared = ss_between / ss_total if ss_total > 0 else float("nan")

    all_values = np.concatenate(arrays)
    all_labels = np.concatenate(
        [np.repeat(label, len(values)) for label, values in zip(labels, arrays)]
    )
    tukey = pairwise_tukeyhsd(all_values, all_labels, alpha=1.0 - ci_level)
    unique = [str(value) for value in tukey.groupsunique]
    pair_labels = [
        (unique[i], unique[j])
        for i in range(len(unique))
        for j in range(i + 1, len(unique))
    ]
    pairwise: dict[str, Any] = {}
    for (g1, g2), diff, pair_p, (lo, hi) in zip(
        pair_labels, tukey.meandiffs, tukey.pvalues, tukey.confint
    ):
        pairwise[f"{g1}-{g2}"] = {
            "mean_difference": float(diff),
            "p_value": float(pair_p),
            "ci_lower": float(lo),
            "ci_upper": float(hi),
        }

    assumptions = _shapiro_checks(
        {f"group:{label}": values for label, values in groups.items()}, alpha
    )
    levene = _levene_check(groups, alpha)
    if levene is not None:
        assumptions.append(levene)
    _assumption_warnings(assumptions, warnings)

    return _build_result(
        protocol=protocol,
        statistics={
            "F": float(f_stat),
            "df1": df1,
            "df2": df2,
            "n_total": n_total,
            "ss_between": ss_between,
            "ss_within": ss_within,
            "ss_total": ss_total,
            "ms_between": ss_between / df1,
            "ms_within": ss_within / df2,
        },
        p_values={"overall": float(p_value), "pairwise": pairwise},
        effect_size={"eta_squared": eta_squared},
        assumptions=assumptions,
        warnings=warnings,
        parameters={"alpha": alpha, "ci_level": ci_level, "missing_policy": "complete_case"},
        metadata={"groups": labels},
    )


def _run_two_way_anova(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    if request.factor2 is None:
        raise InvalidAnalysisInputError("Two-way ANOVA requires factor2")
    work, warnings = _prepare_columns(
        request, [request.outcome, request.group, request.factor2]
    )
    df = work.copy()
    df["_outcome"] = df[request.outcome].astype(float)
    df["_factor1"] = df[request.group].astype(str)
    df["_factor2"] = df[request.factor2].astype(str)

    cell_counts = df.groupby(["_factor1", "_factor2"], observed=True).size()
    if cell_counts.nunique() > 1:
        warnings.append(
            "Unbalanced design detected; Type III sums of squares are reported"
        )
    if len(df) < 4:
        raise InvalidAnalysisInputError(
            "Two-way ANOVA needs at least 4 complete observations"
        )

    model = ols(
        "_outcome ~ C(_factor1, Sum) * C(_factor2, Sum)", data=df
    ).fit()
    anova = anova_lm(model, typ=3)
    residual_ss = float(anova.loc["Residual", "sum_sq"])
    term_map = {
        "C(_factor1, Sum)": "factor1",
        "C(_factor2, Sum)": "factor2",
        "C(_factor1, Sum):C(_factor2, Sum)": "interaction",
    }

    statistics: dict[str, Any] = {
        "n": int(len(df)),
        "residual_df": int(anova.loc["Residual", "df"]),
        "residual_ss": residual_ss,
    }
    p_values: dict[str, Any] = {}
    effect_size: dict[str, float] = {}
    for term, label in term_map.items():
        row = anova.loc[term]
        ss = float(row["sum_sq"])
        statistics[f"F_{label}"] = float(row["F"])
        statistics[f"df_{label}"] = int(row["df"])
        statistics[f"ss_{label}"] = ss
        p_values[label] = float(row["PR(>F)"])
        effect_size[f"partial_eta_squared_{label}"] = ss / (ss + residual_ss)

    residuals = model.resid.to_numpy(dtype=float)
    assumptions = _shapiro_checks({"residuals": residuals}, alpha)
    interaction = df["_factor1"] + "_" + df["_factor2"]
    levene_groups = {
        label: df.loc[interaction == label, "_outcome"].to_numpy(dtype=float)
        for label in sorted(pd.unique(interaction))
    }
    levene = _levene_check(levene_groups, alpha)
    if levene is not None:
        assumptions.append(levene)
    _assumption_warnings(assumptions, warnings)

    return _build_result(
        protocol=protocol,
        statistics=statistics,
        p_values=p_values,
        effect_size=effect_size,
        assumptions=assumptions,
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "missing_policy": "complete_case",
            "type_iii_ss": True,
        },
        metadata={"factor1": request.group, "factor2": request.factor2},
    )


def _run_mann_whitney_u(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    ref_label = _resolve_reference(request, request.group)
    enc_df, ord_orders = _apply_ordinal_encoding(request, [request.outcome])
    enc_req = _dc_replace(request, data=enc_df) if ord_orders else request
    work, warnings = _prepare_columns(enc_req, [request.outcome, request.group])
    groups = _group_values(
        work, request.group, request.outcome, ref_label=ref_label, warnings=warnings
    )
    if len(groups) != 2:
        raise InvalidAnalysisInputError(
            "Mann-Whitney U requires exactly 2 groups"
        )

    labels = list(groups)
    a, b = groups[labels[0]], groups[labels[1]]
    n1, n2 = len(a), len(b)
    if len(np.unique(np.concatenate([a, b]))) == 1:
        u_stat = float(n1 * n2 / 2.0)
        p_value = 1.0
        warnings.append("两组观测值完全相同（无变异），不存在组间差异，P 值按 1.000 处理。")
    else:
        u_stat, p_value = stats.mannwhitneyu(
            a, b, alternative=alt, method="auto"
        )
    rank_biserial = 1 - (2 * u_stat) / (n1 * n2)

    return _build_result(
        protocol=protocol,
        statistics={
            "U": float(u_stat),
            "n_group1": n1,
            "n_group2": n2,
        },
        p_values=_p_value_dict(alt, float(p_value)),
        effect_size={"rank_biserial": float(rank_biserial)},
        assumptions=[],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
        },
        metadata={
            "groups": labels,
            "target_group": labels[0],
            "reference_group": labels[1],
            "outcome": request.outcome,
            "group_column": request.group,
            **({"ordinal_level_orders": ord_orders} if ord_orders else {}),
        },
    )


def _run_kruskal_wallis(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    enc_df, ord_orders = _apply_ordinal_encoding(request, [request.outcome])
    enc_req = _dc_replace(request, data=enc_df) if ord_orders else request
    work, warnings = _prepare_columns(enc_req, [request.outcome, request.group])
    groups = _group_values(work, request.group, request.outcome)
    arrays = list(groups.values())
    labels = list(groups)
    h_stat, p_value = stats.kruskal(*arrays)
    n_total = sum(len(values) for values in arrays)
    epsilon_squared = h_stat / (n_total - 1) if n_total > 1 else float("nan")

    frame = pd.DataFrame(
        {
            "value": np.concatenate(arrays),
            "group": np.concatenate(
                [np.repeat(label, len(values)) for label, values in zip(labels, arrays)]
            ),
        }
    )
    posthoc = sp.posthoc_dunn(
        frame,
        val_col="value",
        group_col="group",
        p_adjust="holm",
    )
    pairwise: dict[str, float] = {}
    for i, g1 in enumerate(posthoc.index):
        for g2 in posthoc.columns[i + 1 :]:
            pairwise[f"{g1}-{g2}"] = float(posthoc.loc[g1, g2])

    return _build_result(
        protocol=protocol,
        statistics={
            "H": float(h_stat),
            "df": len(arrays) - 1,
            "n_total": n_total,
        },
        p_values={"overall": float(p_value), "pairwise": pairwise},
        effect_size={"epsilon_squared": epsilon_squared},
        assumptions=[],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "missing_policy": "complete_case",
            "posthoc_adjustment": "holm",
        },
        metadata={"groups": labels},
    )


def _run_pearson(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    if len(request.predictors) != 1:
        raise InvalidAnalysisInputError(
            "Pearson correlation requires exactly one predictor variable"
        )
    x_name = request.predictors[0]
    work, warnings = _prepare_columns(
        request, [request.outcome, x_name], numeric_columns=[request.outcome, x_name]
    )
    x = work[x_name].to_numpy(dtype=float)
    y = work[request.outcome].to_numpy(dtype=float)
    r, p_value = stats.pearsonr(x, y, alternative=alt)
    n_obs = int(len(x))
    stats_out: dict[str, Any] = {"r": float(r), "n": n_obs}
    if n_obs > 3 and abs(float(r)) < 1.0 - 1e-12:
        z_val = float(np.arctanh(float(r)))
        se_z = float(1.0 / np.sqrt(n_obs - 3))
        z_crit = float(stats.norm.ppf(0.5 + ci_level / 2.0))
        stats_out["r_ci_lower"] = float(np.tanh(z_val - z_crit * se_z))
        stats_out["r_ci_upper"] = float(np.tanh(z_val + z_crit * se_z))

    return _build_result(
        protocol=protocol,
        statistics=stats_out,
        p_values=_p_value_dict(alt, float(p_value)),
        effect_size={"pearson_r": float(r)},
        assumptions=[],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
        },
        metadata={"x": x_name, "y": request.outcome},
    )


def _run_spearman(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    if len(request.predictors) != 1:
        raise InvalidAnalysisInputError(
            "Spearman correlation requires exactly one predictor variable"
        )
    x_name = request.predictors[0]
    enc_df, ord_orders = _apply_ordinal_encoding(request, [request.outcome, x_name])
    enc_req = _dc_replace(request, data=enc_df) if ord_orders else request
    work, warnings = _prepare_columns(
        enc_req, [request.outcome, x_name], numeric_columns=[request.outcome, x_name]
    )
    x = work[x_name].to_numpy(dtype=float)
    y = work[request.outcome].to_numpy(dtype=float)
    rho, p_value = stats.spearmanr(x, y, alternative=alt)

    return _build_result(
        protocol=protocol,
        statistics={"rho": float(rho), "n": int(len(x))},
        p_values=_p_value_dict(alt, float(p_value)),
        effect_size={"spearman_rho": float(rho)},
        assumptions=[],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
        },
        metadata={
            "x": x_name,
            "y": request.outcome,
            **({"ordinal_level_orders": ord_orders} if ord_orders else {}),
        },
    )


def _compute_vif(x_df: pd.DataFrame) -> tuple[dict[str, float] | None, float | None, bool]:
    """Compute variance inflation factors (VIF) from correlation matrix diagonal.

    Returns (vif_map, max_vif, singular). Returns (None, None, False) when <2 columns.
    """
    if x_df.shape[1] < 2:
        return None, None, False
    mat = x_df.to_numpy(dtype=float)
    stds = mat.std(axis=0, ddof=1)
    if np.any(stds <= 0) or not np.all(np.isfinite(mat)):
        return None, None, True
    corr = np.corrcoef(mat, rowvar=False)
    if not np.all(np.isfinite(corr)):
        return None, None, True
    try:
        if np.linalg.cond(corr) > 1e12:
            return None, None, True
        inv_corr = np.linalg.inv(corr)
    except np.linalg.LinAlgError:
        return None, None, True
    diag = np.diag(inv_corr)
    if not np.all(np.isfinite(diag)) or np.any(diag <= 0):
        return None, None, True
    vif_map = {str(col): float(val) for col, val in zip(x_df.columns, diag)}
    return vif_map, float(np.max(diag)), False


def _compute_binary_auc(y_true: np.ndarray, probs: np.ndarray) -> float | None:
    """Compute ROC-AUC (C-statistic) via exact average-rank Mann-Whitney U formula."""
    y = np.asarray(y_true, dtype=int)
    p = np.asarray(probs, dtype=float)
    n1 = int(np.sum(y == 1))
    n0 = int(np.sum(y == 0))
    if n1 == 0 or n0 == 0 or len(y) != len(p):
        return None
    ranks = stats.rankdata(p, method="average")
    u1 = float(np.sum(ranks[y == 1])) - n1 * (n1 + 1) / 2.0
    return float(u1 / (n1 * n0))


def _run_linear_regression(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    ci_level = _effective_ci_level(request, alpha)
    ci_alpha = 1.0 - ci_level
    if not request.predictors:
        raise InvalidAnalysisInputError(
            "Linear regression requires at least one predictor"
        )
    columns = [request.outcome, *request.predictors]
    work, warnings = _prepare_columns(request, columns)
    y = pd.to_numeric(work[request.outcome], errors="coerce")
    x_df, predictor_refs = _encode_predictors_with_overrides(
        work,
        request.predictors,
        request.scale_overrides,
        request.reference_levels,
        warnings,
    )
    if x_df.shape[1] == 0:
        raise InvalidAnalysisInputError("没有可用的有效自变量进行线性回归建模。")
    valid_mask = x_df.notna().all(axis=1) & y.notna()
    x_df = x_df.loc[valid_mask]
    y = y.loc[valid_mask]
    x = sm.add_constant(x_df, has_constant="add")
    model = sm.OLS(y, x).fit()

    ci_frame = model.conf_int(alpha=ci_alpha)
    coefficients: dict[str, Any] = {}
    for name in model.params.index:
        ci_lower, ci_upper = ci_frame.loc[name]
        coefficients[str(name)] = {
            "estimate": float(model.params[name]),
            "std_error": float(model.bse[name]),
            "t": float(model.tvalues[name]),
            "p_value": float(model.pvalues[name]),
            "ci_lower": float(ci_lower),
            "ci_upper": float(ci_upper),
        }

    residuals = model.resid.to_numpy(dtype=float)
    assumptions = _shapiro_checks({"residuals": residuals}, alpha)
    _assumption_warnings(assumptions, warnings)

    vif_map, max_vif, vif_singular = _compute_vif(x_df)
    extra_stats: dict[str, Any] = {}
    if vif_singular:
        warnings.append("检测到完全或近似完全多重共线性，无法稳定求逆计算 VIF。")
        assumptions.append(
            AssumptionCheck(
                name="multicollinearity_vif",
                passed=False,
                detail="自变量矩阵存在完全/近似完全共线性，无法稳定计算 VIF。",
            )
        )
    elif vif_map is not None and max_vif is not None:
        extra_stats["vif"] = vif_map
        extra_stats["max_vif"] = max_vif
        if max_vif >= 10.0:
            warnings.append(f"检测到严重多重共线性（最大 VIF={max_vif:.2f}≥10），建议移除冗余协变量。")
            assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=False,
                    detail=f"最大 VIF={max_vif:.2f}（≥10，提示严重多重共线性）",
                )
            )
        elif max_vif >= 5.0:
            warnings.append(f"检测到中度多重共线性（最大 VIF={max_vif:.2f}，介于 5～10）。")
            assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=True,
                    detail=f"最大 VIF={max_vif:.2f}（5～10，提示中度多重共线性）",
                )
            )
        else:
            assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=True,
                    detail=f"最大 VIF={max_vif:.2f}（<5，未见明显多重共线性）",
                )
            )

    return _build_result(
        protocol=protocol,
        statistics={
            "n": int(model.nobs),
            "k": int(model.df_model) + 1,
            "residual_df": int(model.df_resid),
            "r_squared": float(model.rsquared),
            "adjusted_r_squared": float(model.rsquared_adj),
            "f_statistic": float(model.fvalue),
            "residual_std_error": float(np.sqrt(model.mse_resid)),
            "coefficients": coefficients,
            **extra_stats,
        },
        p_values={
            "overall_f": float(model.f_pvalue),
            "coefficients": {
                name: coefficients[name]["p_value"] for name in coefficients
            },
        },
        effect_size={"r_squared": float(model.rsquared)},
        assumptions=assumptions,
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "missing_policy": "complete_case",
            "include_intercept": True,
        },
        metadata={
            "outcome": request.outcome,
            "predictors": list(request.predictors),
            "encoded_predictors": list(x_df.columns),
            "predictor_references": predictor_refs,
        },
    )


# ---------------------------------------------------------------------------
# Clinical V1 Extended Statistical Handlers
# ---------------------------------------------------------------------------

_METHOD_LABELS_ZH: dict[str, str] = {
    "independent_t_test_student_v1": "独立样本 Student t 检验",
    "independent_t_test_welch_v1": "Welch 独立样本 t 检验",
    "mann_whitney_u_v1": "Mann-Whitney U 秩和检验",
    "one_way_anova_tukey_v1": "单因素方差分析（ANOVA + Tukey HSD）",
    "kruskal_wallis_dunn_v1": "Kruskal-Wallis H 检验（+ Dunn 校正）",
    "pearson_correlation_v1": "Pearson 积矩相关分析",
    "spearman_correlation_v1": "Spearman 等级相关分析",
}


def _shapiro_check_safe(
    label: str, values: np.ndarray, alpha: float
) -> AssumptionCheck:
    arr = np.asarray(values, dtype=float)
    arr = arr[~np.isnan(arr)]
    if len(arr) < 3:
        return AssumptionCheck(
            name=f"shapiro_wilk:{label}",
            passed=None,
            detail="n<3, test not computed",
        )
    if np.allclose(arr, arr[0]):
        return AssumptionCheck(
            name=f"shapiro_wilk:{label}",
            passed=False,
            detail="all values identical (zero variance)",
        )
    if len(arr) > 5000:
        a2, p_val = _anderson_darling_normality(arr)
        return AssumptionCheck(
            name=f"anderson_darling:{label}",
            passed=bool(p_val >= alpha),
            statistic=float(a2),
            p_value=float(p_val),
            detail="n>5000，已自动切换为 Anderson-Darling 正态性检验（避免 Shapiro-Wilk 大样本失真/崩溃）",
        )
    stat, p_val = stats.shapiro(arr)
    return AssumptionCheck(
        name=f"shapiro_wilk:{label}",
        passed=bool(p_val >= alpha),
        statistic=float(stat),
        p_value=float(p_val),
    )


def _contingency_mc_pvalue(
    table: np.ndarray, observed_stat: float, n_sim: int = 10000, seed: int = 42
) -> float:
    """Monte Carlo Fisher-Freeman-Halton style p-value via Pearson chi2."""
    row_sums = table.sum(axis=1)
    col_sums = table.sum(axis=0)
    total = int(table.sum())
    if total == 0:
        return float("nan")
    expected = np.outer(row_sums, col_sums) / total
    rng = np.random.default_rng(seed)
    pool = np.repeat(np.arange(table.shape[1]), col_sums)
    exceed = 0
    for _ in range(n_sim):
        perm = rng.permutation(pool)
        sim = np.zeros_like(table, dtype=float)
        offset = 0
        for r_idx, r_cnt in enumerate(row_sums):
            segment = perm[offset : offset + r_cnt]
            offset += r_cnt
            counts = np.bincount(segment, minlength=table.shape[1])
            sim[r_idx] = counts
        with np.errstate(divide="ignore", invalid="ignore"):
            chi2_sim = float(np.nansum((sim - expected) ** 2 / expected))
        if chi2_sim >= observed_stat - 1e-12:
            exceed += 1
    return (exceed + 1) / (n_sim + 1)


def _evaluate_contingency(
    table: np.ndarray,
) -> dict[str, Any]:
    """Select Pearson χ², Yates corrected χ², Fisher exact, or MC exact test."""
    n_total = int(table.sum())
    n_rows, n_cols = table.shape
    if n_rows < 2 or n_cols < 2 or n_total == 0:
        raise InvalidAnalysisInputError("列联表至少需要 2 行 × 2 列且存在有效样本。")

    raw_chi2, raw_p, raw_dof, expected = stats.chi2_contingency(
        table, correction=False
    )
    min_expected = float(np.min(expected))
    pct_below_5 = float(np.mean(expected < 5.0) * 100.0)
    denom = n_total * (min(n_rows, n_cols) - 1)
    cramers_v = float(np.sqrt(raw_chi2 / denom)) if denom > 0 else float("nan")

    sample_or: float | None = None
    if n_rows == 2 and n_cols == 2:
        a, b = float(table[0, 0]), float(table[0, 1])
        c, d = float(table[1, 0]), float(table[1, 1])
        if b * c > 0:
            sample_or = float((a * d) / (b * c))

    notes: list[str] = []
    if n_rows == 2 and n_cols == 2:
        if n_total < 40 or min_expected < 1.0:
            _, fisher_p = stats.fisher_exact(table, alternative="two-sided")
            test_code = "fisher_exact"
            test_label = "Fisher 精确检验"
            stat_name = "Fisher"
            stat_value: float | None = None
            df_val: int | None = None
            p_value = float(fisher_p)
            reason = (
                f"2×2 四格表总例数 N={n_total}、最小理论频数 T_min={min_expected:.2f}"
                f"（满足 N<40 或 T_min<1），按规范自动切换为 Fisher 精确检验。"
            )
        elif min_expected < 5.0:
            yates_chi2, yates_p, yates_dof, _ = stats.chi2_contingency(
                table, correction=True
            )
            test_code = "chi2_yates"
            test_label = "连续性校正卡方检验（Yates）"
            stat_name = "chi2_yates"
            stat_value = float(yates_chi2)
            df_val = int(yates_dof)
            p_value = float(yates_p)
            reason = (
                f"2×2 四格表总例数 N={n_total}≥40 且最小理论频数 T_min={min_expected:.2f}"
                f"（1≤T_min<5），按规范自动采用 Yates 连续性校正 χ² 检验。"
            )
        else:
            test_code = "chi2_pearson"
            test_label = "Pearson 卡方检验"
            stat_name = "chi2"
            stat_value = float(raw_chi2)
            df_val = int(raw_dof)
            p_value = float(raw_p)
            reason = (
                f"2×2 四格表总例数 N={n_total}≥40 且最小理论频数 T_min={min_expected:.2f}≥5，"
                f"满足 Pearson χ² 检验条件。"
            )
    else:
        if min_expected < 1.0 or pct_below_5 > 20.0:
            mc_p = _contingency_mc_pvalue(table, float(raw_chi2), n_sim=10000)
            test_code = "fisher_mc"
            test_label = "Fisher-Freeman-Halton 精确检验（蒙特卡洛）"
            stat_name = "chi2"
            stat_value = float(raw_chi2)
            df_val = int(raw_dof)
            p_value = float(mc_p)
            reason = (
                f"{n_rows}×{n_cols} 列联表 T_min={min_expected:.2f}、"
                f"T<5 格子占比 {pct_below_5:.1f}%（存在 T<1 或 >20% 格子 T<5），"
                f"已自动补充蒙特卡洛精确概率检验（B=10000，固定种子 42）。"
            )
            notes.append("MC exact p-value computed with B=10000, seed=42")
        else:
            test_code = "chi2_pearson"
            test_label = "Pearson 卡方检验"
            stat_name = "chi2"
            stat_value = float(raw_chi2)
            df_val = int(raw_dof)
            p_value = float(raw_p)
            reason = (
                f"{n_rows}×{n_cols} 列联表 T_min={min_expected:.2f}≥1 且 "
                f"T<5 格子占比 {pct_below_5:.1f}%≤20%，满足 Pearson χ² 检验条件。"
            )

    return {
        "n_total": n_total,
        "n_rows": n_rows,
        "n_cols": n_cols,
        "test_code": test_code,
        "test_label": test_label,
        "stat_name": stat_name,
        "stat_value": stat_value,
        "df": df_val,
        "p_value": p_value,
        "chi2_pearson": float(raw_chi2),
        "p_pearson": float(raw_p),
        "cramers_v": cramers_v,
        "min_expected": min_expected,
        "pct_below_5": pct_below_5,
        "sample_or": sample_or,
        "reason": reason,
        "notes": notes,
    }


def _is_categorical_var(
    series: pd.Series, col_name: str, explicit_cats: set[str]
) -> bool:
    if col_name in explicit_cats:
        return True
    if pd.api.types.is_bool_dtype(series):
        return True
    if not pd.api.types.is_numeric_dtype(series):
        return True
    vals = pd.to_numeric(series, errors="coerce").dropna()
    if len(vals) == 0:
        return True
    if vals.nunique() <= 5 and np.allclose(vals.to_numpy(dtype=float), np.round(vals.to_numpy(dtype=float))):
        return True
    return False


_ORDINAL_VOCABS: tuple[list[str], ...] = (
    ["无", "极轻", "极轻度", "轻", "轻度", "中", "中度", "重", "重度", "极重", "极重度", "危重"],
    ["极低", "低", "低剂量", "低风险", "中", "中剂量", "中风险", "高", "高剂量", "高风险", "极高"],
    ["恶化", "无效", "差", "较差", "一般", "中", "中等", "有效", "良", "良好", "显效", "优", "优秀", "治愈", "痊愈"],
    ["文盲", "小学", "小学及以下", "初中", "初中及以下", "中专", "高中", "高中及中专", "高中/中专", "大专", "大专及以上", "本科", "本科及以上", "硕士", "研究生", "研究生及以上", "博士"],
)

_ROMAN_RANK_MAP = {
    "Ⅰ": 1, "Ⅱ": 2, "Ⅲ": 3, "Ⅳ": 4, "Ⅴ": 5, "Ⅵ": 6,
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6,
}


def _resolve_strict_ordinal_order(raw_levels: list[str]) -> list[str] | None:
    """Return medically ordered ordinal levels, or None if any token is unrecognized."""
    import re as _ord_re

    cleaned = [str(v).strip() for v in raw_levels]
    for vocab in _ORDINAL_VOCABS:
        rank_map = {token: idx for idx, token in enumerate(vocab)}
        if all(lbl in rank_map for lbl in cleaned):
            return [orig for _, orig in sorted(zip(cleaned, raw_levels), key=lambda x: rank_map[x[0]])]

    grade_pat = _ord_re.compile(r"^(?:第)?([0-9]+|[ⅠⅡⅢⅣⅤⅥ]|I{1,3}|IV|V|VI)(?:级|期|度|类|阶)?$", _ord_re.IGNORECASE)
    parsed: list[tuple[int, str]] = []
    all_grade = True
    for orig, lbl in zip(raw_levels, cleaned):
        m = grade_pat.match(lbl)
        if not m:
            all_grade = False
            break
        tok = m.group(1)
        if tok.isdigit():
            parsed.append((int(tok), orig))
        else:
            r_val = _ROMAN_RANK_MAP.get(tok.upper())
            if r_val is None:
                all_grade = False
                break
            parsed.append((r_val, orig))
    if all_grade and parsed:
        return [orig for _, orig in sorted(parsed, key=lambda x: (x[0], str(x[1])))]
    return None


def _apply_ordinal_encoding(
    request: AnalysisRequest, cols: Sequence[str]
) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    """Map text-labeled ordinal columns to numeric ranks strictly using medical vocabularies."""
    scale_ov = {str(k): str(v).strip().lower() for k, v in (request.scale_overrides or {}).items()}
    ord_cols = [c for c in cols if c in request.data.columns and scale_ov.get(c) == "ordinal"]
    if not ord_cols:
        return request.data, {}

    encoded = request.data.copy()
    ordinal_orders: dict[str, list[str]] = {}
    for col in ord_cols:
        series = encoded[col]
        non_na = series.dropna()
        if len(non_na) == 0:
            continue
        num_try = pd.to_numeric(non_na, errors="coerce")
        if num_try.notna().all():
            continue
        raw_levels = sorted({str(v).strip() for v in non_na})
        ordered = _resolve_strict_ordinal_order(raw_levels)
        if ordered is None:
            raise InvalidAnalysisInputError(
                f"有序分类变量「{col}」包含未识别的文本等级 {raw_levels}，无法自动赋秩。"
                "请将等级编码为数值（如 1/2/3）或使用标准医学等级词（如 轻/中/重、轻度/中度/重度、I/II/III 级）。"
            )
        rank_map = {lbl: float(idx) for idx, lbl in enumerate(ordered)}
        encoded[col] = series.map(
            lambda v: np.nan if pd.isna(v) else rank_map.get(str(v).strip(), np.nan)
        )
        ordinal_orders[col] = ordered
    return encoded, ordinal_orders


def _sort_ordinal_levels(raw_levels: list[str]) -> list[str]:
    """Sort ordinal levels using medical Chinese/Roman vocabularies before numeric/radix fallback."""
    strict = _resolve_strict_ordinal_order(raw_levels)
    if strict is not None:
        return strict

    def _ord_key(lbl: str):
        try:
            return (0, float(lbl), str(lbl))
        except (TypeError, ValueError):
            return (1, 0.0, str(lbl))

    return sorted(raw_levels, key=_ord_key)


def _run_table_one(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    if request.group is None:
        raise InvalidAnalysisInputError("Table 1 基线特征表需要指定分组变量（group）。")
    if request.group not in request.data.columns:
        raise InvalidAnalysisInputError(f"找不到分组列：{request.group}")

    work = request.data.copy()
    work = work.dropna(subset=[request.group])
    if len(work) == 0:
        raise InvalidAnalysisInputError("分组列全部为空，无法生成 Table 1。")

    work["_group_str"] = work[request.group].astype(str)
    group_labels = sorted(pd.unique(work["_group_str"]).tolist())
    ref_grp = _resolve_reference(request, request.group)
    warnings: list[str] = []
    group_labels = _order_two_groups(group_labels, ref_grp, warnings=warnings, col_name=request.group)
    if len(group_labels) < 2:
        raise InvalidAnalysisInputError(
            f"Table 1 至少需要 2 个有效分组，当前仅检测到 {len(group_labels)} 组。"
        )

    explicit_cats = set(request.categorical_vars)
    scale_overrides = {
        str(k): str(v).strip().lower()
        for k, v in (request.scale_overrides or {}).items()
    }
    if request.variables:
        target_vars = [v for v in request.variables if v != request.group]
        missing = [v for v in target_vars if v not in work.columns]
        if missing:
            raise InvalidAnalysisInputError(f"找不到指定的分析变量：{', '.join(missing)}")
    else:
        import re as _re
        _pii_pat = _re.compile(
            r"(姓名|name|电话|phone|手机|tel|mobile|身份证|id[_\s-]?card|病历号|住院号|"
            r"门诊号|patient[_\s-]?id|地址|address|邮箱|email|联系|contact)",
            _re.IGNORECASE,
        )
        target_vars = []
        for col in work.columns:
            if col in {request.group, "_group_str"}:
                continue
            if _pii_pat.search(str(col)):
                continue
            s = work[col]
            if not pd.api.types.is_numeric_dtype(s) and s.nunique(dropna=True) > max(10, int(0.8 * len(work))):
                continue
            target_vars.append(str(col))

    if not target_vars:
        raise InvalidAnalysisInputError("未找到可用于 Table 1 汇总的临床变量。")

    group_counts = {
        lbl: int((work["_group_str"] == lbl).sum()) for lbl in group_labels
    }
    rows_out: list[dict[str, Any]] = []
    assumptions: list[AssumptionCheck] = []

    for var in target_vars:
        series = work[var]
        missing_count = int(series.isna().sum())
        override = scale_overrides.get(var, "")
        if override == "continuous":
            is_cat = False
            is_ordinal = False
        elif override == "ordinal":
            is_cat = True
            is_ordinal = True
        elif override == "nominal":
            is_cat = True
            is_ordinal = False
        else:
            is_cat = _is_categorical_var(series, var, explicit_cats)
            is_ordinal = False

        if not is_cat:
            num_series = pd.to_numeric(series, errors="coerce")
            sub = pd.DataFrame({"val": num_series, "grp": work["_group_str"]}).dropna()
            if len(sub) < 2:
                warnings.append(f"变量「{var}」有效样本不足，已跳过。")
                continue
            grp_arrays = {
                lbl: sub.loc[sub["grp"] == lbl, "val"].to_numpy(dtype=float)
                for lbl in group_labels
            }
            valid_groups = {k: v for k, v in grp_arrays.items() if len(v) >= 2}
            shapiro_list = [
                _shapiro_check_safe(f"{var}:{lbl}", arr, alpha)
                for lbl, arr in grp_arrays.items()
            ]
            assumptions.extend(shapiro_list)
            all_normal = all(c.passed is True for c in shapiro_list)

            overall_vals = sub["val"].to_numpy(dtype=float)
            if all_normal:
                dist = "normal"
                ov_summary = f"{np.mean(overall_vals):.2f} ± {np.std(overall_vals, ddof=1):.2f}"
                grp_summaries = {
                    lbl: (
                        f"{np.mean(arr):.2f} ± {np.std(arr, ddof=1):.2f}"
                        if len(arr) >= 2
                        else (f"{arr[0]:.2f}" if len(arr) == 1 else "—")
                    )
                    for lbl, arr in grp_arrays.items()
                }
                if len(valid_groups) == 2:
                    lev = _levene_check(valid_groups, alpha)
                    eq_var = bool(lev and lev.passed is True)
                    a_arr, b_arr = list(valid_groups.values())
                    stat_val, p_val = stats.ttest_ind(a_arr, b_arr, equal_var=eq_var)
                    test_method = "Student t" if eq_var else "Welch t"
                    stat_name = "t"
                elif len(valid_groups) >= 3:
                    stat_val, p_val = stats.f_oneway(*valid_groups.values())
                    test_method = "One-way ANOVA"
                    stat_name = "F"
                else:
                    stat_val, p_val = float("nan"), float("nan")
                    test_method = "不足两组"
                    stat_name = "—"
            else:
                dist = "non_normal"
                q1, q3 = np.percentile(overall_vals, [25, 75])
                ov_summary = f"{np.median(overall_vals):.2f} ({q1:.2f}, {q3:.2f})"
                grp_summaries = {}
                for lbl, arr in grp_arrays.items():
                    if len(arr) == 0:
                        grp_summaries[lbl] = "—"
                    else:
                        gq1, gq3 = np.percentile(arr, [25, 75])
                        grp_summaries[lbl] = f"{np.median(arr):.2f} ({gq1:.2f}, {gq3:.2f})"
                if len(valid_groups) == 2:
                    a_arr, b_arr = list(valid_groups.values())
                    stat_val, p_val = stats.mannwhitneyu(
                        a_arr, b_arr, alternative="two-sided", method="auto"
                    )
                    test_method = "Mann-Whitney U"
                    stat_name = "U"
                elif len(valid_groups) >= 3:
                    stat_val, p_val = stats.kruskal(*valid_groups.values())
                    test_method = "Kruskal-Wallis H"
                    stat_name = "H"
                else:
                    stat_val, p_val = float("nan"), float("nan")
                    test_method = "不足两组"
                    stat_name = "—"

            rows_out.append(
                {
                    "variable": var,
                    "level": "",
                    "var_type": "continuous",
                    "distribution": dist,
                    "summary_overall": ov_summary,
                    "group_summaries": grp_summaries,
                    "test_method": test_method,
                    "statistic_name": stat_name,
                    "statistic_value": float(stat_val) if not np.isnan(stat_val) else None,
                    "p_value": float(p_val) if not np.isnan(p_val) else None,
                    "missing_count": missing_count,
                }
            )
        else:
            sub = pd.DataFrame(
                {"val": series.astype(str), "grp": work["_group_str"]}
            )
            sub = sub[series.notna().values]
            if len(sub) == 0:
                continue
            ct = pd.crosstab(sub["val"], sub["grp"])
            for lbl in group_labels:
                if lbl not in ct.columns:
                    ct[lbl] = 0
            ct = ct[group_labels]
            raw_levels = ct.index.tolist()
            if is_ordinal:
                ordered_levels = _sort_ordinal_levels(raw_levels)
                ct = ct.reindex(ordered_levels)
                rank_map = {lvl: idx for idx, lvl in enumerate(ordered_levels)}
                sub_ord = sub.copy()
                sub_ord["_rank"] = sub_ord["val"].map(rank_map).astype(float)
                ord_groups = {
                    lbl: sub_ord.loc[sub_ord["grp"] == lbl, "_rank"].to_numpy(dtype=float)
                    for lbl in group_labels
                }
                valid_ord = {k: v for k, v in ord_groups.items() if len(v) >= 2}
                if len(valid_ord) == 2:
                    a_arr, b_arr = list(valid_ord.values())
                    stat_val, p_val = stats.mannwhitneyu(
                        a_arr, b_arr, alternative="two-sided", method="auto"
                    )
                    stat_val = float(stat_val)
                    p_val = float(p_val)
                    test_method = "等级资料 Mann-Whitney U 检验"
                    stat_name = "U"
                elif len(valid_ord) >= 3:
                    stat_val, p_val = stats.kruskal(*valid_ord.values())
                    stat_val = float(stat_val)
                    p_val = float(p_val)
                    test_method = "等级资料 Kruskal-Wallis H 检验"
                    stat_name = "H"
                else:
                    test_method = "不足两组"
                    stat_name = "—"
                    stat_val = None
                    p_val = None
                dist_tag = "ordinal"
            else:
                ct = ct.reindex(sorted(raw_levels))
                if ct.shape[0] >= 2 and ct.shape[1] >= 2:
                    eval_res = _evaluate_contingency(ct.to_numpy(dtype=int))
                    test_method = eval_res["test_label"]
                    stat_name = eval_res["stat_name"]
                    stat_val = eval_res["stat_value"]
                    p_val = eval_res["p_value"]
                else:
                    test_method = "单一类别"
                    stat_name = "—"
                    stat_val = None
                    p_val = None
                dist_tag = "categorical"

            total_valid = int(ct.to_numpy().sum())
            col_totals = ct.sum(axis=0).to_dict()
            rows_out.append(
                {
                    "variable": var,
                    "level": "__header__",
                    "var_type": "categorical",
                    "distribution": dist_tag,
                    "summary_overall": f"n={total_valid}",
                    "group_summaries": {lbl: f"n={int(col_totals[lbl])}" for lbl in group_labels},
                    "test_method": test_method,
                    "statistic_name": stat_name,
                    "statistic_value": stat_val,
                    "p_value": p_val,
                    "missing_count": missing_count,
                }
            )
            for lvl in ct.index:
                ov_cnt = int(ct.loc[lvl].sum())
                ov_pct = (ov_cnt / total_valid * 100.0) if total_valid else 0.0
                grp_sum = {
                    lbl: (
                        f"{int(ct.loc[lvl, lbl])} ({int(ct.loc[lvl, lbl]) / col_totals[lbl] * 100.0:.1f}%)"
                        if col_totals[lbl] > 0
                        else "0 (0.0%)"
                    )
                    for lbl in group_labels
                }
                rows_out.append(
                    {
                        "variable": var,
                        "level": str(lvl),
                        "var_type": "categorical_level",
                        "distribution": "categorical",
                        "summary_overall": f"{ov_cnt} ({ov_pct:.1f}%)",
                        "group_summaries": grp_sum,
                        "test_method": "",
                        "statistic_name": "",
                        "statistic_value": None,
                        "p_value": None,
                        "missing_count": 0,
                    }
                )

    return _build_result(
        protocol=protocol,
        statistics={
            "group_column": request.group,
            "groups": group_labels,
            "group_counts": group_counts,
            "total_n": int(len(work)),
            "rows": rows_out,
        },
        p_values={
            r["variable"]: r["p_value"]
            for r in rows_out
            if r["p_value"] is not None
        },
        effect_size={},
        assumptions=assumptions,
        decision_trace=[
            DecisionStep(
                stage="基线汇总",
                check_name="变量类型与正态性自动判别",
                passed=True,
                decision=(
                    f"已完成 {len(target_vars)} 个变量在 {len(group_labels)} 组间的自动汇总；"
                    "正态连续变量以 Mean±SD 表示，偏态变量以 M(P25,P75) 表示，分类变量以 n(%) 表示。"
                ),
            )
        ],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": _effective_ci_level(request, alpha),
            "missing_policy": "complete_case",
        },
        metadata={
            "group_column": request.group,
            "groups": group_labels,
            "variables": target_vars,
            "has_ordinal": any(r.get("distribution") == "ordinal" for r in rows_out),
            "scale_overrides": scale_overrides,
        },
    )


def _run_auto_group_comparison(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    ref_label = _resolve_reference(request, request.group)
    enc_df, ord_orders = _apply_ordinal_encoding(request, [request.outcome])
    enc_req = _dc_replace(request, data=enc_df) if ord_orders else request
    work, warnings = _prepare_columns(enc_req, [request.outcome, request.group])
    groups = _group_values(
        work, request.group, request.outcome, min_groups=2, ref_label=ref_label, warnings=warnings
    )
    labels = list(groups)
    n_groups = len(labels)
    effective_alt = alt
    if n_groups >= 3 and alt != "two-sided":
        warnings.append("多组检验（ANOVA / Kruskal-Wallis）不支持单侧方向，已按双侧/全模型执行。")
        effective_alt = "two-sided"

    group_descriptives: dict[str, dict[str, Any]] = {}
    for lbl, arr in groups.items():
        q1, q3 = np.percentile(arr, [25, 75])
        group_descriptives[lbl] = {
            "n": int(len(arr)),
            "mean": float(np.mean(arr)),
            "sd": float(np.std(arr, ddof=1)),
            "median": float(np.median(arr)),
            "q1": float(q1),
            "q3": float(q3),
        }

    outcome_scale = str((request.scale_overrides or {}).get(request.outcome, "")).strip().lower()
    if outcome_scale == "ordinal":
        all_normal = False
        equal_var = False
        assumptions = []
        ord_desc = (
            f"（等级次序：{' < '.join(ord_orders[request.outcome])}）"
            if request.outcome in ord_orders
            else ""
        )
        decision_trace = [
            DecisionStep(
                stage="步骤 1：测量尺度判定",
                check_name="scale_override_ordinal",
                passed=True,
                decision=f"变量「{request.outcome}」已指定为有序分类（等级资料）{ord_desc}，按医学统计学规范跳过正态性/方差齐性检验，直接采用非参数秩和检验。",
            )
        ]
        if n_groups == 2:
            selected_id = "mann_whitney_u_v1"
            branch_reason = f"结局变量「{request.outcome}」为有序分类（等级资料），两组比较强制选用非参数 Mann-Whitney U 秩和检验。"
        else:
            selected_id = "kruskal_wallis_dunn_v1"
            branch_reason = f"结局变量「{request.outcome}」为有序分类（等级资料），{n_groups} 组比较强制选用非参数 Kruskal-Wallis H 检验（+ Dunn 事后校正）。"
        decision_trace.append(
            DecisionStep(
                stage="步骤 2：方法自动分流",
                check_name="auto_branch_selector",
                passed=True,
                decision=f"→ 已选择【{_METHOD_LABELS_ZH[selected_id]}】：{branch_reason}",
            )
        )
    else:
        shapiro_list = [
            _shapiro_check_safe(f"group:{lbl}", arr, alpha)
            for lbl, arr in groups.items()
        ]
        decision_trace = []
        for chk in shapiro_list:
            grp_lbl = chk.name.split(":", 1)[1]
            if chk.passed is True:
                dec = f"组「{grp_lbl}」符合正态分布（P={chk.p_value:.4f}≥{alpha}）"
            elif chk.passed is False:
                p_str = f"P={chk.p_value:.4f}" if chk.p_value is not None else chk.detail
                dec = f"组「{grp_lbl}」偏离正态分布（{p_str}）"
            else:
                dec = f"组「{grp_lbl}」未完成正态检验（{chk.detail}），按保守原则视为非正态"
            decision_trace.append(
                DecisionStep(
                    stage="步骤 1：正态性检验",
                    check_name=chk.name,
                    statistic=chk.statistic,
                    p_value=chk.p_value,
                    passed=chk.passed,
                    decision=dec,
                )
            )

        levene = _levene_check(groups, alpha)
        assumptions = list(shapiro_list)
        if levene is not None:
            assumptions.append(levene)
            if levene.passed is True:
                lev_dec = f"方差齐性满足（Levene F={levene.statistic:.4f}, P={levene.p_value:.4f}≥{alpha}）"
            elif levene.passed is False:
                lev_dec = f"方差不齐（Levene F={levene.statistic:.4f}, P={levene.p_value:.4f}<{alpha}）"
            else:
                lev_dec = f"未完成方差齐性检验（{levene.detail}）"
            decision_trace.append(
                DecisionStep(
                    stage="步骤 2：方差齐性检验",
                    check_name="levene_equal_variance",
                    statistic=levene.statistic,
                    p_value=levene.p_value,
                    passed=levene.passed,
                    decision=lev_dec,
                )
            )

        all_normal = all(chk.passed is True for chk in shapiro_list)
        equal_var = bool(levene is not None and levene.passed is True)

        if n_groups == 2:
            if all_normal and equal_var:
                selected_id = "independent_t_test_student_v1"
                branch_reason = "两组均满足正态性且方差齐性，自动选用独立样本 Student t 检验。"
            elif all_normal and not equal_var:
                selected_id = "independent_t_test_welch_v1"
                branch_reason = "两组均满足正态性但方差不齐，自动切换为 Welch t 检验（校正自由度）。"
            else:
                selected_id = "mann_whitney_u_v1"
                branch_reason = "至少一组不满足正态分布假设，自动防呆切换为非参数 Mann-Whitney U 检验。"
        else:
            if all_normal and equal_var:
                selected_id = "one_way_anova_tukey_v1"
                branch_reason = f"{n_groups} 组均满足正态性且方差齐性，自动选用单因素方差分析（ANOVA + Tukey HSD 事后两两比较）。"
            elif all_normal and not equal_var:
                selected_id = "kruskal_wallis_dunn_v1"
                branch_reason = f"{n_groups} 组满足正态性但方差不齐，按稳健原则自动切换为 Kruskal-Wallis H 检验（+ Dunn 事后校正）。"
            else:
                selected_id = "kruskal_wallis_dunn_v1"
                branch_reason = f"至少一组不满足正态分布假设，自动防呆切换为非参数 Kruskal-Wallis H 检验（+ Dunn 事后校正）。"

        decision_trace.append(
            DecisionStep(
                stage="步骤 3：方法自动分流",
                check_name="auto_branch_selector",
                passed=True,
                decision=f"→ 已选择【{_METHOD_LABELS_ZH[selected_id]}】：{branch_reason}",
            )
        )

    sub_req = AnalysisRequest(
        protocol_id=selected_id,
        data=enc_df,
        outcome=request.outcome,
        group=request.group,
        alpha=alpha,
        ci_level=ci_level,
        alternative=effective_alt,  # type: ignore[arg-type]
        reference_label=request.reference_label,
        reference_levels=dict(request.reference_levels or {}),
        scale_overrides=dict(request.scale_overrides or {}),
    )
    sub_res = run_analysis(sub_req, registry=ProtocolRegistry.load_default())

    merged_stats = dict(sub_res.statistics)
    merged_stats["group_descriptives"] = group_descriptives

    meta_out: dict[str, Any] = {
        "groups": labels,
        "outcome": request.outcome,
        "group_column": request.group,
        "selected_protocol_id": selected_id,
        "selected_method": sub_res.method,
        "selected_method_label": _METHOD_LABELS_ZH[selected_id],
        "branch_reason": branch_reason,
        "all_normal": all_normal,
        "equal_variance": equal_var,
        **({"ordinal_level_orders": ord_orders} if ord_orders else {}),
    }
    if n_groups == 2:
        meta_out["target_group"] = labels[0]
        meta_out["reference_group"] = labels[1]

    return _build_result(
        protocol=protocol,
        statistics=merged_stats,
        p_values=sub_res.p_values,
        effect_size=sub_res.effect_size,
        assumptions=assumptions,
        decision_trace=decision_trace,
        warnings=warnings + [w for w in sub_res.warnings if w not in warnings],
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": effective_alt,
            "missing_policy": "complete_case",
            "auto_branch": True,
            "selected_protocol_id": selected_id,
        },
        metadata=meta_out,
    )


def _run_chi_square_fisher(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    if request.group is None:
        raise InvalidAnalysisInputError("卡方/Fisher 检验需要指定分组列（group）。")
    missing = [c for c in (request.group, request.outcome) if c not in request.data.columns]
    if missing:
        raise InvalidAnalysisInputError(f"找不到必需列：{', '.join(missing)}")

    work = request.data[[request.group, request.outcome]].copy()
    before = len(work)
    work = work.dropna()
    warnings: list[str] = []
    dropped = before - len(work)
    if dropped:
        warnings.append(f"complete_case removed {dropped} row(s)")
    if len(work) < 2:
        raise InvalidAnalysisInputError("有效样本不足，无法执行列联表检验。")

    row_series = work[request.group].astype(str)
    col_series = work[request.outcome].astype(str)
    ct = pd.crosstab(row_series, col_series)
    row_order = sorted(ct.index.tolist())
    col_order = sorted(ct.columns.tolist())
    ref_grp = _resolve_reference(request, request.group)
    row_order = _order_two_groups(row_order, ref_grp, warnings=warnings, col_name=request.group)
    if request.positive_label and str(request.positive_label) in col_order and len(col_order) == 2:
        other_col = next(c for c in col_order if c != str(request.positive_label))
        col_order = [str(request.positive_label), other_col]
    ct = ct.reindex(index=row_order, columns=col_order)
    table = ct.to_numpy(dtype=int)

    eval_res = _evaluate_contingency(table)
    warnings.extend(eval_res["notes"])

    row_totals = ct.sum(axis=1)
    contingency_rows = []
    for r_lbl in ct.index:
        r_total = int(row_totals[r_lbl])
        cells = {}
        for c_lbl in ct.columns:
            cnt = int(ct.loc[r_lbl, c_lbl])
            pct = (cnt / r_total * 100.0) if r_total > 0 else 0.0
            cells[str(c_lbl)] = {"count": cnt, "row_pct": round(pct, 2)}
        contingency_rows.append(
            {"row_label": str(r_lbl), "total": r_total, "cells": cells}
        )

    stats_payload: dict[str, Any] = {
        "n_total": eval_res["n_total"],
        "n_rows": eval_res["n_rows"],
        "n_cols": eval_res["n_cols"],
        "min_expected": eval_res["min_expected"],
        "pct_below_5": eval_res["pct_below_5"],
        "chi2_pearson": eval_res["chi2_pearson"],
        "cramers_v": eval_res["cramers_v"],
        "row_labels": [str(x) for x in ct.index],
        "col_labels": [str(x) for x in ct.columns],
        "contingency_rows": contingency_rows,
    }
    if eval_res["stat_value"] is not None:
        stats_payload["statistic"] = eval_res["stat_value"]
    if eval_res["df"] is not None:
        stats_payload["df"] = eval_res["df"]
    if eval_res["sample_or"] is not None:
        stats_payload["sample_odds_ratio"] = eval_res["sample_or"]

    return _build_result(
        protocol=protocol,
        statistics=stats_payload,
        p_values={"two_sided": eval_res["p_value"]},
        effect_size={"cramers_v": eval_res["cramers_v"]},
        assumptions=[
            AssumptionCheck(
                name="expected_cell_frequency",
                passed=bool(eval_res["min_expected"] >= 5.0 and eval_res["pct_below_5"] <= 20.0),
                statistic=eval_res["min_expected"],
                detail=f"min_expected={eval_res['min_expected']:.3f}, pct_below_5={eval_res['pct_below_5']:.1f}%",
            )
        ],
        decision_trace=[
            DecisionStep(
                stage="列联表理论频数核验",
                check_name="expected_cell_frequency",
                statistic=eval_res["min_expected"],
                passed=bool(eval_res["min_expected"] >= 5.0),
                decision=eval_res["reason"],
            )
        ],
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "missing_policy": "complete_case",
            **({"mc_simulations": 10000} if eval_res["test_code"] == "fisher_mc" else {}),
        },
        metadata={
            "group_column": request.group,
            "outcome": request.outcome,
            "test_code": eval_res["test_code"],
            "test_label": eval_res["test_label"],
            "stat_name": eval_res["stat_name"],
            "branch_reason": eval_res["reason"],
        },
    )


def _run_auto_correlation(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    alt = _normalize_alternative(request.alternative)
    ci_level = _effective_ci_level(request, alpha)
    if len(request.predictors) != 1:
        raise InvalidAnalysisInputError("自动相关分析需要且仅需要 1 个自变量（predictors）。")
    x_name = request.predictors[0]
    enc_df, ord_orders = _apply_ordinal_encoding(request, [request.outcome, x_name])
    enc_req = _dc_replace(request, data=enc_df) if ord_orders else request
    work, warnings = _prepare_columns(
        enc_req, [request.outcome, x_name], numeric_columns=[request.outcome, x_name]
    )
    x = pd.to_numeric(work[x_name], errors="coerce").to_numpy(dtype=float)
    y = pd.to_numeric(work[request.outcome], errors="coerce").to_numpy(dtype=float)
    valid = ~(np.isnan(x) | np.isnan(y))
    x, y = x[valid], y[valid]
    if len(x) < 3:
        raise InvalidAnalysisInputError("相关分析至少需要 3 对有效观测值。")

    scale_ov = {str(k): str(v).strip().lower() for k, v in (request.scale_overrides or {}).items()}
    x_is_ord = scale_ov.get(x_name) == "ordinal"
    y_is_ord = scale_ov.get(request.outcome) == "ordinal"
    if x_is_ord or y_is_ord:
        ord_vars = [v for v, flag in ((x_name, x_is_ord), (request.outcome, y_is_ord)) if flag]
        assumptions_corr: list[AssumptionCheck] = []
        selected_id = "spearman_correlation_v1"
        branch_reason = f"变量「{'、'.join(ord_vars)}」已指定为有序分类（等级资料），按医学统计学规范强制采用 Spearman 等级相关。"
        decision_trace = [
            DecisionStep(
                stage="步骤 1：测量尺度判定",
                check_name="scale_override_ordinal",
                passed=True,
                decision=branch_reason,
            ),
            DecisionStep(
                stage="步骤 2：相关方法自动分流",
                check_name="auto_correlation_selector",
                passed=True,
                decision=f"→ 已选择【{_METHOD_LABELS_ZH[selected_id]}】：{branch_reason}",
            ),
        ]
    else:
        chk_x = _shapiro_check_safe(f"var:{x_name}", x, alpha)
        chk_y = _shapiro_check_safe(f"var:{request.outcome}", y, alpha)
        assumptions_corr = [chk_x, chk_y]
        both_normal = (chk_x.passed is True) and (chk_y.passed is True)

        selected_id = "pearson_correlation_v1" if both_normal else "spearman_correlation_v1"
        branch_reason = (
            f"变量「{x_name}」与「{request.outcome}」均满足正态分布假设，自动选用 Pearson 积矩相关。"
            if both_normal
            else f"至少一个变量偏离正态分布，自动防呆切换为 Spearman 等级相关。"
        )
        decision_trace = [
            DecisionStep(
                stage="步骤 1：正态性检验",
                check_name=chk_x.name,
                statistic=chk_x.statistic,
                p_value=chk_x.p_value,
                passed=chk_x.passed,
                decision=(
                    f"「{x_name}」{'符合' if chk_x.passed else '偏离'}正态分布"
                    + (f"（P={chk_x.p_value:.4f}）" if chk_x.p_value is not None else "")
                ),
            ),
            DecisionStep(
                stage="步骤 1：正态性检验",
                check_name=chk_y.name,
                statistic=chk_y.statistic,
                p_value=chk_y.p_value,
                passed=chk_y.passed,
                decision=(
                    f"「{request.outcome}」{'符合' if chk_y.passed else '偏离'}正态分布"
                    + (f"（P={chk_y.p_value:.4f}）" if chk_y.p_value is not None else "")
                ),
            ),
            DecisionStep(
                stage="步骤 2：相关方法自动分流",
                check_name="auto_correlation_selector",
                passed=True,
                decision=f"→ 已选择【{_METHOD_LABELS_ZH[selected_id]}】：{branch_reason}",
            ),
        ]

    sub_res = run_analysis(
        AnalysisRequest(
            protocol_id=selected_id,
            data=enc_df,
            outcome=request.outcome,
            predictors=(x_name,),
            alpha=alpha,
            ci_level=ci_level,
            alternative=alt,  # type: ignore[arg-type]
            scale_overrides=dict(request.scale_overrides or {}),
        ),
        registry=ProtocolRegistry.load_default(),
    )

    return _build_result(
        protocol=protocol,
        statistics=sub_res.statistics,
        p_values=sub_res.p_values,
        effect_size=sub_res.effect_size,
        assumptions=assumptions_corr,
        decision_trace=decision_trace,
        warnings=warnings + [w for w in sub_res.warnings if w not in warnings],
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "alternative": alt,
            "missing_policy": "complete_case",
            "selected_protocol_id": selected_id,
        },
        metadata={
            "x": x_name,
            "y": request.outcome,
            "selected_protocol_id": selected_id,
            "selected_method": sub_res.method,
            "selected_method_label": _METHOD_LABELS_ZH[selected_id],
            "branch_reason": branch_reason,
        },
    )


def _run_logistic_regression(
    request: AnalysisRequest, protocol: Protocol, alpha: float
) -> AnalysisResult:
    if not request.predictors:
        raise InvalidAnalysisInputError("二元 Logistic 回归至少需要指定 1 个自变量（predictors）。")
    cols = [request.outcome, *request.predictors]
    missing = [c for c in cols if c not in request.data.columns]
    if missing:
        raise InvalidAnalysisInputError(f"找不到必需列：{', '.join(missing)}")

    work = request.data[cols].copy()
    before = len(work)
    work = work.dropna()
    warnings: list[str] = []
    dropped = before - len(work)
    if dropped:
        warnings.append(f"complete_case removed {dropped} row(s)")

    # Determine binary outcome mapping
    y_raw = work[request.outcome]
    raw_labels = sorted({str(v) for v in pd.unique(y_raw)})
    if len(raw_labels) != 2:
        raise InvalidAnalysisInputError(
            f"二元 Logistic 回归结局变量必须恰有 2 个取值，当前检测到 {len(raw_labels)} 个：{raw_labels[:6]}"
        )

    if request.positive_label is not None:
        pos_lbl = str(request.positive_label)
        if pos_lbl not in raw_labels:
            raise InvalidAnalysisInputError(
                f"指定的阳性结局标签「{pos_lbl}」不在结局列取值 {raw_labels} 中。"
            )
        ref_lbl = next(lbl for lbl in raw_labels if lbl != pos_lbl)
        y = (y_raw.astype(str) == pos_lbl).astype(float)
    else:
        num_y = pd.to_numeric(y_raw, errors="coerce")
        if num_y.notna().all() and set(num_y.astype(float).unique()) == {0.0, 1.0}:
            y = num_y.astype(float)
            ref_lbl, pos_lbl = "0", "1"
        else:
            neg_prefixes = ("未", "无", "非", "不", "否", "正常", "阴性", "no", "none", "negative", "false")
            a, b = raw_labels[0], raw_labels[1]
            a_lo, b_lo = a.strip().lower(), b.strip().lower()
            if b_lo.startswith(neg_prefixes) and not a_lo.startswith(neg_prefixes):
                ref_lbl, pos_lbl = b, a
            else:
                ref_lbl, pos_lbl = a, b
            y = (y_raw.astype(str) == pos_lbl).astype(float)

    ci_level = _effective_ci_level(request, alpha)
    ci_alpha = 1.0 - ci_level
    # Encode predictors identically across Python & R (sorted levels, respecting overrides & references)
    x_df, predictor_refs = _encode_predictors_with_overrides(
        work,
        request.predictors,
        request.scale_overrides,
        request.reference_levels,
        warnings,
    )
    if x_df.shape[1] == 0:
        raise InvalidAnalysisInputError("没有可用的有效自变量进行 Logistic 回归建模。")

    valid_mask = x_df.notna().all(axis=1) & y.notna()
    x_df = x_df.loc[valid_mask]
    y = y.loc[valid_mask]
    if len(y) < 5 or y.nunique() < 2:
        raise InvalidAnalysisInputError("清洗后有效样本不足或结局仅剩单一类别。")

    x_const = sm.add_constant(x_df, has_constant="add")
    try:
        model = sm.Logit(y, x_const).fit(disp=False, maxiter=200, tol=1e-12)
    except Exception as exc:
        raise InvalidAnalysisInputError(
            f"Logistic 回归拟合失败（可能存在完全分离或多重共线性）：{exc}"
        ) from exc

    ci = model.conf_int(alpha=ci_alpha)
    coefficients: dict[str, Any] = {}
    for name in model.params.index:
        beta = float(model.params[name])
        se = float(model.bse[name])
        z_val = float(model.tvalues[name])
        p_val = float(model.pvalues[name])
        lo = float(ci.loc[name, 0])
        hi = float(ci.loc[name, 1])
        # Clip exp to avoid overflow in extreme separation warnings
        or_val = float(np.exp(np.clip(beta, -50, 50)))
        or_lo = float(np.exp(np.clip(lo, -50, 50)))
        or_hi = float(np.exp(np.clip(hi, -50, 50)))
        coefficients[str(name)] = {
            "estimate": beta,
            "std_error": se,
            "z": z_val,
            "p_value": p_val,
            "ci_lower": lo,
            "ci_upper": hi,
            "or": or_val,
            "or_ci_lower": or_lo,
            "or_ci_upper": or_hi,
        }

    probs = model.predict(x_const).to_numpy(dtype=float)
    preds = (probs >= 0.5).astype(float)
    accuracy = float((preds == y).mean())
    events = int(y.sum())
    n_obs = int(model.nobs)
    df_mod = max(1, int(model.df_model))
    auc_val = _compute_binary_auc(y, probs)
    epv_val = float(min(events, n_obs - events) / df_mod)

    lr_assumptions = [
        AssumptionCheck(
            name="binary_outcome_coding",
            passed=True,
            detail=f"阳性事件={pos_lbl} (1), 对照参照={ref_lbl} (0)",
        )
    ]
    lr_trace = [
        DecisionStep(
            stage="结局二分类编码",
            check_name="binary_outcome_coding",
            passed=True,
            decision=f"结局变量「{request.outcome}」编码为 {pos_lbl}=1（事件 n={events}） vs {ref_lbl}=0（对照 n={n_obs - events}）。",
        )
    ]
    lr_extra: dict[str, Any] = {"epv": epv_val}
    if auc_val is not None:
        lr_extra["auc"] = auc_val
    if epv_val < 10.0:
        warnings.append(f"事件数/自由度比 EPV={epv_val:.2f}（<10），存在模型过拟合风险，建议精简协变量或扩充样本量。")
        lr_assumptions.append(
            AssumptionCheck(
                name="epv_adequacy",
                statistic=epv_val,
                passed=False,
                detail=f"EPV={epv_val:.2f}（<10，存在过拟合风险）",
            )
        )
    else:
        lr_assumptions.append(
            AssumptionCheck(
                name="epv_adequacy",
                statistic=epv_val,
                passed=True,
                detail=f"EPV={epv_val:.2f}（≥10，满足经验样本量要求）",
            )
        )

    vif_map, max_vif, vif_singular = _compute_vif(x_df)
    if vif_singular:
        warnings.append("检测到完全或近似完全多重共线性，无法稳定求逆计算 VIF。")
        lr_assumptions.append(
            AssumptionCheck(
                name="multicollinearity_vif",
                passed=False,
                detail="自变量矩阵存在完全/近似完全共线性，无法稳定计算 VIF。",
            )
        )
    elif vif_map is not None and max_vif is not None:
        lr_extra["vif"] = vif_map
        lr_extra["max_vif"] = max_vif
        if max_vif >= 10.0:
            warnings.append(f"检测到严重多重共线性（最大 VIF={max_vif:.2f}≥10），建议移除冗余协变量。")
            lr_assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=False,
                    detail=f"最大 VIF={max_vif:.2f}（≥10，提示严重多重共线性）",
                )
            )
        elif max_vif >= 5.0:
            warnings.append(f"检测到中度多重共线性（最大 VIF={max_vif:.2f}，介于 5～10）。")
            lr_assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=True,
                    detail=f"最大 VIF={max_vif:.2f}（5～10，提示中度多重共线性）",
                )
            )
        else:
            lr_assumptions.append(
                AssumptionCheck(
                    name="multicollinearity_vif",
                    statistic=max_vif,
                    passed=True,
                    detail=f"最大 VIF={max_vif:.2f}（<5，未见明显多重共线性）",
                )
            )

    return _build_result(
        protocol=protocol,
        statistics={
            "n": n_obs,
            "events": events,
            "event_rate": float(events / n_obs),
            "k": int(model.df_model) + 1,
            "log_likelihood": float(model.llf),
            "llnull": float(model.llnull),
            "aic": float(model.aic),
            "bic": float(model.bic),
            "mcfadden_r2": float(model.prsquared),
            "llr_stat": float(model.llr),
            "accuracy": accuracy,
            "coefficients": coefficients,
            **lr_extra,
        },
        p_values={
            "overall_llr": float(model.llr_pvalue),
            "coefficients": {
                name: coefficients[name]["p_value"] for name in coefficients
            },
        },
        effect_size={"mcfadden_r2": float(model.prsquared)},
        assumptions=lr_assumptions,
        decision_trace=lr_trace,
        warnings=warnings,
        parameters={
            "alpha": alpha,
            "ci_level": ci_level,
            "missing_policy": "complete_case",
            "positive_label": pos_lbl,
            "reference_label": ref_lbl,
        },
        metadata={
            "outcome": request.outcome,
            "predictors": list(request.predictors),
            "encoded_predictors": list(x_df.columns),
            "positive_label": pos_lbl,
            "reference_label": ref_lbl,
            "predictor_references": predictor_refs,
        },
    )
