"""V1.1 hardening verification tests (parity, exports, ties, caliber, fallbacks)."""

from __future__ import annotations

import hashlib
import html
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from docx import Document
from fastapi.testclient import TestClient

from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.figures import FigureKind, FigureRequest, render_analysis_figure
from researchstat.protocols import ProtocolRegistry
from researchstat.reporting import (
    export_docx_report,
    generate_chinese_narrative,
    render_audit_markdown,
)
from researchstat.validation import cross_validate
from researchstat.web import create_app


_REPO_ROOT = Path(__file__).resolve().parents[2]


def _extract_docx_all_text(docx_path: Path) -> str:
    doc = Document(str(docx_path))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def _make_dataset() -> pd.DataFrame:
    rng = np.random.default_rng(2026)
    n = 120
    grp = np.array(["常规护理组"] * 60 + ["循证干预组"] * 60)
    sex = rng.choice(["男", "女"], size=n)
    edu = rng.choice(["初中及以下", "高中及中专", "大专及以上"], size=n)
    age = np.round(rng.normal(62, 8, size=n), 1)
    sas = np.round(
        np.where(grp == "循证干预组", rng.normal(45, 5.5, size=n), rng.normal(53, 5.5, size=n)),
        2,
    )
    cost = np.round(
        np.where(grp == "循证干预组", rng.lognormal(9.1, 0.45, size=n), rng.lognormal(9.6, 0.45, size=n)),
        2,
    )
    logits = -3.8 + 0.04 * age - 1.3 * (grp == "循证干预组") + 0.5 * (edu == "初中及以下")
    readm = np.where(rng.random(n) < 1.0 / (1.0 + np.exp(-logits)), "再入院", "未再入院")
    return pd.DataFrame(
        {
            "护理分组": grp,
            "性别": sex,
            "文化程度": edu,
            "年龄": age,
            "SAS评分": sas,
            "住院费用": cost,
            "30天再入院": readm,
        }
    )


def test_r_scripts_sha256_byte_identical():
    dev_r = _REPO_ROOT / "r_engine" / "run_analysis.R"
    pkg_r = _REPO_ROOT / "src" / "researchstat" / "engine" / "scripts" / "run_analysis.R"
    assert dev_r.is_file() and pkg_r.is_file()
    h_dev = hashlib.sha256(dev_r.read_bytes()).hexdigest()
    h_pkg = hashlib.sha256(pkg_r.read_bytes()).hexdigest()
    assert h_dev == h_pkg, f"R script drift detected: dev={h_dev} vs pkg={h_pkg}"


