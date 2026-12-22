"""Publication-ready medical reporting (three-line Word tables, narratives, ZIP bundles)."""

from .bundle import create_export_bundle, render_audit_markdown
from .docx_three_line import (
    ThreeLineTable,
    build_three_line_table_data,
    export_docx_report,
    format_p_value,
)
from .narrative_zh import generate_chinese_narrative

__all__ = [
    "ThreeLineTable",
    "build_three_line_table_data",
    "create_export_bundle",
    "export_docx_report",
    "format_p_value",
    "generate_chinese_narrative",
    "render_audit_markdown",
]
