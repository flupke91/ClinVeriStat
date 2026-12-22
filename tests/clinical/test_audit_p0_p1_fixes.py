"""Regression tests for all V1.2 external audit P0, P1, and P2 fixes."""

from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from docx import Document
from fastapi.testclient import TestClient

from researchstat.audit import create_analysis_record
from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.figures import FigureKind, FigureRequest, render_analysis_figure
from researchstat.protocols import ProtocolRegistry
from researchstat.reporting import (
    export_docx_report,
    generate_chinese_narrative,
    render_audit_markdown,
)
from researchstat.validation.cross_engine import (
    ComparisonKind,
    _compare_mapping,
    cross_validate,
)
from researchstat.web import create_app


def _extract_docx_all_text(docx_path: Path) -> str:
    doc = Document(str(docx_path))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_p0_1_cross_engine_catches_missing_nested_dict_keys():
    py_map = {
        "overall": 0.01,
        "pairwise": {
            "中剂量-低剂量": {"p_value": 0.02, "mean_difference": 1.5},
            "低剂量-高剂量": {"p_value": 0.001, "mean_difference": -3.2},
        },
    }
    r_map = {
        "overall": 0.01,
        "pairwise": {
            "低剂量-高剂量": {"p_value": 0.001, "mean_difference": -3.2},
        },
    }
    comparisons = []
    _compare_mapping("p_values", py_map, r_map, ComparisonKind.PVALUE, comparisons)
    failed = [c for c in comparisons if not c.passed]
    assert len(failed) >= 2
    assert any("中剂量-低剂量" in c.path for c in failed)
    assert all("missing in R" in c.detail for c in failed)


@pytest.mark.skipif(not is_r_available(), reason="R engine not installed")
@pytest.mark.parametrize(
    "group_labels",
    [
        ["低剂量", "中剂量", "高剂量"],
        ["Dose-Low", "Dose-Mid", "Dose-High"],
    ],
)
def test_p0_1_chinese_and_hyphen_three_group_anova_and_kw(group_labels):
    rng = np.random.default_rng(101)
    reg = ProtocolRegistry.load_default()
    g1, g2, g3 = group_labels
    df_norm = pd.DataFrame(
        {
            "剂量组": [g1] * 20 + [g2] * 20 + [g3] * 20,
            "疗效评分": np.concatenate(
                [
                    rng.normal(50.0, 5.0, 20),
                    rng.normal(58.0, 5.0, 20),
                    rng.normal(67.0, 5.0, 20),
                ]
            ),
        }
    )
    rep_anova = cross_validate(
        AnalysisRequest(
            protocol_id="one_way_anova_tukey_v1",
            data=df_norm,
            outcome="疗效评分",
            group="剂量组",
            ci_level=0.95,
        ),
        registry=reg,
    )
    assert rep_anova.passed, rep_anova.failed_comparisons
    assert len(rep_anova.python_result.p_values["pairwise"]) == 3
    assert set(rep_anova.python_result.p_values["pairwise"].keys()) == set(
        rep_anova.r_result.p_values["pairwise"].keys()
    )

    df_skew = pd.DataFrame(
        {
            "剂量组": [g1] * 20 + [g2] * 20 + [g3] * 20,
            "疼痛指标": np.concatenate(
                [
                    rng.exponential(2.0, 20),
                    rng.exponential(5.0, 20),
                    rng.exponential(9.0, 20),
                ]
            ),
        }
    )
    rep_kw = cross_validate(
        AnalysisRequest(
            protocol_id="kruskal_wallis_dunn_v1",
            data=df_skew,
            outcome="疼痛指标",
            group="剂量组",
        ),
        registry=reg,
    )
    assert rep_kw.passed, rep_kw.failed_comparisons
    assert len(rep_kw.python_result.p_values["pairwise"]) == 3
    assert set(rep_kw.python_result.p_values["pairwise"].keys()) == set(
        rep_kw.r_result.p_values["pairwise"].keys()
    )


