"""Generate CPCC (中国版权保护中心) software copyright submission documents.

Outputs into `docs/copyright_submission/`:
1. `循证数核临床科研统计交叉验证系统V1.2_用户操作说明书.docx` & `.pdf`
   - Formal cover page (different first page header/footer)
   - Header on body pages: `循证数核临床科研统计交叉验证系统V1.2`
   - Footer on body pages: `第 PAGE 页 / 共 NUMPAGES 页`
   - All 7 verified 1440×900 screenshots embedded with keep_with_next captions
   - Academic tables, code blocks, keep_with_next headings
2. `循证数核临床科研统计交叉验证系统V1.2_源代码鉴别材料.docx` & `.pdf`
   - EXACTLY 60 pages: first 30 pages + last 30 pages of pure original code
   - 55 lines/page (≥50 lines/page CPCC requirement), empty lines stripped
   - Header on every page: `循证数核临床科研统计交叉验证系统V1.2`
   - Footer on every page: automatic page number `1`–`60`
   - Verified programmatically via Microsoft Word COM `ComputeStatistics(wdStatisticPages)`
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor


REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "docs" / "copyright_submission"
HEADER_TEXT = "循证数核临床科研统计交叉验证系统V1.2"
APP_TITLE = "循证数核临床科研统计交叉验证系统"
VERSION_TEXT = "V1.2"
LINES_PER_PAGE = 55
HALF_PAGES = 30
TOTAL_PAGES = HALF_PAGES * 2  # 60 pages


def _set_run_font(
    run,
    *,
    east_asia: str = "SimSun",
    ascii_font: str = "Times New Roman",
    size_pt: float = 10.5,
    bold: bool = False,
    color: RGBColor | None = None,
) -> None:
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


def _add_xml_field(paragraph, field_name: str, *, size_pt: float = 9.0, color: RGBColor | None = None) -> None:
    r_begin = paragraph.add_run()
    _set_run_font(r_begin, size_pt=size_pt, color=color)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    r_begin._r.append(fld_begin)

    r_instr = paragraph.add_run()
    _set_run_font(r_instr, size_pt=size_pt, color=color)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    r_instr._r.append(instr)

    r_sep = paragraph.add_run()
    _set_run_font(r_sep, size_pt=size_pt, color=color)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld_sep)

    r_val = paragraph.add_run("1")
    _set_run_font(r_val, size_pt=size_pt, color=color)

    r_end = paragraph.add_run()
    _set_run_font(r_end, size_pt=size_pt, color=color)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)


def _set_paragraph_bottom_border(paragraph, color_hex: str = "64748B", sz: str = "4") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    old = p_pr.find(qn("w:pBdr"))
    if old is not None:
        p_pr.remove(old)
    p_pr.append(
        parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'  <w:bottom w:val="single" w:sz="{sz}" w:space="3" w:color="{color_hex}"/>'
            "</w:pBdr>"
        )
    )


def _set_paragraph_shading(paragraph, fill_hex: str = "F1F5F9") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    old = p_pr.find(qn("w:shd"))
    if old is not None:
        p_pr.remove(old)
    p_pr.append(
        parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    )


def _visual_len(text: str) -> int:
    total = 0
    for ch in text:
        total += 2 if ord(ch) > 0x7F else 1
    return total


def _wrap_line_visual(line: str, max_cols: int) -> list[str]:
    """Hard-wrap a single line by visual column width so Word NEVER soft-wraps."""
    if _visual_len(line) <= max_cols:
        return [line]
    chunks: list[str] = []
    cur: list[str] = []
    cur_w = 0
    for ch in line:
        cw = 2 if ord(ch) > 0x7F else 1
        if cur_w + cw > max_cols and cur:
            chunks.append("".join(cur))
            cur = [ch]
            cur_w = cw
        else:
            cur.append(ch)
            cur_w += cw
    if cur:
        chunks.append("".join(cur))
    return chunks


def _add_inline_markdown_runs(paragraph, text: str, *, size_pt: float = 10.0) -> None:
    """Render minimal inline markdown (**bold**, `code`, [label](url))."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            r = paragraph.add_run(tok[2:-2])
            _set_run_font(r, size_pt=size_pt, bold=True)
        elif tok.startswith("`") and tok.endswith("`"):
            r = paragraph.add_run(tok[1:-1])
            _set_run_font(
                r,
                east_asia="SimSun",
                ascii_font="Consolas",
                size_pt=max(size_pt - 1.0, 8.0),
                color=RGBColor(0x0F, 0x3D, 0x75),
            )
        else:
            r = paragraph.add_run(tok)
            _set_run_font(r, size_pt=size_pt)


