"""Fault-tolerant loader for real-world clinical datasets (CSV/XLSX/SAV).

Handles Chinese column names, UTF-8/UTF-8-SIG/GB18030/GBK encodings, common
missing-value tokens (blank, NA, -, 999), duplicate/empty headers, and
mixed-type columns without crashing on dirty inputs.
"""

from __future__ import annotations

import csv
import io
import math
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


class DataLoadError(ValueError):
    """User-friendly error raised when a clinical dataset cannot be parsed."""


@dataclass
class LoadedDataset:
    data: pd.DataFrame
    filename: str
    file_format: str
    encoding: str | None = None
    variable_labels: dict[str, str] = field(default_factory=dict)
    value_labels: dict[str, dict[Any, str]] = field(default_factory=dict)
    cleaning_report: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


_DEFAULT_MISSING_STRINGS = frozenset(
    {
        "",
        "na",
        "n/a",
        "nan",
        "null",
        "none",
        "缺失",
        "未知",
    }
)
# Potential sentinel codes are ONLY detected (never removed by default!)
# so real clinical values like 999 RMB hospital cost or 999 platelet count
# are never silently wiped out.
_POTENTIAL_SENTINEL_STRINGS = frozenset({"999", "999.0", "9999", "9999.0", "-999", "-999.0", "-99", "-99.0", "-", "--", "—", "–"})
_SENTINEL_MISSING_NUMBERS = frozenset({999.0, 9999.0, -999.0})
_SENTINEL_MISSING_STRINGS = frozenset({"999", "999.0", "9999", "9999.0", "-999", "-999.0"})
_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1")


def _clean_column_names(raw_columns: Sequence[Any]) -> tuple[list[str], list[str]]:
    """Strip BOM/whitespace and resolve empty or duplicate column names."""
    warnings: list[str] = []
    cleaned: list[str] = []
    seen: dict[str, int] = {}
    unnamed_idx = 1

    for raw in raw_columns:
        name = str(raw if raw is not None else "").replace("\ufeff", "").strip()
        if not name or name.lower().startswith("unnamed:"):
            name = f"未命名列_{unnamed_idx}"
            unnamed_idx += 1
            warnings.append(f"检测到空表头，已自动重命名为「{name}」")
        if name in seen:
            seen[name] += 1
            new_name = f"{name}_{seen[name]}"
            warnings.append(f"检测到重复列名「{name}」，已自动重命名为「{new_name}」")
            name = new_name
        else:
            seen[name] = 0
        cleaned.append(name)
    return cleaned, warnings


def _decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    for enc in _ENCODINGS:
        try:
            text = raw.decode(enc)
            if enc == "latin-1" and "\x00" in text:
                raise UnicodeDecodeError(enc, raw, 0, 1, "binary NUL detected")
            return text, enc
        except UnicodeDecodeError:
            continue
    raise DataLoadError("无法识别 CSV 文件编码，请另存为 UTF-8 或 GBK 编码后重试。")