@pytest.mark.skipif(not is_r_available(), reason="R engine not installed")
def test_p0_2_mann_whitney_u_edge_cases():
    reg = ProtocolRegistry.load_default()

    # (a) All identical values -> P=1.0, never P=0.0
    df_all_ties = pd.DataFrame(
        {"grp": ["A"] * 8 + ["B"] * 8, "val": [3.0] * 16}
    )
    rep_ties = cross_validate(
        AnalysisRequest(protocol_id="mann_whitney_u_v1", data=df_all_ties, outcome="val", group="grp"),
        registry=reg,
    )
    assert rep_ties.passed, rep_ties.failed_comparisons
    assert rep_ties.python_result.p_values["two_sided"] == pytest.approx(1.0)
    assert rep_ties.r_result.p_values["two_sided"] == pytest.approx(1.0)

    # (b) Completely symmetric sample (U == mu, n=10+10) -> P=1.0
    vals_sym = np.array([1, 4, 5, 8, 9, 12, 13, 16, 17, 20, 2, 3, 6, 7, 10, 11, 14, 15, 18, 19], dtype=float)
    df_sym = pd.DataFrame(
        {"grp": ["A"] * 10 + ["B"] * 10, "val": vals_sym}
    )
    rep_sym = cross_validate(
        AnalysisRequest(protocol_id="mann_whitney_u_v1", data=df_sym, outcome="val", group="grp"),
        registry=reg,
    )
    assert rep_sym.passed, rep_sym.failed_comparisons
    assert rep_sym.python_result.p_values["two_sided"] == pytest.approx(1.0)
    assert rep_sym.r_result.p_values["two_sided"] == pytest.approx(1.0)

    # (c) Small sample without ties (n1=5, n2=5) -> exact test parity
    df_small = pd.DataFrame(
        {"grp": ["A"] * 5 + ["B"] * 5, "val": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}
    )
    rep_small = cross_validate(
        AnalysisRequest(protocol_id="mann_whitney_u_v1", data=df_small, outcome="val", group="grp"),
        registry=reg,
    )
    assert rep_small.passed, rep_small.failed_comparisons
    assert abs(
        rep_small.python_result.p_values["two_sided"]
        - rep_small.r_result.p_values["two_sided"]
    ) < 1e-6


@pytest.mark.skipif(not is_r_available(), reason="R engine not installed")
def test_p0_3_sparse_3x3_fisher_mc_cross_validation():
    reg = ProtocolRegistry.load_clinical()
    rows = (
        [("A", "X")] * 6
        + [("A", "Y")] * 1
        + [("A", "Z")] * 1
        + [("B", "X")] * 1
        + [("B", "Y")] * 5
        + [("B", "Z")] * 2
        + [("C", "X")] * 2
        + [("C", "Y")] * 1
        + [("C", "Z")] * 5
    )
    df_sparse = pd.DataFrame(rows, columns=["组别", "结局"])
    rep = cross_validate(
        AnalysisRequest(
            protocol_id="chi_square_fisher_v1",
            data=df_sparse,
            outcome="结局",
            group="组别",
        ),
        registry=reg,
    )
    assert rep.python_result.metadata["test_code"] == "fisher_mc"
    assert rep.r_result.metadata["test_code"] == "fisher_mc"
    assert rep.passed, rep.failed_comparisons
    assert any("Monte Carlo p-value diff" in c.detail for c in rep.comparisons)