def _add_md_table(doc: Document, table_lines: list[str]) -> None:
    rows_raw = []
    for ln in table_lines:
        stripped = ln.strip().strip("|")
        cells = [c.strip() for c in stripped.split("|")]
        if all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in cells if c):
            continue
        rows_raw.append(cells)
    if len(rows_raw) < 2:
        return

    n_cols = len(rows_raw[0])
    tbl = doc.add_table(rows=len(rows_raw), cols=n_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False

    total_dxa = 9638  # 17.0 cm
    col_w = [max(900, total_dxa // n_cols) for _ in range(n_cols)]
    col_w[0] += total_dxa - sum(col_w)

    tbl_pr = tbl._tbl.tblPr
    tbl_pr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{total_dxa}" w:type="dxa"/>'))
    tbl_pr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))
    tbl_pr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            '  <w:top w:val="single" w:sz="10" w:space="0" w:color="1E293B"/>'
            '  <w:left w:val="none"/>'
            '  <w:bottom w:val="single" w:sz="10" w:space="0" w:color="1E293B"/>'
            '  <w:right w:val="none"/>'
            '  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            '  <w:insideV w:val="none"/>'
            "</w:tblBorders>"
        )
    )
    old_grid = tbl._tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl._tbl.remove(old_grid)
    grid_xml = f'<w:tblGrid {nsdecls("w")}>' + "".join(
        f'<w:gridCol w:w="{w}"/>' for w in col_w
    ) + "</w:tblGrid>"
    tbl_pr.addnext(parse_xml(grid_xml))

    for r_idx, row in enumerate(rows_raw):
        tr_pr = tbl.rows[r_idx]._tr.get_or_add_trPr()
        tr_pr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
        if r_idx == 0:
            tr_pr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
        for c_idx in range(n_cols):
            cell = tbl.cell(r_idx, c_idx)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_pr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="{col_w[c_idx]}" w:type="dxa"/>'))
            if r_idx == 0:
                tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="F1F5F9"/>'))
            tc_pr.append(
                parse_xml(
                    f'<w:tcMar {nsdecls("w")}>'
                    '  <w:top w:w="50" w:type="dxa"/><w:bottom w:w="50" w:type="dxa"/>'
                    '  <w:left w:w="70" w:type="dxa"/><w:right w:w="70" w:type="dxa"/>'
                    "</w:tcMar>"
                )
            )
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            val = row[c_idx] if c_idx < len(row) else ""
            if r_idx == 0:
                r = p.add_run(val)
                _set_run_font(r, size_pt=9.0, bold=True)
            else:
                _add_inline_markdown_runs(p, val, size_pt=8.8)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(4)


