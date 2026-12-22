"""REST API routes for the clinical research statistics web platform."""

from __future__ import annotations

import re
import math
import subprocess
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

import numpy as np
import pandas as pd
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ..audit.records import AuditWriter, canonical_dataset_hash, create_analysis_record
from ..branding import get_branding
from ..engine import (
    AnalysisRequest,
    InvalidAnalysisInputError,
    REngineError,
    is_r_available,
    python_engine_info,
    run_analysis,
)
from ..engine.r_engine import find_rscript
from ..figures import FigureKind, FigureRequest, render_analysis_figure
from ..io import DataLoadError, load_clinical_dataset, profile_dataset
from ..planner import (
    ClinicalAIPlanner,
    ClinicalPlanRecommendation,
    LLMSettings,
    confirm_clinical_plan,
    generate_suggested_analyses,
    normalize_api_base_url,
    sanitize_api_key,
    save_llm_settings,
)
from ..privacy.masking import mask_columns, mask_identifiers
from ..protocols import ProtocolRegistry
from ..reporting import (
    build_three_line_table_data,
    create_export_bundle,
    export_docx_report,
    generate_chinese_narrative,
    render_audit_markdown,
)
from ..validation import cross_validate
from .schemas import (
    AnalysisExecuteRequest,
    LLMSettingsUpdateRequest,
    MissingCodesUpdateRequest,
    PlanRecommendRequest,
    PrivacyToggleRequest,
    ScaleOverridesUpdateRequest,
)
from .store import AnalysisRunSession, DatasetSession, SessionStore


router = APIRouter(prefix="/api")

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEMO_CSV = _REPO_ROOT / "examples" / "clinical_demo" / "nursing_intervention_demo.csv"
_CLINICAL_CORE_IDS = {
    "table1_clinical_v1",
    "auto_group_comparison_v1",
    "chi_square_fisher_v1",
    "auto_correlation_v1",
    "logistic_regression_v1",
}
_DUAL_ENGINE_UNSUPPORTED = {"table_one"}
_R_VERSION_CACHE: dict[str, Any] = {}


def _get_store(request: Request) -> SessionStore:
    return request.app.state.store


def _detect_r_info() -> dict[str, Any]:
    if not is_r_available():
        return {"available": False, "rscript_path": None, "version": None}
    if "info" in _R_VERSION_CACHE:
        return _R_VERSION_CACHE["info"]
    rscript = find_rscript()
    version = None
    try:
        proc = subprocess.run(
            [rscript, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip().splitlines()
        if raw:
            version = raw[0]
    except Exception:
        version = None
    info = {"available": True, "rscript_path": rscript, "version": version}
    _R_VERSION_CACHE["info"] = info
    return info


def _mask_api_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}…{key[-4:]}"


def _serialize_llm_settings(settings: LLMSettings) -> dict[str, Any]:
    return {
        "mode": settings.mode,
        "api_base_url": settings.api_base_url,
        "model_name": settings.model_name,
        "timeout_seconds": settings.timeout_seconds,
        "api_key_configured": bool(settings.api_key),
        "api_key_masked": _mask_api_key(settings.api_key),
    }


def _safe_json_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(v, (np.integer, int)):
        return int(v)
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, float) and math.isnan(v):
        return None
    if pd.isna(v):
        return None
    return str(v) if not isinstance(v, (str, int, float, bool)) else v


def _preview_rows(df: pd.DataFrame, limit: int = 10) -> list[dict[str, Any]]:
    rows = []
    for _, row in df.head(limit).iterrows():
        rows.append({str(col): _safe_json_value(row[col]) for col in df.columns})
    return rows


def _serialize_dataset(session: DatasetSession) -> dict[str, Any]:
    return {
        "dataset_id": session.dataset_id,
        "filename": session.filename,
        "file_format": session.file_format,
        "encoding": session.encoding,
        "dataset_hash": session.dataset_hash,
        "row_count": int(session.active_df.shape[0]),
        "col_count": int(session.active_df.shape[1]),
        "columns": [str(c) for c in session.active_df.columns],
        "variable_labels": session.variable_labels,
        "cleaning_report": session.cleaning_report,
        "warnings": session.warnings,
        "profile": session.profile.model_dump(),
        "preview_rows": _preview_rows(session.active_df, limit=20),
        "privacy_applied": session.privacy_applied,
        "privacy_mode": session.privacy_mode,
        "masked_columns": session.masked_columns,
        "scale_overrides": dict(session.scale_overrides),
        "suggested_analyses": generate_suggested_analyses(session.profile),
    }


