"""Convert competition Markdown documents under `docs/competition/` into clean Word (.docx)."""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor


REPO_ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = REPO_ROOT / "docs" / "competition"
HEADER_TEXT = "循证数核：面向临床与护理科研的LLM协议约束及双引擎可复现统计平台研发"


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


def _set_paragraph_bottom_border(paragraph, color_hex: str = "124076", sz: str = "6") -> None:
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
    p_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))


def _add_page_field(paragraph, field_name: str) -> None:
    for kind, text in (("begin", None), ("instr", f" {field_name} "), ("separate", None), ("val", "1"), ("end", None)):
        r = paragraph.add_run(text if kind == "val" else "")
        _set_run_font(r, size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
        if kind in {"begin", "separate", "end"}:
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), kind)
            r._r.append(fc)
        elif kind == "instr":
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = text
            r._r.append(it)


def _add_inline_runs(paragraph, text: str, *, size_pt: float = 10.0, color: RGBColor | None = None) -> None:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            _set_run_font(paragraph.add_run(tok[2:-2]), size_pt=size_pt, bold=True, color=color or RGBColor(0x0F, 0x17, 0x2A))
        elif tok.startswith("`") and tok.endswith("`"):
            _set_run_font(
                paragraph.add_run(tok[1:-1]),
                east_asia="SimSun",
                ascii_font="Consolas",
                size_pt=max(8.5, size_pt - 0.8),
                color=RGBColor(0x12, 0x40, 0x76),
            )
        else:
            _set_run_font(paragraph.add_run(tok), size_pt=size_pt, color=color)


def _add_md_table(doc: Document, lines: list[str]) -> None:
    rows: list[list[str]] = []
    for raw in lines:
        s = raw.strip().strip("|")
        cells = [c.strip() for c in s.split("|")]
        if all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return
    n_cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=n_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    tbl_pr = table._tbl.tblPr
    tbl_pr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            '  <w:top w:val="single" w:sz="12" w:space="0" w:color="124076"/>'
            '  <w:bottom w:val="single" w:sz="12" w:space="0" w:color="124076"/>'
            '  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            '  <w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
            "</w:tblBorders>"
        )
    )

    for r_idx, r_vals in enumerate(rows):
        tr = table.rows[r_idx]
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        if r_idx == 0:
            trPr.append(OxmlElement("w:tblHeader"))
        for c_idx in range(n_cols):
            val = r_vals[c_idx] if c_idx < len(r_vals) else ""
            cell = table.cell(r_idx, c_idx)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tcPr = cell._tc.get_or_add_tcPr()
            if r_idx == 0:
                tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="EDF2F7"/>'))
                tcPr.append(
                    parse_xml(
                        f'<w:tcBorders {nsdecls("w")}>'
                        '  <w:bottom w:val="single" w:sz="8" w:space="0" w:color="124076"/>'
                        "</w:tcBorders>"
                    )
                )
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if c_idx == 0 else WD_ALIGN_PARAGRAPH.LEFT
            if r_idx == 0:
                _add_inline_runs(p, val.replace("**", ""), size_pt=9.0, color=RGBColor(0x0F, 0x2B, 0x46))
                for run in p.runs:
                    run.bold = True
            else:
                _add_inline_runs(p, val, size_pt=8.8)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def convert_md_to_docx(md_path: Path, out_docx: Path, subtitle: str) -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.0)
    sec.right_margin = Cm(2.0)
    sec.different_first_page_header_footer = True

    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(hp.add_run(f"{HEADER_TEXT} · {subtitle}"), size_pt=9.0, color=RGBColor(0x33, 0x41, 0x55))
    _set_paragraph_bottom_border(hp, color_hex="94A3B8", sz="4")

    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(fp.add_run("第 "), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _add_page_field(fp, "PAGE")
    _set_run_font(fp.add_run(" 页 / 共 "), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))
    _add_page_field(fp, "NUMPAGES")
    _set_run_font(fp.add_run(" 页"), size_pt=9.0, color=RGBColor(0x47, 0x55, 0x69))

    lines = md_path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        if not s or s == "---":
            i += 1
            continue
        if s.startswith("|") and "|" in s[1:]:
            buf = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                buf.append(lines[i])
                i += 1
            _add_md_table(doc, buf)
            continue
        if s.startswith("# "):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(10)
            _set_run_font(
                p.add_run(s[2:].strip()),
                east_asia="SimHei",
                ascii_font="Microsoft YaHei",
                size_pt=16.5,
                bold=True,
                color=RGBColor(0x12, 0x40, 0x76),
            )
            _set_paragraph_bottom_border(p, color_hex="124076", sz="12")
            i += 1
            continue
        if s.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            _set_run_font(
                p.add_run(s[3:].strip()),
                east_asia="SimHei",
                ascii_font="Microsoft YaHei",
                size_pt=13.0,
                bold=True,
                color=RGBColor(0x12, 0x40, 0x76),
            )
            _set_paragraph_bottom_border(p, color_hex="CBD5E1", sz="6")
            i += 1
            continue
        if s.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            _set_run_font(
                p.add_run(s[4:].strip()),
                east_asia="SimHei",
                ascii_font="Microsoft YaHei",
                size_pt=11.0,
                bold=True,
                color=RGBColor(0x16, 0x59, 0x9C),
            )
            i += 1
            continue
        if s.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.25
            _set_paragraph_shading(p, "EDF2F7")
            _add_inline_runs(p, s[2:].strip(), size_pt=9.5)
            i += 1
            continue
        if re.match(r"^([-*]|\d+\.)\s+", s):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(1.5)
            p.paragraph_format.line_spacing = 1.22
            _add_inline_runs(p, s, size_pt=10.0)
            i += 1
            continue
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.32
        if not s.startswith("**"):
            p.paragraph_format.first_line_indent = Pt(20)
        _add_inline_runs(p, s, size_pt=10.0)
        i += 1

    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))
    return out_docx


def main() -> int:
    targets = [
        (
            COMP_DIR / "竞赛项目申报书正文_循证数核LLM协议约束双引擎统计平台研发.md",
            COMP_DIR / "竞赛项目申报书正文_循证数核LLM协议约束双引擎统计平台研发.docx",
            "竞赛项目申报书正文",
        ),
        (
            COMP_DIR / "3分钟竞赛演示与答辩脚本_循证数核LLM协议约束双引擎统计平台研发.md",
            COMP_DIR / "3分钟竞赛演示与答辩脚本_循证数核LLM协议约束双引擎统计平台研发.docx",
            "3分钟演示与答辩脚本",
        ),
    ]
    for md, docx_out, sub in targets:
        convert_md_to_docx(md, docx_out, sub)
        print(f"Generated: {docx_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
