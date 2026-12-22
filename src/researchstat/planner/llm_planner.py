"""Constrained Clinical AI Planner (OpenAI-compatible / Ollama / Offline Wizard).

Core design invariant: "AI only plans, never computes".
- Only aggregate, privacy-safe DatasetProfile metadata is ever sent to an LLM
  (zero raw patient rows, zero sensitive column contents).
- Every recommended protocol_id MUST exist in the YAML ProtocolRegistry.
- Hallucinated protocol IDs, malformed JSON, missing API keys, or network
  errors automatically degrade to the deterministic Chinese/English offline
  protocol wizard.
- Every recommendation requires explicit Human-in-the-loop review via
  `confirm_clinical_plan` before execution.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse, urlsplit, urlunsplit

import httpx
import pandas as pd
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

from ..engine.models import AnalysisRequest
from ..io.profiler import ColumnProfile, DatasetProfile
from ..protocols.registry import ProtocolRegistry
from ..review.models import PlanReview, ReviewAction


_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/v1"
_ENDPOINT_SUFFIX_RE = re.compile(
    r"/(?:chat/completions|completions|models)$", re.IGNORECASE
)


def normalize_api_base_url(url: str) -> str:
    """Normalize OpenAI-compatible API base URLs."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        return _DEFAULT_OLLAMA_URL

    if "://" not in cleaned:
        host_part = cleaned.split("/", 1)[0].lower()
        is_local = any(
            host_part.startswith(prefix)
            for prefix in ("127.0.0.1", "localhost", "0.0.0.0", "[::1]")
        )
        cleaned = f"{'http' if is_local else 'https'}://{cleaned}"

    parts = urlsplit(cleaned)
    path = parts.path.rstrip("/")
    while True:
        new_path = _ENDPOINT_SUFFIX_RE.sub("", path).rstrip("/")
        if new_path == path:
            break
        path = new_path

    if not path or path == "/":
        path = "/v1"

    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def sanitize_api_key(key: str) -> str:
    """Trim whitespace and any accidentally pasted leading 'Bearer ' prefix."""
    cleaned = (key or "").strip()
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    return cleaned


def save_llm_settings(
    settings: LLMSettings, env_file: str | Path | None = None
) -> Path:
    """Persist LLM settings to a local .env file while preserving other keys/comments."""
    target = Path(env_file) if env_file is not None else _DEFAULT_REPO_ROOT / ".env"
    target.parent.mkdir(parents=True, exist_ok=True)

    updates = {
        "LLM_MODE": settings.mode,
        "LLM_API_BASE_URL": normalize_api_base_url(settings.api_base_url),
        "LLM_API_KEY": sanitize_api_key(settings.api_key),
        "LLM_MODEL_NAME": settings.model_name.strip() or "qwen2.5:7b",
    }

    lines: list[str] = []
    if target.is_file():
        lines = target.read_text(encoding="utf-8").splitlines()

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)

    missing = [k for k in updates if k not in seen]
    if missing:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        for k in missing:
            new_lines.append(f"{k}={updates[k]}")

    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return target


def _is_local_url(url: str) -> bool:
    host = (urlparse(normalize_api_base_url(url)).hostname or "").lower()
    return host in _LOCAL_HOSTS


class LLMSettings(BaseModel):
    mode: Literal["offline", "ollama", "openai"] = "offline"
    api_base_url: str = _DEFAULT_OLLAMA_URL
    api_key: str = ""
    model_name: str = "qwen2.5:7b"
    timeout_seconds: float = Field(default=60.0, gt=0.0, le=120.0)

    def privacy_status(self) -> dict[str, Any]:
        is_local = _is_local_url(self.api_base_url)
        if self.mode == "offline":
            return {
                "level": "offline",
                "label": "纯协议离线模式（零外部网络传输）",
                "data_leaves_machine": False,
            }
        if self.mode == "ollama":
            return {
                "level": "local_llm",
                "label": "本地大模型离线模式（临床数据零外泄）",
                "data_leaves_machine": False,
            }
        if is_local:
            return {
                "level": "local_proxy_schema_only",
                "label": "本地代理端点规划模式（仅传脱敏字段画像，底层可能转发云端）",
                "data_leaves_machine": True,
            }
        return {
            "level": "cloud_schema_only",
            "label": "云端 API 规划模式（仅传脱敏字段画像，绝不传原始行数据）",
            "data_leaves_machine": True,
        }


def get_llm_settings(env_file: str | Path | None = None) -> LLMSettings:
    target = (
        Path(env_file) if env_file is not None else _DEFAULT_REPO_ROOT / ".env"
    )
    if target.is_file():
        load_dotenv(dotenv_path=target, override=False)

    raw_mode = os.environ.get("LLM_MODE", "offline").strip().lower()
    mode: Literal["offline", "ollama", "openai"]
    if raw_mode in {"offline", "ollama", "openai"}:
        mode = raw_mode  # type: ignore[assignment]
    else:
        mode = "offline"

    raw_timeout = os.environ.get("LLM_TIMEOUT_SECONDS", "").strip()
    timeout_val = 60.0
    if raw_timeout:
        try:
            parsed_t = float(raw_timeout)
            if 0.0 < parsed_t <= 120.0:
                timeout_val = parsed_t
        except ValueError:
            timeout_val = 60.0

    return LLMSettings(
        mode=mode,
        api_base_url=os.environ.get(
            "LLM_API_BASE_URL", "http://127.0.0.1:11434/v1"
        ).strip(),
        api_key=os.environ.get("LLM_API_KEY", "").strip(),
        model_name=os.environ.get("LLM_MODEL_NAME", "qwen2.5:7b").strip()
        or "qwen2.5:7b",
        timeout_seconds=timeout_val,
    )


class ClinicalPlanRecommendation(BaseModel):
    status: Literal["ready", "needs_more_info"]
    planner_source: Literal["llm_ollama", "llm_openai", "offline_wizard"]
    fallback_reason: str = ""
    recommended_protocol_id: str | None = None
    protocol_title_zh: str = ""
    outcome: str | None = None
    group: str | None = None
    factor2: str | None = None
    paired_by: str | None = None
    predictors: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    reason: str = ""
    rationale_zh: str = ""
    alpha: float = Field(default=0.05, ge=0.0001, le=0.20)
    ci_level: float = Field(default=0.95, ge=0.50, le=0.9999)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"
    positive_label: str | None = None
    positive_event: str | None = None
    reference_levels: dict[str, str] = Field(default_factory=dict)
    scales: dict[str, str] = Field(default_factory=dict)
    source_badge: str = ""
    assumptions_to_check: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    requires_human_review: bool = True
    privacy_audit: dict[str, Any] = Field(default_factory=dict)


class _RawLLMOutput(BaseModel):
    recommended_protocol_id: str | None = None
    outcome: str | None = None
    group: str | None = None
    factor2: str | None = None
    paired_by: str | None = None
    predictors: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    alpha: float | None = None
    ci_level: float | None = None
    alternative: str | None = None
    positive_label: str | None = None
    positive_event: str | None = None
    reference_levels: dict[str, str] = Field(default_factory=dict)
    scales: dict[str, str] = Field(default_factory=dict)
    reason: str = ""
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)

    @field_validator("predictors", "variables", mode="before")
    @classmethod
    def _coerce_str_list(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            s = value.strip()
            return [s] if s else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if item is not None and str(item).strip()]
        return []

    @field_validator("reference_levels", "scales", mode="before")
    @classmethod
    def _coerce_str_dict(cls, value: Any) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {
            str(k).strip(): str(v).strip()
            for k, v in value.items()
            if k is not None and v is not None and str(k).strip() and str(v).strip()
        }

    @field_validator("reason", mode="before")
    @classmethod
    def _coerce_reason(cls, value: Any) -> str:
        return "" if value is None else str(value)

    @field_validator("recommended_protocol_id", mode="before")
    @classmethod
    def _coerce_protocol_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        s = str(value).strip()
        return s or None