@pytest.mark.skipif(not is_r_available(), reason="R engine not installed")
def test_p0_4_dirty_text_leading_zero_and_duplicate_pairs_http_400(tmp_path):
    reg = ProtocolRegistry.load_default()

    # Dirty string "未测" in outcome -> both t-test and MWU must match Python/R
    df_dirty = pd.DataFrame(
        {
            "grp": ["对照组"] * 10 + ["干预组"] * 10,
            "score": [12, 13, 14, 15, 16, 17, 18, 19, 20, "未测", 22, 23, 24, 25, 26, 27, 28, 29, 30, 31],
        }
    )
    for pid in ("independent_t_test_student_v1", "mann_whitney_u_v1"):
        rep = cross_validate(
            AnalysisRequest(protocol_id=pid, data=df_dirty, outcome="score", group="grp"),
            registry=reg,
        )
        assert rep.passed, (pid, rep.failed_comparisons)
        assert rep.python_result.statistics["n_group1"] == rep.r_result.statistics["n_group1"]

    # Leading-zero group labels "01" / "02" preserved as character in R
    df_zero = pd.DataFrame(
        {
            "grp": ["01"] * 10 + ["02"] * 10,
            "score": [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29],
        }
    )
    rep_zero = cross_validate(
        AnalysisRequest(
            protocol_id="independent_t_test_student_v1",
            data=df_zero,
            outcome="score",
            group="grp",
            reference_levels={"grp": "01"},
        ),
        registry=reg,
    )
    assert rep_zero.passed, rep_zero.failed_comparisons
    assert rep_zero.python_result.metadata["reference_group"] == "01"
    assert rep_zero.r_result.metadata["reference_group"] == "01"
    assert rep_zero.python_result.statistics["t"] > 0
    assert rep_zero.r_result.statistics["t"] > 0

    # Duplicate (paired_by, group) returns clean HTTP 400 (never 500)
    df_dup = pd.DataFrame(
        {
            "pid": ["P1", "P1", "P1", "P2", "P2", "P3", "P3"],
            "time": ["前", "前", "后", "前", "后", "前", "后"],
            "val": [10, 11, 15, 12, 17, 14, 19],
        }
    )
    client = TestClient(create_app(work_root=tmp_path))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("dup.csv", df_dup.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    assert r_up.status_code == 200
    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": r_up.json()["dataset_id"],
            "final_protocol_id": "paired_t_test_v1",
            "group": "time",
            "paired_by": "pid",
            "outcome": "val",
            "cross_validate_r": True,
        },
    )
    assert r_exec.status_code == 400
    assert "重复记录" in r_exec.json()["detail"]


def test_p0_5_ordinal_forced_nonparametric_and_chinese_table1_order():
    reg = ProtocolRegistry.load_clinical()
    rng = np.random.default_rng(77)

    # Normal-looking numeric score explicitly overridden to ordinal -> MUST route to non-parametric
    df_ord2 = pd.DataFrame(
        {
            "组别": ["对照组"] * 25 + ["干预组"] * 25,
            "score": np.concatenate([rng.normal(10, 2, 25), rng.normal(13, 2, 25)]),
            "x_ord": rng.normal(50, 8, 50),
        }
    )
    req_cmp2 = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df_ord2,
        outcome="score",
        group="组别",
        scale_overrides={"score": "ordinal"},
    )
    res_cmp2 = run_analysis(req_cmp2, registry=reg)
    assert res_cmp2.metadata["selected_protocol_id"] == "mann_whitney_u_v1"
    assert res_cmp2.decision_trace[0].check_name == "scale_override_ordinal"
    if is_r_available():
        rep2 = cross_validate(req_cmp2, registry=reg)
        assert rep2.passed, rep2.failed_comparisons

    df_ord3 = pd.DataFrame(
        {
            "组别": ["A"] * 15 + ["B"] * 15 + ["C"] * 15,
            "score": np.concatenate([rng.normal(10, 2, 15), rng.normal(12, 2, 15), rng.normal(15, 2, 15)]),
        }
    )
    req_cmp3 = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df_ord3,
        outcome="score",
        group="组别",
        scale_overrides={"score": "ordinal"},
    )
    res_cmp3 = run_analysis(req_cmp3, registry=reg)
    assert res_cmp3.metadata["selected_protocol_id"] == "kruskal_wallis_dunn_v1"
    if is_r_available():
        rep3 = cross_validate(req_cmp3, registry=reg)
        assert rep3.passed, rep3.failed_comparisons

    req_corr = AnalysisRequest(
        protocol_id="auto_correlation_v1",
        data=df_ord2,
        outcome="score",
        predictors=("x_ord",),
        scale_overrides={"score": "ordinal"},
    )
    res_corr = run_analysis(req_corr, registry=reg)
    assert res_corr.metadata["selected_protocol_id"] == "spearman_correlation_v1"
    if is_r_available():
        rep_c = cross_validate(req_corr, registry=reg)
        assert rep_c.passed, rep_c.failed_comparisons

    # Chinese severity levels in Table 1 must sort 轻度 < 中度 < 重度 (not Unicode 中 < 轻 < 重)
    df_sev = pd.DataFrame(
        {
            "分组": ["对照组"] * 30 + ["干预组"] * 30,
            "严重程度": (["轻度"] * 5 + ["中度"] * 10 + ["重度"] * 15)
            + (["轻度"] * 18 + ["中度"] * 8 + ["重度"] * 4),
        }
    )
    t1 = run_analysis(
        AnalysisRequest(
            protocol_id="table1_clinical_v1",
            data=df_sev,
            outcome="",
            group="分组",
            scale_overrides={"严重程度": "ordinal"},
        ),
        registry=reg,
    )
    lvls = [r["level"] for r in t1.statistics["rows"] if r["var_type"] == "categorical_level"]
    assert lvls == ["轻度", "中度", "重度"]


