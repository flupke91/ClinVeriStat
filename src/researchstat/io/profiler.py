"""Privacy-safe dataset profiler (aggregates only; zero raw sensitive rows)."""

from __future__ import annotations

import re
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from scipy import stats


InferredRole = Literal[
    "continuous_normal",
    "continuous_skewed",
    "binary",
    "categorical",
    "identifier",
    "mixed_warning",
]

_SENSITIVE_COL_PATTERN = re.compile(
    r"(姓名|name|电话|phone|手机|tel|mobile|身份证|id[_\s-]?card|病历号|住院号|"
    r"门诊号|patient[_\s-]?id|地址|address|邮箱|email|e-mail|联系|contact)",
    re.IGNORECASE,
)


class ColumnProfile(BaseModel):
    name: str
    label: str = ""
    dtype: str
    inferred_role: InferredRole
    non_null_count: int
    missing_count: int
    missing_rate: float
    unique_count: int
    shapiro_p: float | None = None
    summary_text: str = ""
    categories: list[str] = Field(default_factory=list)
    is_sensitive_candidate: bool = False


class DatasetProfile(BaseModel):
    row_count: int
    col_count: int
    total_missing_cells: int
    overall_missing_rate: float
    columns: list[ColumnProfile] = Field(default_factory=list)
    sensitive_columns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _is_sensitive_name(col_name: str, label: str = "") -> bool:
    return bool(
        _SENSITIVE_COL_PATTERN.search(col_name)
        or (label and _SENSITIVE_COL_PATTERN.search(label))
    )


def _anderson_darling_p(values: np.ndarray) -> float:
    arr = np.sort(np.asarray(values, dtype=float))
    n = len(arr)
    sd = float(np.std(arr, ddof=1))
    if sd == 0.0:
        return 0.0
    z = (arr - float(np.mean(arr))) / sd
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
    return float(np.clip(p_val, 0.0, 1.0))


def _safe_shapiro_p(values: np.ndarray) -> float | None:
    if len(values) < 3 or np.allclose(values, values[0]):
        return None
    if len(values) > 5000:
        try:
            return _anderson_darling_p(values)
        except Exception:
            return None
    try:
        _, p_value = stats.shapiro(values)
        return float(p_value)
    except Exception:
        return None