def _parse_missing_codes_str(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    return [tok.strip() for tok in re.split(r"[,，;\s]+", raw.strip()) if tok.strip()]


def _register_loaded_dataset(
    store: SessionStore,
    loaded,
    *,
    raw_source_bytes: bytes | None = None,
    raw_source_path: Path | None = None,
) -> DatasetSession:
    ds_id = uuid.uuid4().hex[:12]
    prof = profile_dataset(
        loaded.data,
        variable_labels=loaded.variable_labels,
        cleaning_report=loaded.cleaning_report,
    )
    ds_hash = canonical_dataset_hash(loaded.data)
    session = DatasetSession(
        dataset_id=ds_id,
        filename=loaded.filename,
        file_format=loaded.file_format,
        encoding=loaded.encoding,
        raw_df=loaded.data.copy(),
        active_df=loaded.data.copy(),
        variable_labels=loaded.variable_labels,
        value_labels=loaded.value_labels,
        cleaning_report=loaded.cleaning_report,
        warnings=list(loaded.warnings) + list(prof.warnings),
        profile=prof,
        dataset_hash=ds_hash,
        raw_source_bytes=raw_source_bytes,
        raw_source_path=raw_source_path,
    )
    store.put_dataset(session)
    return session


def _get_dataset_or_404(store: SessionStore, dataset_id: str) -> DatasetSession:
    session = store.datasets.get(dataset_id)
    if session is None:
        raise HTTPException(status_code=404, detail="数据集会话不存在或已过期，请重新导入。")
    return session


def _try_render_figure(
    run_id: str,
    run_dir: Path,
    request: AnalysisRequest,
    result,
) -> dict[str, Path]:
    method = result.method
    df = request.data
    fig_req: FigureRequest | None = None
    title: str | None = None

    if method in {
        "auto_group_comparison",
        "independent_t_test",
        "paired_t_test",
        "one_way_anova",
        "mann_whitney_u",
        "kruskal_wallis",
    } and request.group and request.outcome:
        sub = df[[request.group, request.outcome]].copy()
        sub[request.outcome] = pd.to_numeric(sub[request.outcome], errors="coerce")
        sub = sub.dropna()
        if len(sub) >= 2:
            sub[request.group] = sub[request.group].astype(str)
            fig_req = FigureRequest(
                kind=FigureKind.BOXPLOT,
                data=sub,
                group=request.group,
                y=request.outcome,
                analysis_result=result,
                analysis_id=run_id,
                dpi=300,
            )
            title = f"不同{request.group}的{request.outcome}分布比较"
            alt_val = str(result.parameters.get("alternative", "two-sided")).lower()
            if alt_val in {"less", "greater"}:
                tgt = result.metadata.get("target_group") or "目标组"
                ref = result.metadata.get("reference_group") or "参照组"
                op = ">" if alt_val == "greater" else "<"
                title += f"（单侧：{tgt} {op} {ref}）"
    elif method in {
        "auto_correlation",
        "pearson_correlation",
        "spearman_correlation",
        "linear_regression",
    } and request.predictors and request.outcome:
        x_col = request.predictors[0]
        sub = df[[x_col, request.outcome]].copy()
        sub[x_col] = pd.to_numeric(sub[x_col], errors="coerce")
        sub[request.outcome] = pd.to_numeric(sub[request.outcome], errors="coerce")
        sub = sub.dropna()
        if len(sub) >= 3:
            fig_req = FigureRequest(
                kind=FigureKind.SCATTER,
                data=sub,
                x=x_col,
                y=request.outcome,
                analysis_result=result,
                analysis_id=run_id,
                dpi=300,
            )
            title = f"{x_col} 与 {request.outcome} 散点回归图"
            tags: list[str] = []
            ci_lvl = float(result.parameters.get("ci_level", 0.95))
            ci_pct = int(round(ci_lvl * 100))
            if ci_pct != 95:
                tags.append(f"{ci_pct}% CI")
            alt_val = str(result.parameters.get("alternative", "two-sided")).lower()
            if alt_val == "greater":
                tags.append("单侧正相关")
            elif alt_val == "less":
                tags.append("单侧负相关")
            if tags:
                title += f"（{'，'.join(tags)}）"
    elif method == "logistic_regression" and result.statistics.get("coefficients"):
        ci_lvl = float(result.parameters.get("ci_level", 0.95))
        ci_pct = int(round(ci_lvl * 100))
        non_const = [k for k in result.statistics["coefficients"] if k != "const"]
        if non_const:
            fig_req = FigureRequest(
                kind=FigureKind.FOREST,
                data=df.head(1),
                analysis_result=result,
                analysis_id=run_id,
                width=7.4,
                height=max(3.6, 0.55 * len(non_const) + 1.8),
                dpi=300,
            )
            title = f"{request.outcome} 二元 Logistic 回归 OR 森林图（{ci_pct}% CI）"
    elif method == "chi_square_fisher" and request.group and request.outcome:
        sub = df[[request.group, request.outcome]].dropna()
        if len(sub) >= 2:
            sub = sub.copy()
            sub[request.group] = sub[request.group].astype(str)
            sub[request.outcome] = sub[request.outcome].astype(str)
            fig_req = FigureRequest(
                kind=FigureKind.BAR,
                data=sub,
                group=request.group,
                y=request.outcome,
                analysis_result=result,
                analysis_id=run_id,
                dpi=300,
            )
            title = f"不同{request.group}的{request.outcome}构成比比较"
    elif method == "table_one" and request.group:
        first_cont = next(
            (r["variable"] for r in result.statistics.get("rows", []) if r.get("var_type") == "continuous"),
            None,
        )
        if first_cont:
            sub = df[[request.group, first_cont]].copy()
            sub[first_cont] = pd.to_numeric(sub[first_cont], errors="coerce")
            sub = sub.dropna()
            if len(sub) >= 2:
                sub[request.group] = sub[request.group].astype(str)
                fig_req = FigureRequest(
                    kind=FigureKind.BOXPLOT,
                    data=sub,
                    group=request.group,
                    y=first_cont,
                    analysis_id=run_id,
                    dpi=300,
                )
                title = f"基线特征概览：{first_cont}（按{request.group}）"

    if fig_req is None:
        return {}
    return render_analysis_figure(
        fig_req,
        run_dir / "figures",
        export_png=True,
        cjk_font=True,
        title=title,
    )


def _content_disposition(filename: str) -> str:
    ascii_fallback = "export" + Path(filename).suffix
    encoded = quote(filename)
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


_PROTOCOL_CATALOG_META: dict[str, dict[str, Any]] = {
    "table1_clinical_v1": {
        "menu_group": "baseline",
        "title_zh": "临床基线特征表（Table 1）",
        "category": "基线描述",
        "description_zh": "按分组自动汇总连续变量（x̄±s 或 M[P25,P75]）、分类变量与等级资料（有序秩和检验），附组间比较 P 值。",
        "required_roles": ["group", "variables"],
        "supports_alternative": False,
        "alternative_note": "Table 1 为综合基线描述表，各指标默认执行双侧组间比较。",
        "supports_ci_level": False,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": False,
    },
    "descriptive_v1": {
        "menu_group": "baseline",
        "title_zh": "连续变量描述性统计",
        "category": "基线描述",
        "description_zh": "计算样本量、均值、标准差、标准误、自定义水平置信区间、中位数、四分位数及极值。",
        "required_roles": ["outcome"],
        "supports_alternative": False,
        "alternative_note": "描述性统计无假设检验方向。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "auto_group_comparison_v1": {
        "menu_group": "comparison",
        "title_zh": "定量资料自动防呆比较",
        "category": "组间比较",
        "description_zh": "强制前置正态性检验（n≤5000 Shapiro-Wilk / n>5000 Anderson-Darling）与 Levene 方差齐性检验，自动分流参数/非参数方法。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": True,
        "alternative_note": "仅 2 组比较时支持单侧检验方向；3 组及以上自动按双侧/全模型执行。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "independent_t_test_student_v1": {
        "menu_group": "comparison",
        "title_zh": "独立样本 Student t 检验",
        "category": "组间比较",
        "description_zh": "适用于两组正态分布且方差齐性的定量资料均值比较，输出 t 值、自由度、P 值与 Cohen's d。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": True,
        "alternative_note": "支持双侧及明确参照组方向的单侧检验。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "independent_t_test_welch_v1": {
        "menu_group": "comparison",
        "title_zh": "Welch 独立样本 t 检验",
        "category": "组间比较",
        "description_zh": "适用于两组正态分布但方差不齐的定量资料均值比较，自动执行 Welch-Satterthwaite 自由度校正。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": True,
        "alternative_note": "支持双侧及明确参照组方向的单侧检验。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "paired_t_test_v1": {
        "menu_group": "comparison",
        "title_zh": "配对样本 t 检验",
        "category": "组间比较",
        "description_zh": "适用于同源对象干预前后或配对设计的差值均值比较，前置检验差值正态性。",
        "required_roles": ["group", "paired_by", "outcome"],
        "supports_alternative": True,
        "alternative_note": "支持双侧及明确参照时点的单侧检验。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "mann_whitney_u_v1": {
        "menu_group": "comparison",
        "title_zh": "Mann-Whitney U 秩和检验",
        "category": "组间比较",
        "description_zh": "适用于两组偏态分布定量资料或等级资料的非参数比较，输出 U 统计量、P 值与秩双列相关 r。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": True,
        "alternative_note": "支持双侧及明确参照组方向的单侧检验。",
        "supports_ci_level": False,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "one_way_anova_tukey_v1": {
        "menu_group": "comparison",
        "title_zh": "单因素方差分析（ANOVA + Tukey）",
        "category": "组间比较",
        "description_zh": "适用于 3 组及以上正态且方差齐性定量资料比较，附 Tukey HSD 事后两两比较。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": False,
        "alternative_note": "单因素 F 检验为全模型检验，不支持单侧方向。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "kruskal_wallis_dunn_v1": {
        "menu_group": "comparison",
        "title_zh": "Kruskal-Wallis H 检验（+ Dunn）",
        "category": "组间比较",
        "description_zh": "适用于 3 组及以上偏态或方差不齐定量资料的非参数比较，附 Dunn（Holm 校正）事后比较。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": False,
        "alternative_note": "Kruskal-Wallis H 检验为全模型检验，不支持单侧方向。",
        "supports_ci_level": False,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "two_way_anova_v1": {
        "menu_group": "comparison",
        "title_zh": "双因素方差分析（Type III SS）",
        "category": "组间比较",
        "description_zh": "评估两个分类因子的主效应及交互效应，默认采用 Type III 平方和分解（适配非均衡设计）。",
        "required_roles": ["group", "factor2", "outcome"],
        "supports_alternative": False,
        "alternative_note": "双因素 F 检验为全模型检验，不支持单侧方向。",
        "supports_ci_level": False,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "chi_square_fisher_v1": {
        "menu_group": "contingency",
        "title_zh": "列联表卡方 / Fisher 精确检验",
        "category": "分类检验",
        "description_zh": "依据样本量与最小理论频数自动切换 Pearson χ²、Yates 连续性校正 χ² 或 Fisher 精确检验，输出 Cramér's V。",
        "required_roles": ["group", "outcome"],
        "supports_alternative": False,
        "alternative_note": "列联表独立性检验默认执行双侧检验。",
        "supports_ci_level": False,
        "supports_positive_label": True,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "auto_correlation_v1": {
        "menu_group": "correlation_regression",
        "title_zh": "自动相关分析（Pearson / Spearman）",
        "category": "相关与回归",
        "description_zh": "强制先对双变量执行正态性检验，自动分流 Pearson 积矩相关或 Spearman 等级相关。",
        "required_roles": ["outcome", "predictors"],
        "supports_alternative": True,
        "alternative_note": "支持双侧（r≠0）、单侧正相关（r>0）及单侧负相关（r<0）。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "pearson_correlation_v1": {
        "menu_group": "correlation_regression",
        "title_zh": "Pearson 积矩相关分析",
        "category": "相关与回归",
        "description_zh": "适用于双变量正态分布线性相关程度评估，输出相关系数 r 与 P 值。",
        "required_roles": ["outcome", "predictors"],
        "supports_alternative": True,
        "alternative_note": "支持双侧（r≠0）、单侧正相关（r>0）及单侧负相关（r<0）。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "spearman_correlation_v1": {
        "menu_group": "correlation_regression",
        "title_zh": "Spearman 等级相关分析",
        "category": "相关与回归",
        "description_zh": "适用于偏态定量或等级资料单调相关评估，输出秩相关系数 ρ 与 P 值。",
        "required_roles": ["outcome", "predictors"],
        "supports_alternative": True,
        "alternative_note": "支持双侧（ρ≠0）、单侧正相关（ρ>0）及单侧负相关（ρ<0）。",
        "supports_ci_level": False,
        "supports_positive_label": False,
        "supports_reference_levels": False,
        "dual_engine": True,
    },
    "linear_regression_v1": {
        "menu_group": "correlation_regression",
        "title_zh": "线性回归分析（OLS）",
        "category": "相关与回归",
        "description_zh": "单因素或多因素普通最小二乘回归，支持分类协变量哑变量编码、参照水平指定及自定义置信区间。",
        "required_roles": ["outcome", "predictors"],
        "supports_alternative": False,
        "alternative_note": "回归系数 Wald/t 检验与整体 F 检验默认采用双侧检验。",
        "supports_ci_level": True,
        "supports_positive_label": False,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
    "logistic_regression_v1": {
        "menu_group": "correlation_regression",
        "title_zh": "二元 Logistic 回归分析",
        "category": "相关与回归",
        "description_zh": "二分类结局危险因素多因素建模，输出 β、SE、Wald z、OR 及自定义置信区间（支持指定阳性结局与多协变量参照组）。",
        "required_roles": ["outcome", "predictors"],
        "supports_alternative": False,
        "alternative_note": "回归系数 Wald z 与似然比检验默认采用双侧检验。",
        "supports_ci_level": True,
        "supports_positive_label": True,
        "supports_reference_levels": True,
        "dual_engine": True,
    },
}


@router.get("/branding")
def branding_info() -> dict[str, Any]:
    return get_branding().model_dump()


@router.get("/system/info")
def system_info(request: Request) -> dict[str, Any]:
    store = _get_store(request)
    branding = get_branding()
    py_info = python_engine_info()
    r_info = _detect_r_info()
    return {
        "branding": branding.model_dump(),
        "python_engine": py_info.model_dump(),
        "r_engine": r_info,
        "nist_certified": True,
        "nist_reference": "NIST StRD norris (rel tol ≤ 1e-10)",
        "llm_settings": _serialize_llm_settings(store.llm_settings),
        "privacy_status": store.llm_settings.privacy_status(),
    }


@router.get("/protocols")
def list_protocols() -> dict[str, Any]:
    registry = ProtocolRegistry.load_clinical()
    items = []
    for p in registry.list():
        meta = _PROTOCOL_CATALOG_META.get(p.id, {})
        items.append(
            {
                "id": p.id,
                "method": p.method.value,
                "title_zh": str(meta.get("title_zh", p.parameters.get("title_zh", p.id))),
                "category": str(meta.get("category", p.parameters.get("category", "经典 V1 协议"))),
                "menu_group": str(meta.get("menu_group", "comparison")),
                "description": str(meta.get("description_zh", p.description)),
                "normality_checked": p.assumptions.normality_checked,
                "variance": p.assumptions.variance.value,
                "posthoc": p.posthoc.value,
                "effect_size": p.effect_size.value,
                "alpha": p.alpha,
                "required_roles": list(meta.get("required_roles", ["outcome"])),
                "supports_alternative": bool(meta.get("supports_alternative", False)),
                "alternative_note": str(meta.get("alternative_note", "")),
                "supports_ci_level": bool(meta.get("supports_ci_level", True)),
                "supports_positive_label": bool(meta.get("supports_positive_label", False)),
                "supports_reference_levels": bool(meta.get("supports_reference_levels", False)),
                "dual_engine": bool(
                    meta.get(
                        "dual_engine",
                        p.parameters.get(
                            "dual_engine", p.method.value not in _DUAL_ENGINE_UNSUPPORTED
                        ),
                    )
                ),
                "is_clinical_core": p.id in _CLINICAL_CORE_IDS,
            }
        )
    group_order = {"baseline": 0, "comparison": 1, "contingency": 2, "correlation_regression": 3}
    items.sort(
        key=lambda x: (
            group_order.get(x["menu_group"], 9),
            0 if x["is_clinical_core"] else 1,
            x["id"],
        )
    )
    return {"protocols": items, "total": len(items)}


@router.post("/datasets/upload")
async def upload_dataset(
    request: Request,
    file: UploadFile = File(...),
    treat_999_as_missing: bool = Form(False),
    custom_missing_codes: str = Form(""),
) -> dict[str, Any]:
    store = _get_store(request)
    raw = await file.read()
    max_upload_bytes = 50 * 1024 * 1024
    if len(raw) > max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail="上传文件超过 50 MB 上限，请抽样或拆分后再导入。",
        )
    filename = file.filename or "dataset.csv"
    codes = _parse_missing_codes_str(custom_missing_codes)
    loaded = load_clinical_dataset(
        raw,
        filename=filename,
        treat_999_as_missing=treat_999_as_missing,
        custom_missing_codes=codes,
    )
    session = _register_loaded_dataset(store, loaded, raw_source_bytes=raw)
    return _serialize_dataset(session)


@router.post("/datasets/demo")
def load_demo_dataset(request: Request) -> dict[str, Any]:
    store = _get_store(request)
    if not _DEMO_CSV.is_file():
        raise HTTPException(
            status_code=404,
            detail="未找到内置临床护理模拟演示数据集，请运行 examples/clinical_demo/generate_demo_data.py。",
        )
    loaded = load_clinical_dataset(_DEMO_CSV, treat_999_as_missing=False)
    session = _register_loaded_dataset(store, loaded, raw_source_path=_DEMO_CSV)
    return _serialize_dataset(session)


@router.post("/datasets/{dataset_id}/missing-codes")
def update_dataset_missing_codes(
    dataset_id: str,
    payload: MissingCodesUpdateRequest,
    request: Request,
) -> dict[str, Any]:
    store = _get_store(request)
    session = _get_dataset_or_404(store, dataset_id)
    if session.raw_source_bytes is not None:
        source: Any = session.raw_source_bytes
    elif session.raw_source_path is not None:
        source = session.raw_source_path
    else:
        raise HTTPException(status_code=400, detail="当前会话未保留原始文件，请重新上传后再应用缺失码清洗。")

    codes = [c.strip() for c in payload.codes if c and c.strip()] if payload.enabled else []
    loaded = load_clinical_dataset(
        source,
        filename=session.filename,
        treat_999_as_missing=False,
        custom_missing_codes=codes,
    )
    session.raw_df = loaded.data.copy()
    if session.privacy_applied and session.masked_columns:
        valid_cols = [c for c in session.masked_columns if c in session.raw_df.columns]
        if session.privacy_mode == "hash":
            session.active_df = mask_identifiers(session.raw_df, valid_cols, salt=store.hash_salt)
        else:
            session.active_df = mask_columns(session.raw_df, valid_cols, replacement="[已脱敏]")
    else:
        session.active_df = session.raw_df.copy()
    session.cleaning_report = loaded.cleaning_report
    session.dataset_hash = canonical_dataset_hash(session.active_df)
    session.profile = profile_dataset(
        session.active_df,
        variable_labels=session.variable_labels,
        cleaning_report=session.cleaning_report,
    )
    session.warnings = list(loaded.warnings) + list(session.profile.warnings)
    return _serialize_dataset(session)


@router.post("/datasets/{dataset_id}/privacy")
def toggle_dataset_privacy(
    dataset_id: str,
    payload: PrivacyToggleRequest,
    request: Request,
) -> dict[str, Any]:
    store = _get_store(request)
    session = _get_dataset_or_404(store, dataset_id)

    if not payload.enabled:
        session.active_df = session.raw_df.copy()
        session.privacy_applied = False
        session.masked_columns = []
    else:
        target_cols = payload.columns or list(session.profile.sensitive_columns)
        valid_cols = [c for c in target_cols if c in session.raw_df.columns]
        if valid_cols:
            if payload.mode == "hash":
                session.active_df = mask_identifiers(
                    session.raw_df, valid_cols, salt=store.hash_salt
                )
            else:
                session.active_df = mask_columns(
                    session.raw_df, valid_cols, replacement="[已脱敏]"
                )
            session.privacy_applied = True
            session.privacy_mode = payload.mode
            session.masked_columns = valid_cols
        else:
            session.active_df = session.raw_df.copy()
            session.privacy_applied = False
            session.masked_columns = []

    session.dataset_hash = canonical_dataset_hash(session.active_df)
    session.profile = profile_dataset(
        session.active_df,
        variable_labels=session.variable_labels,
        cleaning_report=session.cleaning_report,
    )
    return _serialize_dataset(session)


@router.post("/datasets/{dataset_id}/scales")
def update_dataset_scales(
    dataset_id: str,
    payload: ScaleOverridesUpdateRequest,
    request: Request,
) -> dict[str, Any]:
    store = _get_store(request)
    session = _get_dataset_or_404(store, dataset_id)
    valid_cols = set(session.active_df.columns)
    session.scale_overrides = {
        k: v for k, v in payload.scale_overrides.items() if k in valid_cols
    }
    return _serialize_dataset(session)


@router.post("/planner/recommend")
def recommend_plan(payload: PlanRecommendRequest, request: Request) -> dict[str, Any]:
    store = _get_store(request)
    session = _get_dataset_or_404(store, payload.dataset_id)
    registry = ProtocolRegistry.load_clinical()
    planner = ClinicalAIPlanner(registry=registry, settings=store.llm_settings)
    # CRITICAL PRIVACY INVARIANT: pass ONLY aggregate profile, NEVER raw rows!
    recommendation = planner.recommend(payload.user_input, session.profile)
    return recommendation.model_dump()


@router.post("/analysis/execute")
def execute_analysis(payload: AnalysisExecuteRequest, request: Request) -> dict[str, Any]:
    store = _get_store(request)
    session = _get_dataset_or_404(store, payload.dataset_id)
    registry = ProtocolRegistry.load_clinical()

    rec = ClinicalPlanRecommendation(
        status="ready",
        planner_source="offline_wizard",
        recommended_protocol_id=payload.recommended_protocol_id or payload.final_protocol_id,
        outcome=payload.outcome or None,
        group=payload.group,
        factor2=payload.factor2,
        paired_by=payload.paired_by,
        predictors=payload.predictors,
        variables=payload.variables,
    )
    merged_scales = dict(session.scale_overrides)
    merged_scales.update(payload.scale_overrides or {})
    merged_refs = dict(payload.reference_levels or {})
    if payload.reference_label and payload.group and payload.group not in merged_refs:
        merged_refs[payload.group] = payload.reference_label

    proto_meta = _PROTOCOL_CATALOG_META.get(payload.final_protocol_id, {})
    req_alt = (payload.alternative or "two-sided").strip().lower().replace("_", "-")
    effective_alt = req_alt
    api_warnings: list[str] = []
    if req_alt != "two-sided" and not proto_meta.get("supports_alternative", False):
        effective_alt = "two-sided"
        title_zh = proto_meta.get("title_zh", payload.final_protocol_id)
        api_warnings.append(f"协议「{title_zh}」不支持单侧检验方向，已自动按双侧/全模型执行。")

    review, analysis_req = confirm_clinical_plan(
        rec,
        data=session.active_df,
        final_protocol_id=payload.final_protocol_id,
        outcome=payload.outcome,
        group=payload.group or None,
        factor2=payload.factor2 or None,
        paired_by=payload.paired_by or None,
        predictors=payload.predictors,
        variables=payload.variables,
        categorical_vars=payload.categorical_vars,
        positive_label=payload.positive_label or None,
        alpha=payload.alpha,
        ci_level=payload.ci_level,
        alternative=effective_alt,
        reference_label=payload.reference_label or None,
        reference_levels=merged_refs,
        scale_overrides=merged_scales,
        review_reason=payload.review_reason,
        registry=registry,
    )

    py_result = run_analysis(analysis_req, registry=registry)
    if api_warnings:
        py_result = py_result.model_copy(
            update={"warnings": [*api_warnings, *list(py_result.warnings)]}
        )
    run_id = uuid.uuid4().hex[:12]
    run_dir = store.run_dir(run_id)

    cross_summary: dict[str, Any] | None = None
    if payload.cross_validate_r:
        if py_result.method in _DUAL_ENGINE_UNSUPPORTED:
            cross_summary = {
                "enabled": True,
                "r_available": is_r_available(),
                "supported": False,
                "passed": None,
                "message": "Table 1 综合汇总表由 Python 引擎执行；其单指标检验可通过「自动防呆比较」或「卡方/Fisher」协议进行 R 双引擎交叉验证。",
                "total_comparisons": 0,
                "comparisons": [],
            }
        elif not is_r_available():
            cross_summary = {
                "enabled": True,
                "r_available": False,
                "supported": True,
                "passed": None,
                "message": "未检测到本地 R 环境（Rscript），当前仅运行 Python 单引擎。安装 R 4.x 与 jsonlite/car 后可自动启用双引擎交叉验证。",
                "total_comparisons": 0,
                "comparisons": [],
            }
        else:
            try:
                report = cross_validate(analysis_req, registry=registry, python_result=py_result)
            except REngineError as exc:
                fallback_msg = f"R 执行失败，已回退 Python 单引擎（{exc}）"
                py_result = py_result.model_copy(
                    update={"warnings": [*list(py_result.warnings), fallback_msg]}
                )
                cross_summary = {
                    "enabled": True,
                    "r_available": True,
                    "supported": True,
                    "passed": None,
                    "fallback_to_python": True,
                    "message": fallback_msg,
                    "total_comparisons": 0,
                    "comparisons": [],
                }
            else:
                max_rel = 0.0
                max_p_abs = 0.0
                comp_items = []
                for c in report.comparisons:
                    diff_text = c.detail
                    if c.python_value is not None and c.r_value is not None:
                        if c.kind.value == "p_value":
                            max_p_abs = max(max_p_abs, abs(c.python_value - c.r_value))
                        else:
                            scale = max(abs(c.python_value), abs(c.r_value), 1e-300)
                            max_rel = max(max_rel, abs(c.python_value - c.r_value) / scale)
                    comp_items.append(
                        {
                            "path": c.path,
                            "python_value": _safe_json_value(c.python_value),
                            "r_value": _safe_json_value(c.r_value),
                            "kind": c.kind.value,
                            "passed": c.passed,
                            "detail": diff_text,
                        }
                    )
                cross_summary = {
                    "enabled": True,
                    "r_available": True,
                    "supported": True,
                    "passed": report.passed,
                    "r_version": report.r_result.engine.version,
                    "total_comparisons": len(report.comparisons),
                    "failed_count": len(report.failed_comparisons),
                    "max_continuous_rel_diff": max_rel,
                    "max_pvalue_abs_diff": max_p_abs,
                    "max_diff_text": f"连续量最大相对误差 {max_rel:.2e}，P 值最大绝对误差 {max_p_abs:.2e}",
                    "comparisons": comp_items[:30],
                }

    table_data = build_three_line_table_data(py_result)
    narrative = generate_chinese_narrative(py_result, cross_engine_summary=cross_summary)

    figure_paths: dict[str, Path] = {}
    if payload.generate_figure:
        try:
            figure_paths = _try_render_figure(run_id, run_dir, analysis_req, py_result)
        except Exception as exc:
            py_result.warnings.append(f"图表生成已跳过：{exc}")

    record = create_analysis_record(
        request=analysis_req,
        result=py_result,
        user_input=payload.user_input or payload.final_protocol_id,
        analysis_id=run_id,
        human_review=review,
    )
    AuditWriter(store.audit_dir).write(record)

    run_session = AnalysisRunSession(
        run_id=run_id,
        dataset_id=session.dataset_id,
        result=py_result,
        record=record,
        review=review,
        narrative=narrative,
        three_line_table=table_data.model_dump(),
        cross_engine_summary=cross_summary,
        figure_paths=figure_paths,
        run_dir=run_dir,
    )
    store.put_run(run_session)

    figure_urls = {
        fmt: f"/api/analysis/{run_id}/figure/{fmt}"
        for fmt in figure_paths
        if fmt in {"png", "svg", "pdf", "tiff"}
    }

    return {
        "run_id": run_id,
        "analysis_id": record.analysis_id,
        "dataset_hash": record.dataset_hash,
        "timestamp": record.timestamp.isoformat(),
        "review": review.model_dump(mode="json"),
        "result": py_result.model_dump(mode="json"),
        "three_line_table": table_data.model_dump(),
        "narrative": narrative,
        "cross_engine_summary": cross_summary,
        "audit_record": record.model_dump(mode="json"),
        "audit_markdown": render_audit_markdown(
            record, cross_engine_summary=cross_summary, branding=get_branding()
        ),
        "figure_urls": figure_urls,
        "export_docx_url": f"/api/analysis/{run_id}/export/docx",
        "export_bundle_url": f"/api/analysis/{run_id}/export/bundle",
    }


def _get_run_or_404(store: SessionStore, run_id: str) -> AnalysisRunSession:
    run = store.runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="分析记录不存在或已过期，请重新执行分析。")
    return run


@router.get("/analysis/{run_id}/figure/{fmt}")
def download_figure(run_id: str, fmt: str, request: Request) -> FileResponse:
    store = _get_store(request)
    run = _get_run_or_404(store, run_id)
    fpath = run.figure_paths.get(fmt.lower())
    if fpath is None or not fpath.is_file():
        raise HTTPException(status_code=404, detail=f"未生成 {fmt} 格式图表。")
    media_map = {
        "png": "image/png",
        "svg": "image/svg+xml",
        "pdf": "application/pdf",
        "tiff": "image/tiff",
    }
    return FileResponse(path=str(fpath), media_type=media_map.get(fmt.lower(), "application/octet-stream"))


@router.get("/analysis/{run_id}/export/docx")
def download_docx(run_id: str, request: Request) -> FileResponse:
    store = _get_store(request)
    run = _get_run_or_404(store, run_id)
    branding = get_branding()
    assert run.run_dir is not None
    docx_path = run.run_dir / f"{run.result.protocol_id}_三线表报告.docx"
    export_docx_report(
        result=run.result,
        output_path=docx_path,
        narrative=run.narrative,
        figure_path=run.figure_paths.get("png"),
        cross_engine_summary=run.cross_engine_summary,
        branding=branding,
    )
    return FileResponse(
        path=str(docx_path),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": _content_disposition(docx_path.name)},
    )


@router.get("/analysis/{run_id}/export/bundle")
def download_bundle(run_id: str, request: Request) -> FileResponse:
    store = _get_store(request)
    run = _get_run_or_404(store, run_id)
    branding = get_branding()
    assert run.run_dir is not None
    zip_path = run.run_dir / f"{run.result.protocol_id}_完整成果包.zip"
    create_export_bundle(
        zip_path,
        result=run.result,
        record=run.record,
        narrative=run.narrative,
        figure_paths=run.figure_paths,
        cross_engine_summary=run.cross_engine_summary,
        branding=branding,
    )
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        headers={"Content-Disposition": _content_disposition(zip_path.name)},
    )


@router.get("/settings/llm")
def get_llm_config(request: Request) -> dict[str, Any]:
    store = _get_store(request)
    return {
        "llm_settings": _serialize_llm_settings(store.llm_settings),
        "privacy_status": store.llm_settings.privacy_status(),
    }


@router.post("/settings/llm")
def update_llm_config(payload: LLMSettingsUpdateRequest, request: Request) -> dict[str, Any]:
    store = _get_store(request)
    # Preserve existing API key if caller sends None (didn't edit password field)
    new_key = (
        store.llm_settings.api_key
        if payload.api_key is None
        else sanitize_api_key(payload.api_key)
    )
    normalized_url = normalize_api_base_url(payload.api_base_url)
    store.llm_settings = LLMSettings(
        mode=payload.mode,
        api_base_url=normalized_url,
        api_key=new_key,
        model_name=payload.model_name.strip() or "qwen2.5:7b",
        timeout_seconds=payload.timeout_seconds,
    )
    save_llm_settings(store.llm_settings, env_file=store.env_file)
    return {
        "llm_settings": _serialize_llm_settings(store.llm_settings),
        "privacy_status": store.llm_settings.privacy_status(),
        "persisted": True,
    }


@router.post("/settings/llm/test")
def test_llm_config(request: Request) -> dict[str, Any]:
    store = _get_store(request)
    planner = ClinicalAIPlanner(settings=store.llm_settings)
    return planner.test_connection()