def build_safe_llm_payload(
    user_input: str,
    profile: DatasetProfile,
    registry: ProtocolRegistry,
) -> dict[str, Any]:
    """Construct an aggregate-only planning payload guaranteed free of raw rows."""
    columns_safe = []
    for col in profile.columns:
        entry: dict[str, Any] = {
            "column_name": col.name,
            "label": col.label,
            "inferred_role": col.inferred_role,
            "missing_rate": col.missing_rate,
            "unique_count": col.unique_count,
            "is_sensitive_candidate": col.is_sensitive_candidate,
        }
        if not col.is_sensitive_candidate:
            entry["summary_text"] = col.summary_text
            if col.categories and len(col.categories) <= 10:
                entry["categories"] = list(col.categories)
        else:
            entry["summary_text"] = "[敏感标识列已脱敏屏蔽]"
        columns_safe.append(entry)

    protocols_catalog = [
        {
            "id": p.id,
            "method": p.method.value,
            "title_zh": str(p.parameters.get("title_zh", p.id)),
            "description": p.description,
        }
        for p in registry.list()
    ]

    return {
        "user_question": user_input,
        "dataset_summary": {
            "row_count": profile.row_count,
            "col_count": profile.col_count,
            "overall_missing_rate": profile.overall_missing_rate,
            "columns": columns_safe,
        },
        "allowed_protocols": protocols_catalog,
        "output_schema": {
            "recommended_protocol_id": "必须严格来自 allowed_protocols 的 id；若需求超出协议库支持范围则返回 null",
            "outcome": "结局/因变量列名或 null（双变量相关性填第二个变量 y；Table 1 填 null）",
            "group": "分组变量列名或 null",
            "factor2": "第二因子列名或 null",
            "paired_by": "配对 ID 列名或 null",
            "predictors": ["自变量列名列表（双变量相关性仅填第一个变量 x）"],
            "variables": ["Table 1 纳入变量列名列表（不含分组变量本身）"],
            "alpha": 0.05,
            "ci_level": 0.95,
            "alternative": "two-sided | less | greater",
            "positive_label": "二分类阳性结局取值或 null",
            "reference_levels": {"分类变量名": "参照水平取值"},
            "scales": {"变量名": "continuous | nominal | ordinal"},
            "reason": "中文推荐理由（禁止计算任何 P 值或统计量）",
            "confidence": 0.85,
        },
    }


_SYSTEM_PROMPT = (
    "你是一名严谨的临床医学统计学规划助手。严格遵守以下规则：\n"
    "1. 你【只规划不算数】，严禁计算、编造任何统计量（t/F/χ²/U/OR/P 值等）。\n"
    "2. recommended_protocol_id 必须严格来自 allowed_protocols 列表中已注册的 id；"
    "若用户需求明显超出 allowed_protocols 支持范围（如生存分析/KM/Cox/中位生存/风险比 HR、重复测量/GEE、Meta 分析、ROC/AUC、PSM、Wilcoxon 符号秩/Friedman/McNemar 等），"
    "必须将 recommended_protocol_id 设为 null 并在 reason 中说明暂不支持，严禁用其他协议强行替代。\n"
    "3. 所有变量名必须精确匹配 dataset_summary.columns 中的 column_name，严禁编造列名。\n"
    "4. 禁止将 is_sensitive_candidate=true 的敏感字段选入分析变量。\n"
    "5. 若用户比较两组或多组连续指标，优先推荐 auto_group_comparison_v1（强制前置正态与方差齐性检验防呆分流）；\n"
    "   若做基线特征表/Table 1，推荐 table1_clinical_v1（outcome 必须为 null，variables 不含 group）；\n"
    "   若比较分类指标/发生率，推荐 chi_square_fisher_v1；\n"
    "   若做双变量相关性，推荐 auto_correlation_v1（predictors 填 [x]，outcome 填 y）；\n"
    "   若做二分类结局危险因素分析，推荐 logistic_regression_v1；\n"
    "   若用户明确要求将某变量按有序等级/等级资料处理，必须在 scales 中将该变量标记为 \"ordinal\"。\n"
    "6. 仅输出符合 output_schema 的合法 JSON 对象，不要附加 Markdown 或解释文本。"
)


def _protocol_assumptions(protocol) -> list[str]:
    checks: list[str] = ["观测值相互独立"]
    if protocol.method.value == "auto_group_comparison":
        checks.extend(["Shapiro-Wilk 正态性检验（强制前置）", "Levene 方差齐性检验（强制前置）"])
    elif protocol.method.value == "auto_correlation":
        checks.append("双变量 Shapiro-Wilk 正态性检验（强制前置）")
    elif protocol.method.value == "chi_square_fisher":
        checks.append("列联表理论频数检验（T_min 自动切换 Fisher/Yates/Pearson）")
    elif protocol.method.value == "table_one":
        checks.extend(["各连续变量分组正态性检验", "分类变量理论频数检验"])
    elif protocol.method.value == "logistic_regression":
        checks.extend(["二分类结局编码检查", "多重共线性与完全分离检查"])
    else:
        if protocol.assumptions.normality_checked:
            checks.append("Shapiro-Wilk 正态性检验")
        if protocol.assumptions.variance.value != "not_applicable":
            checks.append("Levene 方差齐性检验")
    return checks


def _extract_mentioned_columns(
    text: str, columns: Sequence[ColumnProfile]
) -> list[str]:
    candidates = sorted(
        (c for c in columns if not c.is_sensitive_candidate and len(c.name) >= 1),
        key=lambda c: len(c.name),
        reverse=True,
    )
    matched: list[str] = []
    remaining = text
    for col in candidates:
        if col.name and col.name in remaining:
            matched.append(col.name)
            remaining = remaining.replace(col.name, " ")
        elif col.label and len(col.label) >= 2 and col.label in remaining:
            matched.append(col.name)
            remaining = remaining.replace(col.label, " ")
    # Preserve original order of appearance in user_input
    matched.sort(key=lambda name: text.find(name) if name in text else 9999)
    return matched


_DIRECTIONAL_PROTOCOLS = frozenset(
    {
        "auto_group_comparison_v1",
        "independent_t_test_student_v1",
        "independent_t_test_welch_v1",
        "paired_t_test_v1",
        "mann_whitney_u_v1",
        "auto_correlation_v1",
        "pearson_correlation_v1",
        "spearman_correlation_v1",
    }
)
_NEG_PREFIXES = ("未", "无", "非", "不", "否", "正常", "阴性")
_NEG_EN_RE = re.compile(r"^(?:no(?:\b|[_-]|$)|none\b|negative\b|false\b)", re.IGNORECASE)
_REF_HINTS = ("常规", "对照", "control", "未", "无", "阴性", "正常", "女", "初中", "低")