def _detect_delimiter(text: str, ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    sample = "\n".join(text.splitlines()[:15])
    if not sample.strip():
        return ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        return dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0]
        counts = {",": first_line.count(","), "\t": first_line.count("\t"), ";": first_line.count(";")}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def _clean_missing_and_detect_mixed(
    df: pd.DataFrame,
    *,
    treat_999_as_missing: bool,
    custom_missing_codes: Sequence[str],
    extra_missing_tokens: Sequence[str],
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    work = df.copy()
    raw_custom = [t.strip() for t in (*custom_missing_codes, *extra_missing_tokens) if t and t.strip()]
    extra_lower = {t.lower() for t in raw_custom}
    custom_numbers: set[float] = set()
    for t in raw_custom:
        try:
            custom_numbers.add(float(t))
        except ValueError:
            pass
    if treat_999_as_missing:
        custom_numbers |= _SENTINEL_MISSING_NUMBERS
        extra_lower |= _SENTINEL_MISSING_STRINGS

    missing_strings = _DEFAULT_MISSING_STRINGS | extra_lower

    missing_replaced: dict[str, int] = {}
    detected_potential: dict[str, dict[str, int]] = {}
    mixed_columns: list[dict[str, Any]] = []
    warnings: list[str] = []

    for col in work.columns:
        series = work[col]
        replaced_count = 0
        col_potential: dict[str, int] = {}

        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            numeric_vals = pd.to_numeric(series, errors="coerce")
            if custom_numbers:
                mask = numeric_vals.isin(custom_numbers)
                replaced_count = int(mask.sum())
                if replaced_count > 0:
                    work[col] = series.where(~mask, np.nan)
                    missing_replaced[col] = replaced_count
            # Non-destructively flag uncleaned potential sentinel numbers
            for cand in (999.0, 9999.0, -999.0, -99.0):
                if cand in custom_numbers:
                    continue
                cnt = int((numeric_vals == cand).sum())
                if cnt > 0:
                    label = str(int(cand)) if cand.is_integer() else str(cand)
                    col_potential[label] = cnt
            if col_potential:
                detected_potential[col] = col_potential
            continue

        if pd.api.types.is_bool_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
            continue

        # Object / string column: normalize unambiguous nulls + opt-in custom codes only
        def _normalize_cell(val: Any) -> Any:
            nonlocal replaced_count
            if val is None or (isinstance(val, float) and math.isnan(val)):
                return np.nan
            if pd.isna(val):
                return np.nan
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                fv = float(val)
                if fv in custom_numbers:
                    replaced_count += 1
                    return np.nan
                if fv in {999.0, 9999.0, -999.0, -99.0}:
                    lbl = str(int(fv)) if fv.is_integer() else str(fv)
                    col_potential[lbl] = col_potential.get(lbl, 0) + 1
                return val
            text = str(val).replace("\ufeff", "").strip()
            tl = text.lower()
            if tl in missing_strings:
                replaced_count += 1
                return np.nan
            if custom_numbers:
                try:
                    fv = float(text)
                    if fv in custom_numbers:
                        replaced_count += 1
                        return np.nan
                except ValueError:
                    pass
            if tl in _POTENTIAL_SENTINEL_STRINGS:
                display = text[:-2] if text.endswith(".0") else text
                col_potential[display] = col_potential.get(display, 0) + 1
            return text

        cleaned = series.map(_normalize_cell)
        if replaced_count > 0:
            missing_replaced[col] = replaced_count
        if col_potential:
            detected_potential[col] = col_potential

        non_null = cleaned.dropna()
        if len(non_null) == 0:
            work[col] = cleaned
            continue

        parsed_num = pd.to_numeric(non_null, errors="coerce")
        valid_num_count = int(parsed_num.notna().sum())
        numeric_ratio = valid_num_count / len(non_null)

        if numeric_ratio == 1.0:
            work[col] = pd.to_numeric(cleaned, errors="coerce")
        elif numeric_ratio >= 0.4:
            invalid_mask = parsed_num.isna()
            invalid_samples = [str(v) for v in non_null[invalid_mask].unique()[:5]]
            invalid_count = int(invalid_mask.sum())
            mixed_columns.append(
                {
                    "column": col,
                    "numeric_ratio": round(numeric_ratio, 4),
                    "invalid_count": invalid_count,
                    "invalid_samples": invalid_samples,
                }
            )
            warnings.append(
                f"列「{col}」检测到混合类型（{numeric_ratio * 100:.1f}% 为数值，"
                f"{invalid_count} 个异常文本如 {invalid_samples[:3]}），已保留原始值并标记提醒。"
            )
            work[col] = cleaned
        else:
            work[col] = cleaned

    if missing_replaced:
        total_rep = sum(missing_replaced.values())
        warnings.append(
            f"已自动识别并转换 {total_rep} 个明确缺失标记（涵盖 {len(missing_replaced)} 列）。"
        )

    if detected_potential:
        summary_parts = [
            f"{col}({', '.join(f'{k}×{v}' for k, v in counts.items())})"
            for col, counts in detected_potential.items()
        ]
        warnings.append(
            "检测到疑似自定义缺失编码："
            + "；".join(summary_parts)
            + "。为避免误删真实临床数值（如 999 元费用/检验指标），默认已保留原值；如需按缺失清洗，请勾选自定义缺失码选项。"
        )

    cleaning_report = {
        "missing_tokens_replaced": missing_replaced,
        "total_missing_tokens_replaced": sum(missing_replaced.values()),
        "detected_potential_missing_codes": detected_potential,
        "mixed_type_columns": mixed_columns,
        "treat_999_as_missing": treat_999_as_missing,
        "custom_missing_codes": raw_custom,
    }
    return work, cleaning_report, warnings


def load_clinical_dataset(
    source: str | Path | bytes,
    filename: str | None = None,
    *,
    treat_999_as_missing: bool = False,
    custom_missing_codes: Sequence[str] = (),
    extra_missing_tokens: Sequence[str] = (),
) -> LoadedDataset:
    """Load and tolerate dirty clinical data from CSV/TSV, XLSX, or SPSS SAV."""
    if isinstance(source, bytes):
        if not source:
            raise DataLoadError("上传的文件为空，请选择有效的 CSV / XLSX / SAV 数据文件。")
        if not filename:
            raise DataLoadError("传入字节流时必须提供 filename 以识别文件格式。")
        resolved_name = Path(filename).name
        raw_bytes: bytes | None = source
        path: Path | None = None
    else:
        path = Path(source)
        if not path.is_file():
            raise DataLoadError(f"找不到数据文件：{path}")
        resolved_name = Path(filename).name if filename else path.name
        raw_bytes = None

    ext = Path(resolved_name).suffix.lower()
    encoding: str | None = None
    variable_labels: dict[str, str] = {}
    value_labels: dict[str, dict[Any, str]] = {}
    file_format = ext.lstrip(".") or "unknown"

    try:
        if ext in {".csv", ".tsv", ".txt"}:
            data_bytes = raw_bytes if raw_bytes is not None else path.read_bytes()
            if not data_bytes.strip():
                raise DataLoadError("CSV 文件内容为空。")
            text, encoding = _decode_csv_bytes(data_bytes)
            delimiter = _detect_delimiter(text, ext)
            # keep_default_na=False so we count and clean every missing token deterministically
            df = pd.read_csv(
                io.StringIO(text),
                sep=delimiter,
                dtype=object,
                keep_default_na=False,
                engine="python",
            )
            file_format = "csv" if ext != ".tsv" else "tsv"
        elif ext in {".xlsx", ".xls"}:
            if ext == ".xls":
                raise DataLoadError(
                    "暂不直接支持旧版 .xls 二进制格式，请在 Excel 中另存为 .xlsx 或 .csv 后上传。"
                )
            excel_src: Any = io.BytesIO(raw_bytes) if raw_bytes is not None else path
            df = pd.read_excel(
                excel_src,
                engine="openpyxl",
                dtype=object,
                keep_default_na=False,
            )
            file_format = "xlsx"
        elif ext == ".sav":
            import pyreadstat

            tmp_path: Path | None = None
            try:
                if raw_bytes is not None:
                    with tempfile.NamedTemporaryFile(suffix=".sav", delete=False) as tmp:
                        tmp.write(raw_bytes)
                        tmp_path = Path(tmp.name)
                    sav_path = tmp_path
                else:
                    assert path is not None
                    sav_path = path
                df, meta = pyreadstat.read_sav(str(sav_path), apply_value_formats=False)
                raw_var_labels = getattr(meta, "column_names_to_labels", {}) or {}
                variable_labels = {
                    str(k): str(v) for k, v in raw_var_labels.items() if v
                }
                raw_val_labels = getattr(meta, "variable_value_labels", {}) or {}
                value_labels = {
                    str(k): {vk: str(vv) for vk, vv in vmap.items()}
                    for k, vmap in raw_val_labels.items()
                    if isinstance(vmap, dict) and vmap
                }
            finally:
                if tmp_path is not None and tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
            file_format = "sav"
        else:
            raise DataLoadError(
                f"不支持的文件格式「{ext or '无后缀'}」，请上传 .csv、.xlsx 或 .sav 文件。"
            )
    except DataLoadError:
        raise
    except Exception as exc:
        raise DataLoadError(f"解析文件「{resolved_name}」失败：{exc}") from exc

    if df.shape[1] == 0:
        raise DataLoadError("数据文件未包含任何字段（列）。")
    if df.shape[0] == 0:
        raise DataLoadError("数据文件仅包含表头，没有任何有效样本行。")

    old_cols = [str(c) for c in df.columns]
    cleaned_cols, header_warnings = _clean_column_names(df.columns)
    col_remap = dict(zip(old_cols, cleaned_cols))
    df.columns = cleaned_cols
    variable_labels = {col_remap.get(k, k): v for k, v in variable_labels.items()}
    value_labels = {col_remap.get(k, k): v for k, v in value_labels.items()}

    cleaned_df, cleaning_report, clean_warnings = _clean_missing_and_detect_mixed(
        df,
        treat_999_as_missing=treat_999_as_missing,
        custom_missing_codes=custom_missing_codes,
        extra_missing_tokens=extra_missing_tokens,
    )
    cleaning_report["column_header_warnings"] = header_warnings

    return LoadedDataset(
        data=cleaned_df,
        filename=resolved_name,
        file_format=file_format,
        encoding=encoding,
        variable_labels=variable_labels,
        value_labels=value_labels,
        cleaning_report=cleaning_report,
        warnings=header_warnings + clean_warnings,
    )
