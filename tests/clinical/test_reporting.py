import zipfile

import numpy as np
import pandas as pd
from docx import Document
from docx.oxml.ns import qn

from researchstat.audit import create_analysis_record
from researchstat.branding import BrandingConfig
from researchstat.engine import AnalysisRequest, run_analysis
from researchstat.figures import FigureKind, FigureRequest, render_analysis_figure
from researchstat.reporting import (
    create_export_bundle,
    export_docx_report,
    generate_chinese_narrative,
)


def _assert_strict_three_line(docx_path):
    doc = Document(str(docx_path))
    assert len(doc.tables) == 1
    tbl = doc.tables[0]
    tbl_borders = tbl._tbl.tblPr.find(qn("w:tblBorders"))
    assert tbl_borders is not None
    assert tbl_borders.find(qn("w:top")).get(qn("w:sz")) == "12"
    assert tbl_borders.find(qn("w:bottom")).get(qn("w:sz")) == "12"
    assert tbl_borders.find(qn("w:left")).get(qn("w:val")) == "none"
    assert tbl_borders.find(qn("w:right")).get(qn("w:val")) == "none"
    assert tbl_borders.find(qn("w:insideV")).get(qn("w:val")) == "none"
    assert tbl_borders.find(qn("w:insideH")).get(qn("w:val")) == "none"

    hdr_cb = tbl.rows[0].cells[0]._tc.get_or_add_tcPr().find(qn("w:tcBorders"))
    assert hdr_cb.find(qn("w:bottom")).get(qn("w:sz")) == "6"


def test_docx_three_line_and_branding_and_bundle(tmp_path):
    rng = np.random.default_rng(5)
    df = pd.DataFrame(
        {
            "分组": ["对照组"] * 25 + ["干预组"] * 25,
            "焦虑评分": np.concatenate([rng.normal(52, 6, 25), rng.normal(44, 6, 25)]),
            "性别": rng.choice(["男", "女"], size=50),
        }
    )
    req = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df,
        outcome="焦虑评分",
        group="分组",
    )
    result = run_analysis(req)
    narrative = generate_chinese_narrative(result)
    assert "Shapiro-Wilk" in narrative["methods_section"]
    assert "P" in narrative["results_section"]

    branding = BrandingConfig(
        app_name="测试医统平台",
        export_header="测试医统抬头",
        copyright_text="© 2026 测试版权",
    )
    fig_paths = render_analysis_figure(
        FigureRequest(
            kind=FigureKind.BOXPLOT,
            data=df,
            group="分组",
            y="焦虑评分",
            analysis_result=result,
        ),
        tmp_path / "figs",
        export_png=True,
        cjk_font=True,
        title="干预前后焦虑评分比较",
    )
    assert fig_paths["png"].is_file()
    assert fig_paths["svg"].is_file()
    assert fig_paths["tiff"].is_file()

    docx_path = tmp_path / "report.docx"
    export_docx_report(
        result=result,
        output_path=docx_path,
        narrative=narrative,
        figure_path=fig_paths["png"],
        branding=branding,
    )
    _assert_strict_three_line(docx_path)

    doc = Document(str(docx_path))
    assert "测试医统抬头" in doc.sections[0].header.paragraphs[0].text
    assert "© 2026 测试版权" in doc.sections[0].footer.paragraphs[0].text

    record = create_analysis_record(req, result, user_input="比较两组焦虑评分")
    zip_path = tmp_path / "export_bundle.zip"
    create_export_bundle(
        zip_path,
        result=result,
        record=record,
        narrative=narrative,
        figure_paths=fig_paths,
        branding=branding,
    )
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert "audit_record.json" in names
        assert "audit_report.md" in names
        assert any(n.endswith(".docx") for n in names)
        assert any(n.startswith("figures/") and n.endswith(".png") for n in names)


def test_table1_and_logistic_docx_generation(tmp_path):
    rng = np.random.default_rng(9)
    df = pd.DataFrame(
        {
            "组别": ["对照"] * 30 + ["干预"] * 30,
            "年龄": rng.normal(55, 8, 60),
            "再入院": rng.binomial(1, 0.35, 60),
        }
    )
    t1_res = run_analysis(
        AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="组别")
    )
    t1_docx = tmp_path / "t1.docx"
    export_docx_report(t1_res, t1_docx, narrative=generate_chinese_narrative(t1_res))
    _assert_strict_three_line(t1_docx)

    lr_res = run_analysis(
        AnalysisRequest(
            protocol_id="logistic_regression_v1",
            data=df,
            outcome="再入院",
            predictors=("年龄", "组别"),
        )
    )
    lr_docx = tmp_path / "lr.docx"
    export_docx_report(lr_res, lr_docx, narrative=generate_chinese_narrative(lr_res))
    _assert_strict_three_line(lr_docx)
