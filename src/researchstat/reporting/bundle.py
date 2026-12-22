"""ZIP bundle exporter combining Word three-line table, 300 dpi figures, and audit trail."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from ..audit.records import AnalysisRecord
from ..branding import BrandingConfig, get_branding
from ..engine.models import AnalysisResult
from .docx_three_line import export_docx_report


def render_audit_markdown(
    record: AnalysisRecord,
    cross_engine_summary: dict[str, Any] | None = None,
    branding: BrandingConfig | None = None,
) -> str:
    branding = branding or get_branding()
    lines = [
        f"# {branding.app_name} · 可追溯审计报告",
        "",
        f"- **Analysis ID**：`{record.analysis_id}`",
        f"- **时间戳 (UTC)**：`{record.timestamp.isoformat()}`",
        f"- **数据集 SHA-256 哈希**：`{record.dataset_hash}`",
        f"- **协议 ID**：`{record.protocol_id}`",
        f"- **软件版本**：`{record.software_version}`",
        f"- **用户需求描述**：{record.user_input}",
        "",
    ]
    if record.engine:
        lines.append("## 执行引擎信息")
        lines.append(f"- 引擎：`{record.engine.name}` `{record.engine.version}`")
        if record.engine.libraries:
            libs = "、".join(f"{k}={v}" for k, v in record.engine.libraries.items())
            lines.append(f"- 核心库版本：{libs}")
        lines.append("")

    if record.human_review:
        lines.append("## 人工复核记录（Human-in-the-loop）")
        lines.append(f"- AI/向导推荐协议：`{record.human_review.recommended_protocol_id}`")
        lines.append(f"- 最终确认协议：`{record.human_review.final_protocol_id}`")
        lines.append(f"- 复核动作：`{record.human_review.action.value}`")
        if record.human_review.reason:
            lines.append(f"- 复核备注：{record.human_review.reason}")
        lines.append("")

    if cross_engine_summary:
        if cross_engine_summary.get("supported") is False:
            lines.append("## 计算引擎与统计口径说明")
            lines.append("- 引擎模式：**单引擎汇总（口径/结构已核）**")
            lines.append("- 说明：本表由 Python 引擎完成多指标汇总，未直接执行 R 交叉验证；单指标检验可切换至对应双引擎协议复核。")
            lines.append("")
        elif cross_engine_summary.get("fallback_to_python"):
            lines.append("## Python / R 双引擎交叉验证")
            lines.append("- 验证状态：**R 执行失败，已回退 Python 单引擎**")
            lines.append(f"- 回退原因：{cross_engine_summary.get('message', 'R 引擎执行异常')}")
            lines.append("")
        else:
            if cross_engine_summary.get("passed"):
                status = "通过"
            else:
                status = "未通过/未运行"
            lines.append("## Python / R 双引擎交叉验证")
            lines.append(f"- 验证状态：**{status}**")
            lines.append(f"- 对比数值项数：{cross_engine_summary.get('total_comparisons', 0)}")
            lines.append(f"- 最大误差摘要：{cross_engine_summary.get('max_diff_text', '—')}")
            lines.append("")

    if record.warnings:
        lines.append("## 告警与清洗提示")
        for w in record.warnings:
            lines.append(f"- {w}")
        lines.append("")

    lines.append("---")
    lines.append(branding.copyright_text)
    return "\n".join(lines) + "\n"


def create_export_bundle(
    output_zip: str | Path,
    *,
    result: AnalysisResult,
    record: AnalysisRecord,
    narrative: dict[str, str],
    figure_paths: dict[str, Path] | None = None,
    cross_engine_summary: dict[str, Any] | None = None,
    branding: BrandingConfig | None = None,
) -> Path:
    """Create a complete ZIP package: Word three-line table + figures + audit logs."""
    branding = branding or get_branding()
    zip_path = Path(output_zip)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    work_dir = zip_path.parent / f"_bundle_{record.analysis_id[:8]}"
    work_dir.mkdir(parents=True, exist_ok=True)

    primary_png: Path | None = None
    if figure_paths:
        png_cand = figure_paths.get("png")
        if png_cand and Path(png_cand).is_file():
            primary_png = Path(png_cand)

    docx_path = work_dir / f"{result.protocol_id}_report.docx"
    export_docx_report(
        result=result,
        output_path=docx_path,
        narrative=narrative,
        figure_path=primary_png,
        cross_engine_summary=cross_engine_summary,
        branding=branding,
    )

    audit_json_path = work_dir / "audit_record.json"
    audit_json_path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")

    audit_md_path = work_dir / "audit_report.md"
    audit_md_path.write_text(
        render_audit_markdown(record, cross_engine_summary=cross_engine_summary, branding=branding),
        encoding="utf-8",
    )

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(docx_path, arcname=docx_path.name)
        zf.write(audit_json_path, arcname="audit_record.json")
        zf.write(audit_md_path, arcname="audit_report.md")
        if figure_paths:
            for fpath in figure_paths.values():
                p = Path(fpath)
                if p.is_file():
                    zf.write(p, arcname=f"figures/{p.name}")

    return zip_path