_PROTOCOL_REQUIRED_ROLES: dict[str, tuple[str, ...]] = {
    "table1_clinical_v1": ("group",),
    "descriptive_v1": ("outcome",),
    "auto_group_comparison_v1": ("group", "outcome"),
    "independent_t_test_student_v1": ("group", "outcome"),
    "independent_t_test_welch_v1": ("group", "outcome"),
    "paired_t_test_v1": ("group", "paired_by", "outcome"),
    "mann_whitney_u_v1": ("group", "outcome"),
    "one_way_anova_tukey_v1": ("group", "outcome"),
    "kruskal_wallis_dunn_v1": ("group", "outcome"),
    "two_way_anova_v1": ("group", "factor2", "outcome"),
    "chi_square_fisher_v1": ("group", "outcome"),
    "auto_correlation_v1": ("outcome", "predictors"),
    "pearson_correlation_v1": ("outcome", "predictors"),
    "spearman_correlation_v1": ("outcome", "predictors"),
    "linear_regression_v1": ("outcome", "predictors"),
    "logistic_regression_v1": ("outcome", "predictors"),
}

_ROLE_LABELS_ZH: dict[str, str] = {
    "group": "分组变量",
    "outcome": "结局变量",
    "factor2": "第二因子",
    "paired_by": "配对标识",
    "predictors": "自变量/协变量",
}

_UNSUPPORTED_DESIGN_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("生存分析（Kaplan-Meier / Cox）", ("kaplan-meier", "kaplan meier", "km曲线", "km 曲线", "生存分析", "生存曲线", "中位生存", "cox", "风险比例", "比例风险", "风险比", "hazard ratio", "log-rank", "logrank", "survival")),
    ("重复测量 / 混合效应模型", ("重复测量", "重复测量方差", "repeated measure", "混合效应", "mixed model", "linear mixed", "广义估计方程", "gee")),
    ("非参数配对 / 关联检验（Wilcoxon 符号秩 / Friedman / McNemar）", ("符号秩", "wilcoxon符号秩", "friedman", "mcnemar")),
    ("Meta 分析", ("meta分析", "meta 分析", "meta-analysis", "系统综述")),
    ("ROC / AUC 诊断效能分析", ("roc曲线", "roc 曲线", "auc", "受试者工作特征")),
    ("倾向性评分匹配（PSM）", ("倾向性评分", "倾向得分", "psm", "propensity score")),
    ("结构方程 / 因子分析 / 主成分", ("结构方程", "sem", "因子分析", "主成分", "pca")),
)

_HALLUCINATED_STAT_RE = re.compile(
    r"(?<![A-Za-z_])(?:P|t|F|U|z|χ²|OR|HR|rho)\s*=\s*-?\d+(?:\.\d+)?",
    re.IGNORECASE,
)

_EXPLICIT_CI_RE = re.compile(r"(?:置信区间|置信水平|\bci\b)[^\d]{0,4}(?:90|95|98|99)\s*%?|(?:90|95|98|99)\s*%\s*(?:ci|置信)", re.IGNORECASE)


def _detect_unsupported_design(user_input: str) -> str | None:
    lower = (user_input or "").strip().lower()
    for design_label, keywords in _UNSUPPORTED_DESIGN_PATTERNS:
        if any(kw in lower for kw in keywords):
            return design_label
    return None


def _build_unsupported_design_recommendation(
    design_label: str,
    profile: DatasetProfile,
    *,
    planner_source: Literal["llm_ollama", "llm_openai", "offline_wizard"] = "offline_wizard",
    source_badge: str = "规则引擎匹配（未配置大模型 Key）",
    fallback_reason: str = "",
    mode: str = "offline",
    reason_override: str = "",
) -> ClinicalPlanRecommendation:
    msg = reason_override or (
        f"识别到暂未注册的统计设计【{design_label}】，当前 16 项临床协议库不支持该分析，"
        "已拦截以避免误用其他统计方法替代。可从下方已支持的临床统计协议中选择替代方案。"
    )
    return ClinicalPlanRecommendation(
        status="needs_more_info",
        planner_source=planner_source,
        fallback_reason=fallback_reason or msg,
        recommended_protocol_id=None,
        protocol_title_zh="当前协议库暂不支持该研究设计",
        outcome=None,
        group=None,
        paired_by=None,
        predictors=[],
        variables=[],
        reason=msg,
        rationale_zh=msg,
        source_badge=source_badge,
        assumptions_to_check=[],
        alternatives=["table1_clinical_v1", "auto_group_comparison_v1", "logistic_regression_v1"],
        confidence=0.0,
        requires_human_review=True,
        privacy_audit={
            "raw_rows_sent": False,
            "sent_columns": 0,
            "redacted_sensitive_columns": list(profile.sensitive_columns),
            "mode": mode,
        },
    )


def _is_negative_label(label: str) -> bool:
    s = label.strip()
    return s.startswith(_NEG_PREFIXES) or bool(_NEG_EN_RE.match(s))


def _missing_required_roles(
    protocol_id: str,
    group: str | None,
    outcome: str | None,
    factor2: str | None,
    paired_by: str | None,
    predictors: Sequence[str],
) -> list[str]:
    req = _PROTOCOL_REQUIRED_ROLES.get(protocol_id, ())
    vals: dict[str, bool] = {
        "group": bool(group),
        "outcome": bool(outcome),
        "factor2": bool(factor2),
        "paired_by": bool(paired_by),
        "predictors": bool(predictors),
    }
    return [_ROLE_LABELS_ZH[r] for r in req if not vals.get(r, True)]


def _allows_one_sided(
    protocol_id: str,
    profile: DatasetProfile,
    group_col: str | None,
) -> bool:
    """Only 2-group comparisons and correlation protocols support one-sided testing."""
    if protocol_id not in _DIRECTIONAL_PROTOCOLS:
        return False
    if protocol_id in {"auto_correlation_v1", "pearson_correlation_v1", "spearman_correlation_v1"}:
        return True
    if not group_col:
        return True
    col_map = {c.name: c for c in profile.columns}
    col = col_map.get(group_col)
    if col is None:
        return True
    level_count = len(col.categories) if col.categories else (col.unique_count or 0)
    return level_count == 2 or level_count == 0