@pytest.mark.skipif(not is_r_available(), reason="R engine not installed")
def test_p1_2_anova_tukey_ci_level_and_ttest_pearson_cis():
    reg = ProtocolRegistry.load_default()
    rng = np.random.default_rng(2026)

    df3 = pd.DataFrame(
        {
            "g": ["A"] * 15 + ["B"] * 15 + ["C"] * 15,
            "y": np.concatenate([rng.normal(10, 2, 15), rng.normal(14, 2, 15), rng.normal(19, 2, 15)]),
        }
    )
    rep95 = cross_validate(
        AnalysisRequest(protocol_id="one_way_anova_tukey_v1", data=df3, outcome="y", group="g", ci_level=0.95),
        registry=reg,
    )
    rep99 = cross_validate(
        AnalysisRequest(protocol_id="one_way_anova_tukey_v1", data=df3, outcome="y", group="g", ci_level=0.99),
        registry=reg,
    )
    assert rep95.passed and rep99.passed
    p95 = rep95.python_result.p_values["pairwise"]["A-B"]
    p99 = rep99.python_result.p_values["pairwise"]["A-B"]
    assert (p99["ci_upper"] - p99["ci_lower"]) > (p95["ci_upper"] - p95["ci_lower"])

    # Independent t-test mean_diff CI parity
    df2 = pd.DataFrame(
        {"g": ["A"] * 20 + ["B"] * 20, "y": np.concatenate([rng.normal(10, 3, 20), rng.normal(15, 3, 20)])}
    )
    rep_t = cross_validate(
        AnalysisRequest(protocol_id="independent_t_test_student_v1", data=df2, outcome="y", group="g", ci_level=0.99),
        registry=reg,
    )
    assert rep_t.passed, rep_t.failed_comparisons
    assert "mean_diff_ci_lower" in rep_t.python_result.statistics
    assert "mean_diff_ci_upper" in rep_t.python_result.statistics

    # Paired t-test mean_diff CI parity
    df_p = pd.DataFrame(
        {
            "pid": [f"P{i}" for i in range(15)] * 2,
            "time": ["前"] * 15 + ["后"] * 15,
            "y": np.concatenate([rng.normal(20, 4, 15), rng.normal(16, 4, 15)]),
        }
    )
    rep_pt = cross_validate(
        AnalysisRequest(protocol_id="paired_t_test_v1", data=df_p, outcome="y", group="time", paired_by="pid", ci_level=0.99),
        registry=reg,
    )
    assert rep_pt.passed, rep_pt.failed_comparisons
    assert "mean_diff_ci_lower" in rep_pt.python_result.statistics

    # Pearson Fisher-z CI parity
    x = rng.normal(0, 1, 40)
    df_corr = pd.DataFrame({"x": x, "y": 0.6 * x + rng.normal(0, 0.8, 40)})
    rep_r = cross_validate(
        AnalysisRequest(protocol_id="pearson_correlation_v1", data=df_corr, outcome="y", predictors=("x",), ci_level=0.99),
        registry=reg,
    )
    assert rep_r.passed, rep_r.failed_comparisons
    assert "r_ci_lower" in rep_r.python_result.statistics
    assert "r_ci_upper" in rep_r.python_result.statistics