def profile_dataset(
    data: pd.DataFrame,
    variable_labels: dict[str, str] | None = None,
    cleaning_report: dict[str, Any] | None = None,
    alpha: float = 0.05,
) -> DatasetProfile:
    """Build an aggregate-only statistical profile safe to send to an AI planner."""
    variable_labels = variable_labels or {}
    mixed_set = {
        item["column"]
        for item in (cleaning_report or {}).get("mixed_type_columns", [])
        if isinstance(item, dict) and "column" in item
    }

    row_count, col_count = data.shape
    total_cells = row_count * col_count
    total_missing = int(data.isna().sum().sum()) if total_cells > 0 else 0
    overall_missing_rate = (total_missing / total_cells) if total_cells > 0 else 0.0

    columns: list[ColumnProfile] = []
    sensitive_columns: list[str] = []
    warnings: list[str] = []

    for col in data.columns:
        col_str = str(col)
        label = variable_labels.get(col_str, "")
        series = data[col]
        missing_count = int(series.isna().sum())
        non_null_count = int(series.notna().sum())
        missing_rate = (missing_count / row_count) if row_count > 0 else 0.0
        unique_count = int(series.nunique(dropna=True))
        is_sensitive = _is_sensitive_name(col_str, label)
        if is_sensitive:
            sensitive_columns.append(col_str)

        shapiro_p: float | None = None
        categories: list[str] = []
        summary_text = ""
        inferred_role: InferredRole

        if is_sensitive:
            inferred_role = "identifier"
            summary_text = (
                f"疑似敏感/标识字段（唯一值 {unique_count}，缺失 {missing_count}），"
                "已屏蔽样本内容"
            )
        elif col_str in mixed_set:
            inferred_role = "mixed_warning"
            summary_text = (
                f"混合类型告警列（有效值 {non_null_count}，唯一值 {unique_count}），"
                "请先核查异常文本"
            )
            warnings.append(f"字段「{col_str}」存在混合类型，统计前建议复核。")
        elif pd.api.types.is_bool_dtype(series):
            inferred_role = "binary"
            counts = series.dropna().astype(str).value_counts()
            categories = [str(k) for k in sorted(counts.index.tolist())]
            summary_text = "二分类字段（" + "，".join(f"{k}: {counts[k]}" for k in categories) + "）"
        elif pd.api.types.is_numeric_dtype(series):
            vals = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)
            is_int_like = len(vals) > 0 and np.allclose(vals, np.round(vals))
            if unique_count == 2 and is_int_like:
                inferred_role = "binary"
                counts = pd.Series(vals).astype(int).value_counts().sort_index()
                categories = [str(k) for k in counts.index.tolist()]
                summary_text = "二分类编码（" + "，".join(f"{k}: {counts[int(k)]}" for k in categories) + "）"
            elif unique_count <= 5 and is_int_like:
                inferred_role = "categorical"
                counts = pd.Series(vals).astype(int).value_counts().sort_index()
                categories = [str(k) for k in counts.index.tolist()]
                summary_text = "分类编码（" + "，".join(f"{k}: {counts[int(k)]}" for k in categories) + "）"
            elif row_count >= 10 and unique_count == row_count and is_int_like and re.search(r"(id|序号|编号)", col_str, re.I):
                inferred_role = "identifier"
                summary_text = f"整数标识列（唯一值 {unique_count}）"
            else:
                shapiro_p = _safe_shapiro_p(vals)
                if len(vals) > 0:
                    mean = float(np.mean(vals))
                    sd = float(np.std(vals, ddof=1)) if len(vals) >= 2 else 0.0
                    med = float(np.median(vals))
                    q1, q3 = np.percentile(vals, [25, 75])
                    test_tag = "AD" if len(vals) > 5000 else "Shapiro"
                    if shapiro_p is not None and shapiro_p >= alpha:
                        inferred_role = "continuous_normal"
                        summary_text = f"近似正态：{mean:.2f}±{sd:.2f}（{test_tag} P={shapiro_p:.3f}）"
                    else:
                        inferred_role = "continuous_skewed"
                        p_hint = f"{test_tag} P={shapiro_p:.3f}" if shapiro_p is not None else "正态性未满足/未检"
                        summary_text = f"偏态/非正态：{med:.2f}（{q1:.2f}～{q3:.2f}，{p_hint}）"
                else:
                    inferred_role = "continuous_skewed"
                    summary_text = "全缺失数值列"
        else:
            if row_count >= 10 and (unique_count / max(non_null_count, 1)) > 0.9:
                inferred_role = "identifier"
                summary_text = f"高基数文本/标识列（唯一值 {unique_count}），已屏蔽明细"
            elif unique_count == 2:
                inferred_role = "binary"
                counts = series.dropna().astype(str).value_counts()
                categories = [str(k) for k in sorted(counts.index.tolist())]
                summary_text = "二分类（" + "，".join(f"{k}: {counts[k]}" for k in categories) + "）"
            elif unique_count <= 10:
                inferred_role = "categorical"
                counts = series.dropna().astype(str).value_counts()
                categories = [str(k) for k in sorted(counts.index.tolist())]
                shown = categories[:6]
                summary_text = f"分类（{unique_count}类：" + "，".join(f"{k}: {counts[k]}" for k in shown) + ("…" if unique_count > 6 else "") + "）"
            else:
                inferred_role = "identifier"
                summary_text = f"文本列（唯一值 {unique_count}），已屏蔽明细"

        columns.append(
            ColumnProfile(
                name=col_str,
                label=label,
                dtype=str(series.dtype),
                inferred_role=inferred_role,
                non_null_count=non_null_count,
                missing_count=missing_count,
                missing_rate=round(missing_rate, 4),
                unique_count=unique_count,
                shapiro_p=round(shapiro_p, 6) if shapiro_p is not None else None,
                summary_text=summary_text,
                categories=categories,
                is_sensitive_candidate=is_sensitive,
            )
        )

    return DatasetProfile(
        row_count=row_count,
        col_count=col_count,
        total_missing_cells=total_missing,
        overall_missing_rate=round(overall_missing_rate, 4),
        columns=columns,
        sensitive_columns=sensitive_columns,
        warnings=warnings,
    )