def _infer_default_v11_params(
    protocol_id: str,
    profile: DatasetProfile,
    group_col: str | None,
    outcome_col: str | None,
    predictors: Sequence[str],
    user_input: str = "",
) -> dict[str, Any]:
    col_map = {c.name: c for c in profile.columns}
    lower = (user_input or "").lower()

    # Alpha / CI inference from explicit prompt mentions
    alpha = 0.05
    if "0.01" in lower or "99%" in lower or "99 %" in lower:
        alpha = 0.01
    elif "0.10" in lower or "0.1 " in lower or "90%" in lower:
        alpha = 0.10
    # Alternative direction (only on directional protocols, 2-group/corr, and explicit wording)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"
    if _allows_one_sided(protocol_id, profile, group_col) and any(
        k in lower for k in ("单侧", "单尾", "one-sided", "one sided")
    ):
        if any(k in lower for k in ("低于", "小于", "下降", "减少", "负相关", "<")):
            alternative = "less"
        elif any(k in lower for k in ("高于", "大于", "升高", "增加", "正相关", ">")):
            alternative = "greater"

    ci_level = (
        round(max(0.5, 1.0 - 2.0 * alpha), 4)
        if alternative in {"less", "greater"}
        else round(1.0 - alpha, 4)
    )

    # Scales map for referenced columns
    scales: dict[str, str] = {}
    ref_cols = [c for c in [group_col, outcome_col, *predictors] if c and c in col_map]
    for cname in ref_cols:
        col = col_map[cname]
        if col.inferred_role in {"continuous_normal", "continuous_skewed"}:
            scales[cname] = "continuous"
        elif col.inferred_role in {"binary", "categorical"}:
            scales[cname] = "nominal"

    # Positive outcome event for binary outcome protocols
    positive_label: str | None = None
    if protocol_id in {"logistic_regression_v1", "chi_square_fisher_v1"} and outcome_col in col_map:
        cats = sorted(col_map[outcome_col].categories or [])
        if len(cats) == 2:
            a, b = cats[0], cats[1]
            if _is_negative_label(b) and not _is_negative_label(a):
                positive_label = a
            else:
                positive_label = b

    # Reference levels for group and categorical predictors
    reference_levels: dict[str, str] = {}
    for cname in [group_col, *predictors]:
        if not cname or cname not in col_map:
            continue
        col = col_map[cname]
        if col.inferred_role not in {"binary", "categorical"}:
            continue
        cats = sorted(col.categories or [])
        if len(cats) < 2:
            continue
        hinted = next(
            (lvl for lvl in cats if any(h in lvl.lower() for h in _REF_HINTS)),
            None,
        )
        reference_levels[cname] = hinted or cats[0]

    return {
        "alpha": alpha,
        "ci_level": ci_level,
        "alternative": alternative,
        "positive_label": positive_label,
        "reference_levels": reference_levels,
        "scales": scales,
    }


def _offline_chinese_wizard(
    user_input: str,
    profile: DatasetProfile,
    registry: ProtocolRegistry,
    *,
    fallback_reason: str = "",
    source_badge: str = "规则引擎匹配（未配置大模型 Key）",
) -> ClinicalPlanRecommendation:
    text = user_input.strip()
    lower = text.lower()

    non_sensitive = [c for c in profile.columns if not c.is_sensitive_candidate]
    continuous_cols = [
        c.name for c in non_sensitive if c.inferred_role in {"continuous_normal", "continuous_skewed"}
    ]
    binary_cols = [c.name for c in non_sensitive if c.inferred_role == "binary"]
    categorical_cols = [
        c.name for c in non_sensitive if c.inferred_role in {"binary", "categorical"}
    ]
    id_cols = [c.name for c in non_sensitive if c.inferred_role == "identifier"]
    mentioned = _extract_mentioned_columns(text, profile.columns)

    # D05: intercept clearly unsupported research designs instead of defaulting to Table 1
    unsupported_label = _detect_unsupported_design(text)
    if unsupported_label:
        return _build_unsupported_design_recommendation(
            unsupported_label,
            profile,
            planner_source="offline_wizard",
            source_badge=source_badge,
            fallback_reason=fallback_reason,
            mode="offline",
        )

    # Intent classification (Chinese + English)
    if any(k in lower for k in ("table 1", "table1", "基线", "一般资料", "人口学", "特征表", "baseline")):
        protocol_id = "table1_clinical_v1"
        reason = "识别到基线特征汇总意图，推荐 Table 1 协议（自动区分正态/偏态与分类指标并附组间 P 值）。"
    elif any(k in lower for k in ("logistic", "逻辑回归", "危险因素", "影响因素", "风险因素", "优势比", "or值", "odds ratio")):
        protocol_id = "logistic_regression_v1"
        reason = "识别到二分类结局影响因素/风险因素建模意图，推荐二元 Logistic 回归（输出 β、OR 及置信区间 CI）。"
    elif any(k in lower for k in ("卡方", "fisher", "精确检验", "构成比", "发生率", "阳性率", "列联表", "chi-square", "chi2")):
        protocol_id = "chi_square_fisher_v1"
        reason = "识别到分类资料比较意图，推荐卡方/Fisher 协议（依据样本量与理论频数自动切换检验方法）。"
    elif any(k in lower for k in ("相关", "pearson", "spearman", "关联性", "correlat")):
        protocol_id = "auto_correlation_v1"
        reason = "识别到双变量相关性分析意图，推荐自动相关协议（先检验正态性再分流 Pearson/Spearman）。"
    elif any(k in lower for k in ("线性回归", "多元回归", "回归预测", "linear regression", "predict")):
        protocol_id = "linear_regression_v1"
        reason = "识别到连续结局预测/回归分析意图，推荐多元线性回归协议。"
    elif any(k in lower for k in ("配对", "前后测", "干预前后", "治疗前后", "paired", "pre-post")):
        protocol_id = "paired_t_test_v1"
        reason = "识别到配对/前后测设计意图，推荐配对样本 t 检验协议。"
    elif any(k in lower for k in ("比较", "对比", "差异", "两组", "三组", "多组", "干预组", "对照组", "t检验", "方差分析", "anova", "秩和", "非参数", "有效性", "compare", "difference")):
        protocol_id = "auto_group_comparison_v1"
        reason = "识别到定量资料组间比较意图，推荐自动防呆比较协议（强制前置 Shapiro-Wilk 与 Levene 检验后再分流参数/非参数方法）。"
    elif any(k in lower for k in ("描述", "均值", "标准差", "中位数", "分布", "describe")):
        protocol_id = "descriptive_v1"
        reason = "识别到描述统计意图，推荐描述统计协议。"
    else:
        protocol_id = "table1_clinical_v1" if categorical_cols else "descriptive_v1"
        reason = "未命中特定假设检验关键词，默认推荐基线特征表或描述统计作为探索起点（请在复核步骤确认）。"

    if protocol_id not in registry:
        protocol_id = registry.ids()[0]

    protocol = registry.get(protocol_id)

    # Smart column mapping
    group_col: str | None = None
    outcome_col: str | None = None
    paired_col: str | None = id_cols[0] if id_cols else None
    predictors: list[str] = []
    variables: list[str] = []

    mentioned_cats = [m for m in mentioned if m in categorical_cols]
    mentioned_cont = [m for m in mentioned if m in continuous_cols]
    mentioned_bin = [m for m in mentioned if m in binary_cols]

    if protocol_id == "table1_clinical_v1":
        group_col = mentioned_cats[0] if mentioned_cats else (binary_cols[0] if binary_cols else (categorical_cols[0] if categorical_cols else None))
        variables = [
            c.name
            for c in non_sensitive
            if c.name != group_col and c.inferred_role not in {"identifier", "mixed_warning"}
        ]
    elif protocol_id == "auto_group_comparison_v1" or protocol_id == "paired_t_test_v1":
        group_col = mentioned_cats[0] if mentioned_cats else (binary_cols[0] if binary_cols else (categorical_cols[0] if categorical_cols else None))
        outcome_col = mentioned_cont[0] if mentioned_cont else (continuous_cols[0] if continuous_cols else None)
    elif protocol_id == "chi_square_fisher_v1":
        if len(mentioned_cats) >= 2:
            group_col, outcome_col = mentioned_cats[0], mentioned_cats[1]
        elif len(mentioned_cats) == 1:
            group_col = mentioned_cats[0]
            outcome_col = next((c for c in categorical_cols if c != group_col), None)
        else:
            group_col = categorical_cols[0] if len(categorical_cols) >= 1 else None
            outcome_col = categorical_cols[1] if len(categorical_cols) >= 2 else None
    elif protocol_id == "auto_correlation_v1":
        if len(mentioned_cont) >= 2:
            predictors = [mentioned_cont[0]]
            outcome_col = mentioned_cont[1]
        elif len(mentioned_cont) == 1:
            outcome_col = mentioned_cont[0]
            other = next((c for c in continuous_cols if c != outcome_col), None)
            predictors = [other] if other else []
        else:
            outcome_col = continuous_cols[0] if len(continuous_cols) >= 1 else None
            predictors = [continuous_cols[1]] if len(continuous_cols) >= 2 else []
    elif protocol_id == "logistic_regression_v1":
        if mentioned_bin:
            outcome_col = mentioned_bin[-1]
        elif binary_cols:
            # Prefer outcome-like binary column names
            outcome_hints = ("再入院", "并发症", "结局", "死亡", "有效", "复发", "感染", "阳性", "outcome", "event", "status")
            outcome_col = next(
                (b for b in binary_cols if any(h in b.lower() for h in outcome_hints)),
                binary_cols[-1],
            )
        elif categorical_cols:
            outcome_col = categorical_cols[-1]
        rest = [m for m in mentioned if m != outcome_col and m not in id_cols]
        if rest:
            predictors = rest
        else:
            predictors = [
                c.name
                for c in non_sensitive
                if c.name != outcome_col and c.inferred_role not in {"identifier", "mixed_warning"}
            ][:4]
    elif protocol_id == "linear_regression_v1":
        outcome_col = mentioned_cont[0] if mentioned_cont else (continuous_cols[0] if continuous_cols else None)
        predictors = [m for m in mentioned if m != outcome_col and m not in id_cols] or [
            c for c in continuous_cols if c != outcome_col
        ][:3]
    else:
        outcome_col = mentioned_cont[0] if mentioned_cont else (continuous_cols[0] if continuous_cols else None)

    alternatives = [
        p.id
        for p in registry.list()
        if p.id != protocol_id
        and p.id
        in {
            "table1_clinical_v1",
            "auto_group_comparison_v1",
            "chi_square_fisher_v1",
            "auto_correlation_v1",
            "logistic_regression_v1",
            "linear_regression_v1",
        }
    ][:3]

    inferred = _infer_default_v11_params(
        protocol.id, profile, group_col, outcome_col, predictors, user_input
    )
    missing_roles = _missing_required_roles(
        protocol.id,
        group_col,
        outcome_col,
        None,
        paired_col if protocol_id == "paired_t_test_v1" else None,
        predictors,
    )
    final_status: Literal["ready", "needs_more_info"] = "needs_more_info" if missing_roles else "ready"
    final_fallback = fallback_reason
    if missing_roles:
        mixed_cols = [c.name for c in non_sensitive if c.inferred_role == "mixed_warning"]
        miss_note = f"当前方案缺少必需变量：{'、'.join(missing_roles)}，请在专家抽屉补选后再执行。"
        if mixed_cols:
            miss_note += f" 检测到混合类型列「{'、'.join(mixed_cols)}」，如需按缺失值清洗请先打开「查看数据与质控」。"
        final_fallback = f"{final_fallback}；{miss_note}" if final_fallback else miss_note
    return ClinicalPlanRecommendation(
        status=final_status,
        planner_source="offline_wizard",
        fallback_reason=final_fallback,
        recommended_protocol_id=protocol.id,
        protocol_title_zh=str(protocol.parameters.get("title_zh", protocol.id)),
        outcome=outcome_col,
        group=group_col,
        paired_by=paired_col if protocol_id == "paired_t_test_v1" else None,
        predictors=predictors,
        variables=variables,
        reason=reason,
        rationale_zh=reason,
        alpha=inferred["alpha"],
        ci_level=inferred["ci_level"],
        alternative=inferred["alternative"],
        positive_label=inferred["positive_label"],
        positive_event=inferred["positive_label"],
        reference_levels=inferred["reference_levels"],
        scales=inferred["scales"],
        source_badge=source_badge,
        assumptions_to_check=_protocol_assumptions(protocol),
        alternatives=alternatives,
        confidence=0.82 if mentioned else 0.65,
        requires_human_review=True,
        privacy_audit={
            "raw_rows_sent": False,
            "sent_columns": 0,
            "redacted_sensitive_columns": list(profile.sensitive_columns),
            "mode": "offline",
        },
    )