def test_p1_4_p1_5_p1_3_exports_figures_and_server_alternative_guard(tmp_path):
    rng = np.random.default_rng(42)
    n = 100
    grp = np.array(["常规护理组"] * 50 + ["循证干预组"] * 50)
    age = np.round(rng.normal(62, 8, n), 1)
    sas = np.where(grp == "循证干预组", rng.normal(44, 5, n), rng.normal(54, 5, n))
    logits = -3.0 + 0.04 * age - 1.2 * (grp == "循证干预组")
    readm = np.where(rng.random(n) < 1 / (1 + np.exp(-logits)), "再入院", "未再入院")
    df = pd.DataFrame({"护理分组": grp, "年龄": age, "SAS评分": sas, "30天再入院": readm})

    # P1-4: Table 1 docx & markdown headings + P= prefix
    reg = ProtocolRegistry.load_clinical()
    req_t1 = AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="护理分组")
    res_t1 = run_analysis(req_t1, registry=reg)
    single_summary = {"supported": False, "passed": None, "total_comparisons": 0}
    nar_t1 = generate_chinese_narrative(res_t1, cross_engine_summary=single_summary)
    assert "（P<0.001）" in nar_t1["results_section"] or "（P=" in nar_t1["results_section"]
    docx_t1 = export_docx_report(
        res_t1, tmp_path / "t1.docx", narrative=nar_t1, cross_engine_summary=single_summary
    )
    txt_t1 = _extract_docx_all_text(docx_t1)
    assert "计算引擎与统计口径说明" in txt_t1
    assert "Python / R 双引擎交叉验证记录" not in txt_t1
    assert "对比指标数：0" not in txt_t1
    assert "单引擎汇总（口径/结构已核）" in txt_t1

    md_t1 = render_audit_markdown(create_analysis_record(req_t1, res_t1, "t1"), cross_engine_summary=single_summary)
    assert "## 计算引擎与统计口径说明" in md_t1
    assert "## Python / R 双引擎交叉验证" not in md_t1

    # P1-4 + P1-5 + P1-3 via Web API: Logistic forest plot, Chi2 bar chart + alpha note, alternative guard
    client = TestClient(create_app(work_root=tmp_path / "web"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("clinical.csv", df.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    ds_id = r_up.json()["dataset_id"]

    r_lr = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "logistic_regression_v1",
            "outcome": "30天再入院",
            "predictors": ["年龄", "护理分组"],
            "alpha": 0.05,
            "ci_level": 0.99,
            "cross_validate_r": is_r_available(),
            "generate_figure": True,
        },
    )
    assert r_lr.status_code == 200
    assert "png" in r_lr.json()["figure_urls"]
    assert "svg" in r_lr.json()["figure_urls"]
    svg_lr = html.unescape(client.get(r_lr.json()["figure_urls"]["svg"]).text)
    assert "99% CI" in svg_lr
    assert client.get(r_lr.json()["figure_urls"]["png"]).content[:4] == b"\x89PNG"

    r_chi = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "chi_square_fisher_v1",
            "group": "护理分组",
            "outcome": "30天再入院",
            "alpha": 0.01,
            "alternative": "greater",
            "cross_validate_r": is_r_available(),
            "generate_figure": True,
        },
    )
    assert r_chi.status_code == 200
    body_chi = r_chi.json()
    assert body_chi["result"]["parameters"].get("alternative", "two-sided") == "two-sided"
    assert any("不支持单侧检验方向" in w for w in body_chi["result"]["warnings"])
    assert any("检验水准 α = 0.01" in fn for fn in body_chi["three_line_table"]["footnotes"])
    assert "png" in body_chi["figure_urls"]
    assert client.get(body_chi["figure_urls"]["png"]).content[:4] == b"\x89PNG"

    # P1-5: Kruskal-Wallis boxplot renders Dunn float pairwise stars without error
    df3 = pd.DataFrame(
        {
            "组别": ["低"] * 15 + ["中"] * 15 + ["高"] * 15,
            "值": np.concatenate([rng.exponential(1.0, 15), rng.exponential(4.0, 15), rng.exponential(10.0, 15)]),
        }
    )
    kw_res = run_analysis(
        AnalysisRequest(protocol_id="kruskal_wallis_dunn_v1", data=df3, outcome="值", group="组别"),
        registry=reg,
    )
    kw_paths = render_analysis_figure(
        FigureRequest(
            kind=FigureKind.BOXPLOT,
            data=df3,
            group="组别",
            y="值",
            analysis_result=kw_res,
            analysis_id="kw-stars",
            dpi=300,
        ),
        tmp_path / "kw_fig",
        export_png=True,
        cjk_font=True,
        title="KW 事后星号测试",
    )
    assert kw_paths["png"].is_file() and kw_paths["png"].stat().st_size > 5000