def test_docx_and_300dpi_figure_end_to_end_custom_params(tmp_path):
    df = _make_dataset()
    reg = ProtocolRegistry.load_clinical()

    # 1. One-sided auto group comparison (alpha=0.01, ci_level=0.99, less)
    req_cmp = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df,
        outcome="SAS评分",
        group="护理分组",
        alpha=0.01,
        ci_level=0.99,
        alternative="less",
        reference_levels={"护理分组": "常规护理组"},
    )
    res_cmp = run_analysis(req_cmp, registry=reg)
    nar_cmp = generate_chinese_narrative(res_cmp)
    docx_cmp = export_docx_report(
        res_cmp, tmp_path / "cmp_onesided.docx", narrative=nar_cmp
    )
    txt_cmp = _extract_docx_all_text(docx_cmp)
    assert "α = 0.01" in txt_cmp
    assert "单侧检验（循证干预组 < 常规护理组）" in txt_cmp
    assert "1-2α" in txt_cmp
    assert "95% CI" not in txt_cmp
    assert "P=<0.001" not in txt_cmp

    # 2. Logistic regression (alpha=0.01, 99% CI, multi-covariate references)
    req_lr = AnalysisRequest(
        protocol_id="logistic_regression_v1",
        data=df,
        outcome="30天再入院",
        predictors=("年龄", "性别", "文化程度", "护理分组"),
        alpha=0.01,
        ci_level=0.99,
        positive_label="再入院",
        reference_levels={
            "护理分组": "常规护理组",
            "性别": "女",
            "文化程度": "初中及以下",
        },
    )
    res_lr = run_analysis(req_lr, registry=reg)
    nar_lr = generate_chinese_narrative(res_lr)
    docx_lr = export_docx_report(
        res_lr, tmp_path / "lr_99ci.docx", narrative=nar_lr
    )
    txt_lr = _extract_docx_all_text(docx_lr)
    assert "OR (99% CI)" in txt_lr
    assert "α = 0.01" in txt_lr
    assert "置信水平 99%" in txt_lr
    assert "性别=女" in txt_lr and "文化程度=初中及以下" in txt_lr
    assert "95% CI" not in txt_lr
    assert "P=<0.001" not in txt_lr

    # 3. Linear regression (alpha=0.01, 99% CI, P<0.001 guard)
    req_lin = AnalysisRequest(
        protocol_id="linear_regression_v1",
        data=df,
        outcome="SAS评分",
        predictors=("年龄", "护理分组"),
        alpha=0.01,
        ci_level=0.99,
        reference_levels={"护理分组": "常规护理组"},
    )
    res_lin = run_analysis(req_lin, registry=reg)
    nar_lin = generate_chinese_narrative(res_lin)
    docx_lin = export_docx_report(
        res_lin, tmp_path / "lin_99ci.docx", narrative=nar_lin
    )
    txt_lin = _extract_docx_all_text(docx_lin)
    assert "99% CI" in txt_lin
    assert "α = 0.01" in txt_lin
    assert "95% CI" not in txt_lin
    assert "P=<0.001" not in txt_lin

    # 4. 300 dpi figures via Web API (_try_render_figure title + SVG text verification)
    client = TestClient(create_app(work_root=tmp_path / "web"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("hardening.csv", df.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    ds_id = r_up.json()["dataset_id"]

    r_box = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "auto_group_comparison_v1",
            "group": "护理分组",
            "outcome": "SAS评分",
            "alpha": 0.01,
            "ci_level": 0.99,
            "alternative": "less",
            "reference_levels": {"护理分组": "常规护理组"},
            "cross_validate_r": is_r_available(),
            "generate_figure": True,
        },
    )
    assert r_box.status_code == 200
    svg_box = html.unescape(client.get(r_box.json()["figure_urls"]["svg"]).text)
    assert "单侧：循证干预组 < 常规护理组" in svg_box
    assert client.get(r_box.json()["figure_urls"]["png"]).content[:4] == b"\x89PNG"

    r_scat = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "pearson_correlation_v1",
            "outcome": "SAS评分",
            "predictors": ["年龄"],
            "alpha": 0.01,
            "ci_level": 0.99,
            "alternative": "greater",
            "cross_validate_r": is_r_available(),
            "generate_figure": True,
        },
    )
    assert r_scat.status_code == 200
    svg_scat = client.get(r_scat.json()["figure_urls"]["svg"]).text
    assert "99% CI" in svg_scat
    assert "单侧正相关" in svg_scat

    # Direct figure engine scatter with custom ci_level=0.99 renders cleanly
    paths = render_analysis_figure(
        FigureRequest(
            kind=FigureKind.SCATTER,
            data=df[["年龄", "SAS评分"]],
            x="年龄",
            y="SAS评分",
            analysis_result=r_scat.json()["result"] and run_analysis(
                AnalysisRequest(
                    protocol_id="pearson_correlation_v1",
                    data=df,
                    outcome="SAS评分",
                    predictors=("年龄",),
                    alpha=0.01,
                    ci_level=0.99,
                    alternative="greater",
                ),
                registry=reg,
            ),
            analysis_id="hardening-scat",
            dpi=300,
        ),
        tmp_path / "figs",
        export_png=True,
        cjk_font=True,
        title="年龄与SAS评分（99% CI，单侧正相关）",
    )
    assert paths["png"].is_file() and paths["png"].stat().st_size > 10000