def build_user_manual_docx() -> Path:
    md_path = REPO_ROOT / "docs" / "USER_MANUAL.md"
    raw_lines = md_path.read_text(encoding="utf-8").splitlines()
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.85)
    sec.bottom_margin = Cm(1.85)
    sec.left_margin = Cm(1.9)
    sec.right_margin = Cm(1.9)
    sec.header_distance = Cm(1.0)
    sec.footer_distance = Cm(1.0)
    sec.different_first_page_header_footer = True

    # Body Header (exact official string)
    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hrun = hp.add_run(HEADER_TEXT)
    _set_run_font(hrun, size_pt=9.0, color=RGBColor(0x33, 0x41, 0x55))
    _set_paragraph_bottom_border(hp, color_hex="94A3B8", sz="4")

    # Body Footer: 第 X 页 / 共 Y 页
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(fp.add_run("第 "), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _add_xml_field(fp, "PAGE", size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _set_run_font(fp.add_run(" 页 / 共 "), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _add_xml_field(fp, "NUMPAGES", size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _set_run_font(fp.add_run(" 页"), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))

    # Formal Cover Page
    for _ in range(5):
        doc.add_paragraph()

    t_p = doc.add_paragraph()
    t_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t_p.paragraph_format.space_after = Pt(14)
    _set_run_font(
        t_p.add_run(APP_TITLE),
        east_asia="SimHei",
        ascii_font="Microsoft YaHei",
        size_pt=22,
        bold=True,
        color=RGBColor(0x0F, 0x2B, 0x46),
    )

    st_p = doc.add_paragraph()
    st_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    st_p.paragraph_format.space_after = Pt(36)
    _set_run_font(
        st_p.add_run("软件用户操作说明书"),
        east_asia="SimHei",
        ascii_font="Microsoft YaHei",
        size_pt=16,
        bold=True,
        color=RGBColor(0x0F, 0x62, 0xFE),
    )

    rule_p = doc.add_paragraph()
    rule_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(rule_p.add_run("━━━━━━━━━━━━━━━━━━"), size_pt=11, color=RGBColor(0x0D, 0x94, 0x88))

    for _ in range(6):
        doc.add_paragraph()

    for label in (
        f"软件全称：{APP_TITLE}",
        f"软件版本：{VERSION_TEXT}",
        "软件定位：协议约束 · 双引擎交叉验证 · 本地隐私安全",
        "文档类别：计算机软件著作权登记提交文档",
        "编制日期：2026 年 12 月",
    ):
        mp = doc.add_paragraph()
        mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        mp.paragraph_format.space_after = Pt(8)
        _set_run_font(mp.add_run(label), size_pt=12, color=RGBColor(0x1E, 0x29, 0x3B))

    doc.add_page_break()

    # Parse USER_MANUAL.md cleanly
    i = 0
    in_code = False
    code_buf: list[str] = []
    while i < len(raw_lines):
        line = raw_lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                for cl in code_buf:
                    cp = doc.add_paragraph()
                    cp.paragraph_format.left_indent = Cm(0.5)
                    cp.paragraph_format.space_before = Pt(0)
                    cp.paragraph_format.space_after = Pt(0)
                    cp.paragraph_format.line_spacing = 1.15
                    _set_paragraph_shading(cp, "F1F5F9")
                    _set_run_font(cp.add_run(cl or " "), east_asia="SimSun", ascii_font="Consolas", size_pt=8.5)
                code_buf = []
                in_code = False
            else:
                in_code = True
            i += 1
            continue

        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if not stripped or stripped == "---" or stripped.startswith("<!--"):
            i += 1
            continue

        # Markdown table block
        if stripped.startswith("|") and "|" in stripped[1:]:
            t_lines = []
            while i < len(raw_lines) and raw_lines[i].strip().startswith("|"):
                t_lines.append(raw_lines[i])
                i += 1
            _add_md_table(doc, t_lines)
            continue

        # Embedded image ![caption](relative_path)
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            caption, rel = img_m.group(1), img_m.group(2)
            img_path = (md_path.parent / rel).resolve()
            if not img_path.is_file():
                raise FileNotFoundError(f"Manual image missing: {img_path}")
            ip = doc.add_paragraph()
            ip.alignment = WD_ALIGN_PARAGRAPH.CENTER
            ip.paragraph_format.space_before = Pt(6)
            ip.paragraph_format.space_after = Pt(2)
            ip.paragraph_format.keep_with_next = True
            ip.add_run().add_picture(str(img_path), width=Cm(14.0))

            cap_p = doc.add_paragraph()
            cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap_p.paragraph_format.space_after = Pt(8)
            _set_run_font(cap_p.add_run(caption), size_pt=9.0, bold=True, color=RGBColor(0x33, 0x41, 0x55))
            i += 1
            continue

        if stripped.startswith("# "):
            # Title already on cover page; skip duplicate top H1
            i += 1
            continue
        if stripped.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(9)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            _set_run_font(
                p.add_run(stripped[3:].strip()),
                east_asia="SimHei",
                ascii_font="Microsoft YaHei",
                size_pt=13.5,
                bold=True,
                color=RGBColor(0x0F, 0x2B, 0x46),
            )
            _set_paragraph_bottom_border(p, color_hex="CBD5E1", sz="6")
            i += 1
            continue
        if stripped.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(9)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
            _set_run_font(
                p.add_run(stripped[4:].strip()),
                east_asia="SimHei",
                ascii_font="Microsoft YaHei",
                size_pt=11.0,
                bold=True,
                color=RGBColor(0x0F, 0x4C, 0x81),
            )
            i += 1
            continue
        if stripped.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(5)
            p.paragraph_format.line_spacing = 1.25
            _set_paragraph_shading(p, "F8FAFC")
            _add_inline_markdown_runs(p, stripped[2:].strip(), size_pt=9.5)
            i += 1
            continue

        # Bullet / numbered list
        if re.match(r"^([-*]|\d+\.)\s+", stripped):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.65)
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(1.5)
            p.paragraph_format.line_spacing = 1.18
            _add_inline_markdown_runs(p, stripped, size_pt=10.0)
            i += 1
            continue

        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(20)
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.24
        _add_inline_markdown_runs(p, stripped, size_pt=10.0)
        i += 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_docx = OUT_DIR / f"{HEADER_TEXT}_用户操作说明书.docx"
    doc.save(str(out_docx))
    return out_docx


def _collect_source_lines(max_cols: int = 102) -> list[str]:
    ordered_files = [
        "run_platform.py",
        "config/branding.py",
        "src/researchstat/branding.py",
        "src/researchstat/web/app.py",
        "src/researchstat/web/routes.py",
        "src/researchstat/web/store.py",
        "src/researchstat/web/schemas.py",
        "src/researchstat/io/loader.py",
        "src/researchstat/io/profiler.py",
        "src/researchstat/planner/llm_planner.py",
        "src/researchstat/reporting/docx_three_line.py",
        "src/researchstat/reporting/narrative_zh.py",
        "src/researchstat/reporting/bundle.py",
        "src/researchstat/engine/python_engine.py",
        "src/researchstat/engine/r_engine.py",
        "src/researchstat/validation/cross_engine.py",
        "r_engine/run_analysis.R",
        "frontend/src/types.ts",
        "frontend/src/api/client.ts",
        "frontend/src/utils/clinicalDefaults.ts",
        "frontend/src/utils/executionGuard.ts",
        "frontend/src/components/EmrHeaderBar.tsx",
        "frontend/src/components/AiFlowView.tsx",
        "frontend/src/components/PlanConfirmCard.tsx",
        "frontend/src/components/ExpertTuningDrawer.tsx",
        "frontend/src/components/DataQcDrawer.tsx",
        "frontend/src/components/ModuleMenuBar.tsx",
        "frontend/src/components/VariableDictPane.tsx",
        "frontend/src/components/OrderConfigPane.tsx",
        "frontend/src/components/ReportViewPane.tsx",
        "frontend/src/components/StatusFooterBar.tsx",
        "frontend/src/components/SettingsDrawer.tsx",
        "frontend/src/App.tsx",
    ]
    lines: list[str] = []
    for rel in ordered_files:
        fpath = REPO_ROOT / rel
        if not fpath.is_file():
            continue
        lines.append(f"// ===== 文件: {rel} =====")
        raw = fpath.read_text(encoding="utf-8").splitlines()
        for ln in raw:
            if not ln.strip():
                continue
            lines.extend(_wrap_line_visual(ln.replace("\t", "    "), max_cols))
    return lines


def build_source_code_docx(max_cols: int = 102) -> Path:
    all_lines = _collect_source_lines(max_cols=max_cols)
    need_half = LINES_PER_PAGE * HALF_PAGES  # 1650 lines
    if len(all_lines) < need_half * 2:
        raise RuntimeError(
            f"Not enough source lines for 60 pages: got {len(all_lines)}, need {need_half * 2}"
        )

    front_lines = all_lines[:need_half]
    back_lines = all_lines[-need_half:]
    combined = front_lines + back_lines
    assert len(combined) == LINES_PER_PAGE * TOTAL_PAGES

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.7)
    sec.bottom_margin = Cm(1.7)
    sec.left_margin = Cm(1.4)
    sec.right_margin = Cm(1.4)
    sec.header_distance = Cm(0.8)
    sec.footer_distance = Cm(0.8)
    sec.different_first_page_header_footer = False

    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hrun = hp.add_run(HEADER_TEXT)
    _set_run_font(hrun, size_pt=9.0, color=RGBColor(0x1E, 0x29, 0x3B))
    _set_paragraph_bottom_border(hp, color_hex="64748B", sz="4")

    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_xml_field(fp, "PAGE", size_pt=9.0, color=RGBColor(0x33, 0x41, 0x55))

    for page_idx in range(TOTAL_PAGES):
        chunk = combined[page_idx * LINES_PER_PAGE : (page_idx + 1) * LINES_PER_PAGE]
        for ln in chunk:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(10.5)
            _set_run_font(
                p.add_run(ln),
                east_asia="SimSun",
                ascii_font="Consolas",
                size_pt=7.2,
                color=RGBColor(0x0F, 0x17, 0x2A),
            )
        if page_idx < TOTAL_PAGES - 1:
            doc.add_page_break()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_docx = OUT_DIR / f"{HEADER_TEXT}_源代码鉴别材料.docx"
    doc.save(str(out_docx))
    return out_docx


def export_pdfs_and_verify(manual_docx: Path, source_docx: Path) -> tuple[int, int]:
    import win32com.client

    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    try:
        m_doc = word.Documents.Open(str(manual_docx.resolve()))
        m_doc.Fields.Update()
        m_pages = int(m_doc.ComputeStatistics(2))
        m_pdf = manual_docx.with_suffix(".pdf")
        m_doc.ExportAsFixedFormat(str(m_pdf.resolve()), 17)
        m_doc.Close(False)

        s_doc = word.Documents.Open(str(source_docx.resolve()))
        s_doc.Fields.Update()
        s_pages = int(s_doc.ComputeStatistics(2))
        s_pdf = source_docx.with_suffix(".pdf")
        s_doc.ExportAsFixedFormat(str(s_pdf.resolve()), 17)
        s_doc.Close(False)
        return m_pages, s_pages
    finally:
        word.Quit()


def main() -> int:
    manual_docx = build_user_manual_docx()
    print(f"Built Manual DOCX: {manual_docx}")

    for wrap_cols in (102, 94, 88):
        source_docx = build_source_code_docx(max_cols=wrap_cols)
        print(f"Built Source DOCX (wrap_cols={wrap_cols}): {source_docx}")
        m_pages, s_pages = export_pdfs_and_verify(manual_docx, source_docx)
        print(f"Word PDF pages -> Manual: {m_pages} | Source: {s_pages}")
        if s_pages == TOTAL_PAGES:
            print("EXACT 60-PAGE SOURCE CODE VERIFICATION PASSED!")
            return 0
        print(f"Source pages was {s_pages} (expected {TOTAL_PAGES}); tightening wrap...")

    print("ERROR: Could not achieve exact 60 pages.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