def test_re_review_residual_fixes(tmp_path):
    from researchstat.engine.models import AnalysisResult, EngineInfo
    from researchstat.engine.python_engine import _sort_ordinal_levels
    from researchstat.figures import FigureKind, FigureRequest, render_analysis_figure

    reg = ProtocolRegistry.load_clinical()

    # 1. Bool predictor & leading-zero string code predictor in linear/logistic regression
    if is_r_available():
        rng = np.random.default_rng(303)
        n = 60
        flag = rng.choice([True, False], size=n)
        code = rng.choice(["01", "02"], size=n)
        age = rng.normal(55, 8, size=n)
        y_lin = 10.0 + 0.3 * age + 4.0 * flag.astype(float) - 2.5 * (code == "02").astype(float) + rng.normal(0, 1.5, n)
        logits = -3.0 + 0.05 * age + 1.1 * flag.astype(float) - 0.8 * (code == "02").astype(float)
        y_bin = np.where(rng.random(n) < 1 / (1 + np.exp(-logits)), "Event", "No")
        df_reg = pd.DataFrame({"age": age, "flag": flag, "code": code, "y_lin": y_lin, "y_bin": y_bin})

        rep_lin = cross_validate(
            AnalysisRequest(protocol_id="linear_regression_v1", data=df_reg, outcome="y_lin", predictors=("age", "flag", "code")),
            registry=reg,
        )
        assert rep_lin.passed, rep_lin.failed_comparisons
        assert "flag" in rep_lin.python_result.statistics["coefficients"]
        assert "code_02" in rep_lin.python_result.statistics["coefficients"]

        rep_lr = cross_validate(
            AnalysisRequest(protocol_id="logistic_regression_v1", data=df_reg, outcome="y_bin", predictors=("age", "flag", "code")),
            registry=reg,
        )
        assert rep_lr.passed, rep_lr.failed_comparisons
        # 4b. English negative prefix "No" -> positive event MUST be "Event" across both engines
        assert rep_lr.python_result.metadata["positive_label"] == "Event"
        assert rep_lr.r_result.metadata["positive_label"] == "Event"

        # 2. Asymmetric small-sample MWU without ties (n1=5, n2=10)
        df_asym = pd.DataFrame(
            {"grp": ["A"] * 5 + ["B"] * 10, "val": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]}
        )
        rep_asym = cross_validate(
            AnalysisRequest(protocol_id="mann_whitney_u_v1", data=df_asym, outcome="val", group="grp"),
            registry=reg,
        )
        assert rep_asym.passed, rep_asym.failed_comparisons

        # 3. Dirty text "未测" in correlation x column
        df_corr_dirty = pd.DataFrame(
            {
                "x": [1, 2, 3, 4, 5, 6, 7, 8, 9, "未测", 11, 12],
                "y": [2, 4, 5, 8, 10, 11, 15, 16, 17, 20, 22, 25],
            }
        )
        for pid in ("pearson_correlation_v1", "auto_correlation_v1"):
            rep_cd = cross_validate(
                AnalysisRequest(protocol_id=pid, data=df_corr_dirty, outcome="y", predictors=("x",)),
                registry=reg,
            )
            assert rep_cd.passed, (pid, rep_cd.failed_comparisons)

        # 4. Perfect linear r = 1.0 float boundary in Pearson
        xs = np.arange(1, 21, dtype=float)
        df_perf = pd.DataFrame({"x": xs, "y": 2.0 * xs})
        rep_perf = cross_validate(
            AnalysisRequest(protocol_id="pearson_correlation_v1", data=df_perf, outcome="y", predictors=("x",)),
            registry=reg,
        )
        assert rep_perf.passed, rep_perf.failed_comparisons
        assert "r_ci_lower" not in rep_perf.python_result.statistics
        assert "r_ci_lower" not in rep_perf.r_result.statistics

    # 5. Ordinal efficacy vocab order: 恶化 < 无效 < 有效
    assert _sort_ordinal_levels(["有效", "恶化", "无效"]) == ["恶化", "无效", "有效"]

    # 6. Version 1.2.0 in audit_record + hash salt consistency across /privacy -> /missing-codes
    df_web = pd.DataFrame(
        {
            "患者姓名": ["张三", "李四", "王五", "赵六", "孙七", "周八"],
            "grp": ["A", "A", "A", "B", "B", "B"],
            "cost": [100, 200, 999, 150, 250, 300],
        }
    )
    client = TestClient(create_app(work_root=tmp_path / "web_re"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("salt.csv", df_web.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    ds_id = r_up.json()["dataset_id"]

    r_priv = client.post(f"/api/datasets/{ds_id}/privacy", json={"enabled": True, "mode": "hash"})
    assert r_priv.status_code == 200
    hash_before = r_priv.json()["preview_rows"][0]["患者姓名"]

    r_miss = client.post(f"/api/datasets/{ds_id}/missing-codes", json={"enabled": True, "codes": ["999"]})
    assert r_miss.status_code == 200
    hash_after = r_miss.json()["preview_rows"][0]["患者姓名"]
    assert hash_before == hash_after

    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "independent_t_test_student_v1",
            "group": "grp",
            "outcome": "cost",
            "cross_validate_r": False,
            "generate_figure": False,
        },
    )
    assert r_exec.status_code == 200
    assert r_exec.json()["audit_record"]["software_version"] == "1.2.0"

    # 7. Extreme small OR forest plot does not raise negative xerr ValueError
    fake_lr = AnalysisResult(
        protocol_id="logistic_regression_v1",
        method="logistic_regression",
        engine=EngineInfo(name="Python", version="3.12"),
        statistics={
            "coefficients": {
                "const": {"estimate": 0.0, "std_error": 0.1, "z": 0.0, "p_value": 1.0, "or": 1.0, "or_ci_lower": 0.8, "or_ci_upper": 1.2},
                "extreme_var": {"estimate": -11.5, "std_error": 2.3, "z": -5.0, "p_value": 1e-6, "or": 1e-5, "or_ci_lower": 1e-7, "or_ci_upper": 1e-3},
            }
        },
        p_values={},
        effect_size={},
        assumptions=[],
        warnings=[],
        parameters={"alpha": 0.05, "ci_level": 0.95},
        metadata={},
    )
    fpaths = render_analysis_figure(
        FigureRequest(
            kind=FigureKind.FOREST,
            data=df_web.head(1),
            analysis_result=fake_lr,
            analysis_id="extreme-or",
            dpi=300,
        ),
        tmp_path / "extreme_forest",
        export_png=True,
        cjk_font=True,
        title="极端 OR 森林图保护测试",
    )
    assert fpaths["png"].is_file() and fpaths["png"].stat().st_size > 2000