def generate_suggested_analyses(
    profile: DatasetProfile,
    registry: ProtocolRegistry | None = None,
) -> list[dict[str, Any]]:
    """Deterministic cold-start analysis suggestions derived purely from column profiles."""
    reg = registry or ProtocolRegistry.load_clinical()
    non_sensitive = [c for c in profile.columns if not c.is_sensitive_candidate]
    cont_cols = [
        c.name for c in non_sensitive if c.inferred_role in {"continuous_normal", "continuous_skewed"}
    ]
    bin_cols = [c.name for c in non_sensitive if c.inferred_role == "binary"]
    cat_cols = [c.name for c in non_sensitive if c.inferred_role in {"binary", "categorical"}]

    group_hints = ("分组", "组别", "group", "arm", "treatment", "护理", "干预", "对照")
    outcome_hints = ("费用", "评分", "sas", "天数", "疼痛", "时间", "score", "cost", "los")
    event_hints = ("再入院", "并发症", "结局", "死亡", "复发", "感染", "阳性", "outcome", "event")

    primary_group = next(
        (c for c in bin_cols if any(h in c.lower() for h in group_hints)),
        bin_cols[0] if bin_cols else (cat_cols[0] if cat_cols else None),
    )
    primary_cont = next(
        (c for c in cont_cols if any(h in c.lower() for h in outcome_hints)),
        cont_cols[0] if cont_cols else None,
    )
    other_bins = [b for b in bin_cols if b != primary_group]
    primary_event = next(
        (b for b in other_bins if any(h in b.lower() for h in event_hints)),
        other_bins[0] if other_bins else None,
    )

    suggestions: list[dict[str, Any]] = []

    if primary_group and len(non_sensitive) >= 3 and "table1_clinical_v1" in reg:
        q = f"生成按「{primary_group}」分组的论文 Table 1 基线特征表"
        plan = _offline_chinese_wizard(
            q, profile, reg, source_badge="冷启动推荐（纯本地规则引擎）"
        )
        suggestions.append(
            {
                "id": "suggest_table1",
                "title": "生成论文 Table 1 基线特征表",
                "summary": f"按 {primary_group} 自动汇总连续/分类变量并附组间比较 P 值",
                "tag": "基线描述",
                "query_text": q,
                "plan": plan.model_dump(),
            }
        )

    if primary_group and primary_cont and "auto_group_comparison_v1" in reg:
        q = f"比较不同{primary_group}的{primary_cont}差异"
        plan = _offline_chinese_wizard(
            q, profile, reg, source_badge="冷启动推荐（纯本地规则引擎）"
        )
        suggestions.append(
            {
                "id": "suggest_group_cmp",
                "title": f"核心指标组间比较：{primary_cont}",
                "summary": "强制前置正态性与方差齐性检验，自动分流参数/非参数检验并双引擎核验",
                "tag": "Py+R 双引擎",
                "query_text": q,
                "plan": plan.model_dump(),
            }
        )

    if primary_event and len(non_sensitive) >= 4 and "logistic_regression_v1" in reg:
        q = f"分析{primary_event}的多因素二元 Logistic 回归危险因素"
        plan = _offline_chinese_wizard(
            q, profile, reg, source_badge="冷启动推荐（纯本地规则引擎）"
        )
        suggestions.append(
            {
                "id": "suggest_logistic",
                "title": f"多因素危险因素分析：{primary_event}",
                "summary": "构建二元 Logistic 回归，输出 β、OR 值及自定义置信区间",
                "tag": "Py+R 双引擎",
                "query_text": q,
                "plan": plan.model_dump(),
            }
        )

    if primary_group and primary_event and "chi_square_fisher_v1" in reg:
        q = f"用卡方检验比较不同{primary_group}的{primary_event}发生率差异"
        plan = _offline_chinese_wizard(
            q, profile, reg, source_badge="冷启动推荐（纯本地规则引擎）"
        )
        suggestions.append(
            {
                "id": "suggest_chi2",
                "title": f"分类结局比较：{primary_event}发生率",
                "summary": "依据理论频数自动切换 Pearson χ²、Yates 校正或 Fisher 精确检验",
                "tag": "Py+R 双引擎",
                "query_text": q,
                "plan": plan.model_dump(),
            }
        )
    elif len(cont_cols) >= 2 and "auto_correlation_v1" in reg:
        q = f"分析{cont_cols[0]}与{cont_cols[1]}的相关性"
        plan = _offline_chinese_wizard(
            q, profile, reg, source_badge="冷启动推荐（纯本地规则引擎）"
        )
        suggestions.append(
            {
                "id": "suggest_corr",
                "title": f"相关性分析：{cont_cols[0]} vs {cont_cols[1]}",
                "summary": "自动检测双变量正态性后分流 Pearson 或 Spearman 相关",
                "tag": "Py+R 双引擎",
                "query_text": q,
                "plan": plan.model_dump(),
            }
        )

    return suggestions[:4]


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON from real-world LLMs (handles <think>, code fences, and clipped bridges)."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            # Handle non-standard OpenAI-compatible endpoints that clip leading '{"' before a key,
            # while still having a nested '{' later in the JSON body (e.g. reference_levels: {}).
            candidate = cleaned[start : end + 1]
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
            if start > 0 and cleaned[:start].lstrip().startswith(('"', "'", "recommended_protocol_id")):
                prefix_src = cleaned[: end + 1].lstrip()
                for prefix in ('{"', "{"):
                    try:
                        parsed = json.loads(prefix + prefix_src)
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        continue
            cleaned = candidate
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        stripped = cleaned.strip()
        if stripped.endswith("}") and not stripped.startswith("{"):
            for prefix in ('{"', "{"):
                try:
                    parsed = json.loads(prefix + stripped)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue
        raise
    if not isinstance(parsed, dict):
        raise ValueError("LLM output must be a JSON object")
    return parsed