def test_ordinal_heavy_ties_python_r_and_table1():
    reg = ProtocolRegistry.load_clinical()
    rng = np.random.default_rng(7)
    for n in (30, 120):
        half = n // 2
        df = pd.DataFrame(
            {
                "组别": ["对照组"] * half + ["干预组"] * half,
                "等级评分": np.concatenate(
                    [
                        rng.choice([1, 2, 3, 4], size=half, p=[0.4, 0.35, 0.2, 0.05]),
                        rng.choice([1, 2, 3, 4], size=half, p=[0.1, 0.25, 0.35, 0.3]),
                    ]
                ),
            }
        )
        if is_r_available():
            rep = cross_validate(
                AnalysisRequest(
                    protocol_id="mann_whitney_u_v1",
                    data=df,
                    outcome="等级评分",
                    group="组别",
                ),
                registry=reg,
            )
            assert rep.passed
            py_p = rep.python_result.p_values["two_sided"]
            r_p = rep.r_result.p_values["two_sided"]
            assert abs(py_p - r_p) < 1e-12

        t1 = run_analysis(
            AnalysisRequest(
                protocol_id="table1_clinical_v1",
                data=df,
                outcome="",
                group="组别",
                scale_overrides={"等级评分": "ordinal"},
            ),
            registry=reg,
        )
        hdr = next(r for r in t1.statistics["rows"] if r["var_type"] == "categorical")
        lvls = [r["level"] for r in t1.statistics["rows"] if r["var_type"] == "categorical_level"]
        assert lvls == ["1", "2", "3", "4"]
        assert hdr["distribution"] == "ordinal"
        assert "Mann-Whitney U" in hdr["test_method"]
        nar = generate_chinese_narrative(
            t1, cross_engine_summary={"supported": False, "passed": None}
        )
        assert "单引擎汇总（口径/结构已核）" in nar["results_section"]


def test_non_directional_protocols_and_nonexistent_reference_fallback(tmp_path):
    client = TestClient(create_app(work_root=tmp_path))
    prots = {p["id"]: p for p in client.get("/api/protocols").json()["protocols"]}
    # Confirm no Cox/KM protocols are registered in the 16-item catalog
    assert not any(k for k in prots if "cox" in k.lower() or "kaplan" in k.lower() or "survival" in k.lower())

    # Multi-group / contingency / regression protocols must disable one-sided alternative
    for pid in (
        "one_way_anova_tukey_v1",
        "kruskal_wallis_dunn_v1",
        "two_way_anova_v1",
        "chi_square_fisher_v1",
        "table1_clinical_v1",
        "linear_regression_v1",
        "logistic_regression_v1",
    ):
        assert prots[pid]["supports_alternative"] is False, pid

    # 3-group auto comparison forces two-sided with explicit warning
    rng = np.random.default_rng(11)
    df3 = pd.DataFrame(
        {
            "科室": ["内科"] * 15 + ["外科"] * 15 + ["重症"] * 15,
            "评分": rng.normal(50, 6, 45),
        }
    )
    reg = ProtocolRegistry.load_clinical()
    res3 = run_analysis(
        AnalysisRequest(
            protocol_id="auto_group_comparison_v1",
            data=df3,
            outcome="评分",
            group="科室",
            alternative="greater",
        ),
        registry=reg,
    )
    assert res3.parameters["alternative"] == "two-sided"
    assert any("不支持单侧方向" in w for w in res3.warnings)

    # Nonexistent reference_levels falls back identically across Python & R with warning
    df = _make_dataset()
    for pid, kwargs in (
        ("independent_t_test_student_v1", dict(outcome="SAS评分", group="护理分组", reference_levels={"护理分组": "不存在组"})),
        ("logistic_regression_v1", dict(outcome="30天再入院", predictors=("年龄", "性别"), reference_levels={"性别": "不存在性别"})),
        ("linear_regression_v1", dict(outcome="SAS评分", predictors=("年龄", "性别"), reference_levels={"性别": "不存在性别"})),
    ):
        req = AnalysisRequest(protocol_id=pid, data=df, **kwargs)
        py_res = run_analysis(req, registry=reg)
        assert any("回退默认参照" in w for w in py_res.warnings), (pid, py_res.warnings)
        if is_r_available():
            rep = cross_validate(req, registry=reg)
            assert rep.passed, [c for c in rep.failed_comparisons]

    # Single-engine audit markdown wording check
    md = render_audit_markdown(
        record=__import__("researchstat.audit", fromlist=["create_analysis_record"]).create_analysis_record(
            AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="护理分组"),
            run_analysis(
                AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="护理分组"),
                registry=reg,
            ),
            "table1",
        ),
        cross_engine_summary={"supported": False, "passed": None},
    )
    assert "单引擎汇总（口径/结构已核）" in md