class ClinicalAIPlanner:
    """Protocol-constrained LLM planner with zero raw-row leakage & offline fallback."""

    def __init__(
        self,
        registry: ProtocolRegistry | None = None,
        settings: LLMSettings | None = None,
        client_factory: Callable[[LLMSettings], Any] | None = None,
    ) -> None:
        self.registry = registry or ProtocolRegistry.load_clinical()
        self.settings = settings or get_llm_settings()
        self._client_factory = client_factory

    def _create_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory(self.settings)
        from openai import OpenAI

        base_url = normalize_api_base_url(self.settings.api_base_url)
        client_kwargs: dict[str, Any] = {
            "base_url": base_url,
            "api_key": sanitize_api_key(self.settings.api_key) or "ollama",
            "timeout": self.settings.timeout_seconds,
        }
        if _is_local_url(base_url):
            # Bypass Windows/system HTTP proxies for loopback endpoints (e.g. Ollama / local gateways)
            client_kwargs["http_client"] = httpx.Client(
                trust_env=False,
                timeout=self.settings.timeout_seconds,
            )
        return OpenAI(**client_kwargs)

    def recommend(
        self, user_input: str, profile: DatasetProfile
    ) -> ClinicalPlanRecommendation:
        mode = self.settings.mode
        # Hard protocol boundary gate across ALL modes (offline/ollama/openai):
        # block clearly unsupported designs before sending any network request.
        unsupported_label = _detect_unsupported_design(user_input)
        if unsupported_label:
            return _build_unsupported_design_recommendation(
                unsupported_label,
                profile,
                planner_source="offline_wizard",
                source_badge="协议边界拦截（零数据外发）",
                mode=mode,
            )
        if mode == "offline":
            return _offline_chinese_wizard(
                user_input,
                profile,
                self.registry,
                source_badge="规则引擎匹配（未配置大模型 Key）",
            )
        if mode == "openai" and not self.settings.api_key.strip():
            return _offline_chinese_wizard(
                user_input,
                profile,
                self.registry,
                fallback_reason="未配置云端 API Key，已无缝切换为本地确定性规则引擎。",
                source_badge="规则引擎匹配（未配置大模型 Key）",
            )

        payload = build_safe_llm_payload(user_input, profile, self.registry)
        privacy_audit = {
            "raw_rows_sent": False,
            "sent_columns": len(profile.columns),
            "redacted_sensitive_columns": list(profile.sensitive_columns),
            "mode": mode,
            "endpoint_host": urlparse(self.settings.api_base_url).hostname or "",
        }

        try:
            client = self._create_client()
            messages = [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
            ]
            try:
                response = client.chat.completions.create(
                    model=self.settings.model_name,
                    temperature=0.1,
                    response_format={"type": "json_object"},
                    messages=messages,
                )
            except Exception as rf_exc:
                err_low = f"{type(rf_exc).__name__} {rf_exc}".lower()
                if any(
                    tok in err_low
                    for tok in (
                        "response_format",
                        "json_object",
                        "unsupported",
                        "invalid_request",
                        "not support",
                        "400",
                        "422",
                        "badrequest",
                        "unprocessable",
                    )
                ):
                    response = client.chat.completions.create(
                        model=self.settings.model_name,
                        temperature=0.1,
                        messages=messages,
                    )
                else:
                    raise
            raw_content = response.choices[0].message.content or ""
            parsed_json = _extract_json_object(raw_content)
            raw_plan = _RawLLMOutput.model_validate(parsed_json)
        except Exception as exc:
            detail = f"{type(exc).__name__}"
            if self.settings.api_key and self.settings.api_key in str(exc):
                detail += "（已隐藏敏感信息）"
            return _offline_chinese_wizard(
                user_input,
                profile,
                self.registry,
                fallback_reason=f"外部/本地模型规划失败（{detail}），已安全降级为本地确定性规则引擎。",
                source_badge="规则引擎匹配（外部接口不可用，已离线降级）",
            )

        # Strict registry allowlist check (anti-hallucination gate)
        if raw_plan.recommended_protocol_id is None:
            return _build_unsupported_design_recommendation(
                "当前协议库未覆盖的研究设计",
                profile,
                planner_source="llm_ollama" if mode == "ollama" else "llm_openai",
                source_badge="本地零外泄模型规划" if mode == "ollama" else "云端大模型规划（仅传脱敏画像）",
                mode=mode,
                reason_override=raw_plan.reason
                or "大模型判定该研究需求超出当前 16 项已注册统计协议范围，已拦截以避免误用替代方法。",
            )
        if raw_plan.recommended_protocol_id not in self.registry:
            return _offline_chinese_wizard(
                user_input,
                profile,
                self.registry,
                fallback_reason=(
                    f"LLM 返回了未注册协议 ID「{raw_plan.recommended_protocol_id}」，"
                    "已被协议白名单拦截并安全降级为纯协议离线向导模式。"
                ),
            )

        # Sanitize all variable names against real non-sensitive columns
        valid_cols = {c.name for c in profile.columns}
        sensitive_cols = set(profile.sensitive_columns)

        dropped_cols: list[str] = []

        def _clean_col(name: str | None) -> str | None:
            if not name:
                return None
            if name in valid_cols and name not in sensitive_cols:
                return name
            dropped_cols.append(str(name))
            return None

        protocol = self.registry.get(raw_plan.recommended_protocol_id)
        source_tag: Literal["llm_ollama", "llm_openai"] = (
            "llm_ollama" if mode == "ollama" else "llm_openai"
        )
        alternatives = [
            p.id
            for p in self.registry.list()
            if p.id != protocol.id
            and p.id
            in {
                "table1_clinical_v1",
                "auto_group_comparison_v1",
                "chi_square_fisher_v1",
                "auto_correlation_v1",
                "logistic_regression_v1",
                "linear_regression_v1",
            }
        ][:3]

        cleaned_outcome = _clean_col(raw_plan.outcome)
        cleaned_group = _clean_col(raw_plan.group)
        cleaned_factor2 = _clean_col(raw_plan.factor2)
        cleaned_paired_by = _clean_col(raw_plan.paired_by)
        cleaned_predictors: list[str] = []
        for c in raw_plan.predictors:
            if c in valid_cols and c not in sensitive_cols:
                cleaned_predictors.append(c)
            elif c:
                dropped_cols.append(str(c))
        cleaned_variables: list[str] = []
        for c in raw_plan.variables:
            if c in valid_cols and c not in sensitive_cols:
                cleaned_variables.append(c)
            elif c:
                dropped_cols.append(str(c))

        # Normalize role conventions across real-world LLM outputs
        if protocol.id in {
            "auto_correlation_v1",
            "pearson_correlation_v1",
            "spearman_correlation_v1",
        }:
            if not cleaned_outcome and len(cleaned_predictors) >= 2:
                cleaned_outcome = cleaned_predictors[1]
                cleaned_predictors = [cleaned_predictors[0]]
        elif protocol.id == "table1_clinical_v1":
            cleaned_outcome = None
            if cleaned_group:
                cleaned_variables = [v for v in cleaned_variables if v != cleaned_group]

        defaults = _infer_default_v11_params(
            protocol.id, profile, cleaned_group, cleaned_outcome, cleaned_predictors, user_input
        )
        col_map = {c.name: c for c in profile.columns}

        eff_alpha = defaults["alpha"]
        if raw_plan.alpha is not None and 0.0001 <= float(raw_plan.alpha) <= 0.20:
            eff_alpha = float(raw_plan.alpha)

        eff_alt: Literal["two-sided", "less", "greater"] = defaults["alternative"]
        if (
            raw_plan.alternative
            and raw_plan.alternative.strip().lower() in {"two-sided", "less", "greater"}
            and _allows_one_sided(protocol.id, profile, cleaned_group)
        ):
            eff_alt = raw_plan.alternative.strip().lower()  # type: ignore[assignment]

        eff_ci = (
            round(max(0.5, 1.0 - 2.0 * eff_alpha), 4)
            if eff_alt in {"less", "greater"}
            else round(1.0 - eff_alpha, 4)
        )
        explicit_ci_requested = bool(_EXPLICIT_CI_RE.search(user_input or ""))
        if raw_plan.ci_level is not None and 0.50 <= float(raw_plan.ci_level) < 1.0:
            if eff_alt == "two-sided" or explicit_ci_requested:
                eff_ci = float(raw_plan.ci_level)

        eff_pos = defaults["positive_label"]
        cand_pos = raw_plan.positive_label or raw_plan.positive_event
        if cand_pos and cleaned_outcome in col_map:
            cats = col_map[cleaned_outcome].categories or []
            if str(cand_pos) in cats:
                eff_pos = str(cand_pos)

        eff_refs = dict(defaults["reference_levels"])
        for k, v in (raw_plan.reference_levels or {}).items():
            if k in col_map and k not in sensitive_cols:
                cats = col_map[k].categories or []
                if str(v) in cats:
                    eff_refs[k] = str(v)

        eff_scales = dict(defaults["scales"])
        for k, v in (raw_plan.scales or {}).items():
            if k in col_map and k not in sensitive_cols and str(v) in {"continuous", "nominal", "ordinal"}:
                eff_scales[k] = str(v)

        eff_reason = raw_plan.reason or f"AI 规划已匹配协议 {protocol.id}，请人工复核变量后执行。"
        if _HALLUCINATED_STAT_RE.search(eff_reason):
            eff_reason += "（注：所有具体统计量与 P 值均须以 Python/R 双引擎计算结果为准。）"
        if mode == "ollama":
            src_badge = "本地零外泄模型规划"
        elif _is_local_url(self.settings.api_base_url):
            src_badge = "本地代理端点规划（仅传脱敏画像）"
        else:
            src_badge = "云端大模型规划（仅传脱敏画像）"

        missing_roles = _missing_required_roles(
            protocol.id,
            cleaned_group,
            cleaned_outcome,
            cleaned_factor2,
            cleaned_paired_by,
            cleaned_predictors,
        )
        final_status: Literal["ready", "needs_more_info"] = "needs_more_info" if missing_roles else "ready"
        fallback_parts: list[str] = []
        if dropped_cols:
            uniq_dropped = list(dict.fromkeys(dropped_cols))
            fallback_parts.append(f"已拦截不存在或敏感列名：{'、'.join(uniq_dropped)}")
        if missing_roles:
            fallback_parts.append(f"缺少必需变量：{'、'.join(missing_roles)}，请在专家抽屉补选后再执行")
        final_fallback = "；".join(fallback_parts)

        return ClinicalPlanRecommendation(
            status=final_status,
            planner_source=source_tag,
            fallback_reason=final_fallback,
            recommended_protocol_id=protocol.id,
            protocol_title_zh=str(protocol.parameters.get("title_zh", protocol.id)),
            outcome=cleaned_outcome,
            group=cleaned_group,
            factor2=cleaned_factor2,
            paired_by=cleaned_paired_by,
            predictors=cleaned_predictors,
            variables=cleaned_variables,
            reason=eff_reason,
            rationale_zh=eff_reason,
            alpha=eff_alpha,
            ci_level=eff_ci,
            alternative=eff_alt,
            positive_label=eff_pos,
            positive_event=eff_pos,
            reference_levels=eff_refs,
            scales=eff_scales,
            source_badge=src_badge,
            assumptions_to_check=_protocol_assumptions(protocol),
            alternatives=alternatives,
            confidence=raw_plan.confidence,
            requires_human_review=True,
            privacy_audit=privacy_audit,
        )

    def test_connection(self) -> dict[str, Any]:
        if self.settings.mode == "offline":
            return {
                "ok": True,
                "mode": "offline",
                "probe_method": "offline",
                "latency_ms": 0,
                "normalized_base_url": normalize_api_base_url(self.settings.api_base_url),
                "message": "当前为纯协议离线模式，无需连接外部大模型。",
                "models": [],
            }

        base_url = normalize_api_base_url(self.settings.api_base_url)
        api_key = sanitize_api_key(self.settings.api_key)
        headers: dict[str, str] = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        def _redact(text: str) -> str:
            if api_key and api_key in text:
                return text.replace(api_key, "***")
            return text

        t0 = time.perf_counter()
        models_err: Exception | None = None
        models_status: int | None = None

        # Probe 1: GET {base_url}/models
        try:
            with httpx.Client(trust_env=not _is_local_url(base_url), timeout=10.0) as http_c:
                resp = http_c.get(f"{base_url}/models", headers=headers)
            models_status = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                raw_items = (
                    data.get("data", [])
                    if isinstance(data, dict)
                    else (data if isinstance(data, list) else [])
                )
                seen_models: list[str] = []
                for item in raw_items:
                    mid = (
                        str(item.get("id", "")).strip()
                        if isinstance(item, dict)
                        else (str(item).strip() if isinstance(item, str) else "")
                    )
                    if mid and mid not in seen_models:
                        seen_models.append(mid)
                    if len(seen_models) >= 30:
                        break
                if seen_models:
                    latency_ms = int(round((time.perf_counter() - t0) * 1000))
                    in_list = self.settings.model_name in seen_models
                    tip = (
                        f"当前模型 {self.settings.model_name} 可用。"
                        if in_list
                        else f"提示：列表中未见 {self.settings.model_name}，可在下方点击切换模型。"
                    )
                    return {
                        "ok": True,
                        "mode": self.settings.mode,
                        "probe_method": "models",
                        "latency_ms": latency_ms,
                        "normalized_base_url": base_url,
                        "message": f"端点连通正常（延迟 {latency_ms} ms，检测到 {len(seen_models)} 个模型）。{tip}",
                        "models": seen_models,
                    }
        except Exception as exc:
            models_err = exc

        # Probe 2: Fallback POST {base_url}/chat/completions for endpoints hiding /models
        t1 = time.perf_counter()
        try:
            client = self._create_client()
            resp = client.chat.completions.create(
                model=self.settings.model_name,
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=8,
                temperature=0,
            )
            choices = getattr(resp, "choices", None)
            if choices:
                latency_ms = int(round((time.perf_counter() - t1) * 1000))
                return {
                    "ok": True,
                    "mode": self.settings.mode,
                    "probe_method": "chat_completions",
                    "latency_ms": latency_ms,
                    "normalized_base_url": base_url,
                    "message": (
                        "对话接口连通正常（该 OpenAI 兼容网关未开放 /models 列表，"
                        f"已通过实际对话探测验证，延迟 {latency_ms} ms）。"
                    ),
                    "models": [self.settings.model_name],
                }
            raise ValueError("对话接口返回为空，未包含 choices。")
        except Exception as chat_exc:
            latency_ms = int(round((time.perf_counter() - t0) * 1000))
            err_msg = _redact(f"{type(chat_exc).__name__}: {chat_exc}")
            err_low = err_msg.lower()
            if "401" in err_low or "403" in err_low or "unauthorized" in err_low or "invalid api key" in err_low or models_status in {401, 403}:
                hint = "鉴权失败（401/403）：请检查 API_KEY 是否有效或余额是否充足。"
            elif "404" in err_low or "not found" in err_low or "model" in err_low and "exist" in err_low:
                hint = "地址或模型不存在（404）：请确认 API_BASE_URL 与 MODEL_NAME 是否匹配服务端支持列表。"
            elif "timeout" in err_low or "timed out" in err_low:
                hint = "连接超时：请检查网络/代理或服务端是否稳定。"
            elif "json" in err_low or "expecting value" in err_low:
                hint = "返回内容不是合法 JSON：请确认填写的是 OpenAI 兼容 API 地址而非网页地址。"
            elif models_err is not None and "connect" in str(models_err).lower():
                hint = "无法连接到目标地址：请检查域名、端口或本机 Ollama 是否已启动。"
            else:
                hint = "端点探测失败，请检查地址、密钥与模型名称。"
            return {
                "ok": False,
                "mode": self.settings.mode,
                "probe_method": "failed",
                "latency_ms": latency_ms,
                "normalized_base_url": base_url,
                "message": f"{hint}（详情：{err_msg[:220]}）",
                "models": [],
            }


def confirm_clinical_plan(
    recommendation: ClinicalPlanRecommendation,
    *,
    data: pd.DataFrame,
    final_protocol_id: str | None = None,
    outcome: str | None = None,
    group: str | None = None,
    factor2: str | None = None,
    paired_by: str | None = None,
    predictors: Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    categorical_vars: Sequence[str] | None = None,
    positive_label: str | None = None,
    alpha: float | None = None,
    ci_level: float | None = None,
    alternative: Literal["two-sided", "less", "greater"] = "two-sided",
    reference_label: str | None = None,
    reference_levels: dict[str, str] | None = None,
    scale_overrides: dict[str, str] | None = None,
    review_reason: str = "",
    reviewer: str = "human",
    registry: ProtocolRegistry | None = None,
) -> tuple[PlanReview, AnalysisRequest]:
    """Human-in-the-loop gate confirming or overriding a plan before execution."""
    registry = registry or ProtocolRegistry.load_clinical()
    rec_id = recommendation.recommended_protocol_id
    chosen_id = final_protocol_id or rec_id
    if not chosen_id:
        raise ValueError("必须指定有效的协议 ID。")
    # Enforce registry allowlist
    registry.get(chosen_id)

    action = (
        ReviewAction.ACCEPT
        if (rec_id is not None and chosen_id == rec_id)
        else ReviewAction.OVERRIDE
    )
    review = PlanReview(
        recommended_protocol_id=rec_id or chosen_id,
        final_protocol_id=chosen_id,
        action=action,
        reason=review_reason,
        reviewer=reviewer,
        reviewed_at=datetime.now(timezone.utc),
    )

    resolved_outcome = outcome if outcome is not None else (recommendation.outcome or "")
    resolved_group = group if group is not None else recommendation.group
    resolved_factor2 = factor2 if factor2 is not None else recommendation.factor2
    resolved_paired = paired_by if paired_by is not None else recommendation.paired_by
    resolved_preds = tuple(predictors) if predictors is not None else tuple(recommendation.predictors)
    resolved_vars = tuple(variables) if variables is not None else tuple(recommendation.variables)
    resolved_cats = tuple(categorical_vars or ())

    request = AnalysisRequest(
        protocol_id=chosen_id,
        data=data,
        outcome=resolved_outcome,
        group=resolved_group,
        factor2=resolved_factor2,
        paired_by=resolved_paired,
        predictors=resolved_preds,
        alpha=alpha,
        variables=resolved_vars,
        categorical_vars=resolved_cats,
        positive_label=positive_label,
        ci_level=ci_level,
        alternative=alternative,
        reference_label=reference_label,
        reference_levels=dict(reference_levels or {}),
        scale_overrides=dict(scale_overrides or {}),
    )
    return review, request
