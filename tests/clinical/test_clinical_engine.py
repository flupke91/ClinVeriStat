import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm

from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.protocols import ProtocolRegistry
from researchstat.validation import cross_validate


def test_clinical_registry_extends_without_breaking_default():
    default_reg = ProtocolRegistry.load_default()
    clinical_reg = ProtocolRegistry.load_clinical()
    assert len(default_reg) == 11
    assert len(clinical_reg) == 16
    for pid in (
        "table1_clinical_v1",
        "auto_group_comparison_v1",
        "chi_square_fisher_v1",
        "auto_correlation_v1",
        "logistic_regression_v1",
    ):
        assert pid in clinical_reg


def test_table1_mixed_variables():
    rng = np.random.default_rng(10)
    data = pd.DataFrame(
        {
            "分组": ["对照组"] * 30 + ["干预组"] * 30,
            "年龄": np.concatenate([rng.normal(55, 6, 30), rng.normal(56, 6, 30)]),
            "住院费用": np.concatenate([rng.exponential(5000, 30), rng.exponential(3500, 30)]),
            "性别": rng.choice(["男", "女"], size=60),
        }
    )
    res = run_analysis(
        AnalysisRequest(
            protocol_id="table1_clinical_v1",
            data=data,
            outcome="",
            group="分组",
        )
    )
    assert res.method == "table_one"
    assert res.statistics["total_n"] == 60
    var_names = [r["variable"] for r in res.statistics["rows"]]
    assert "年龄" in var_names
    assert "住院费用" in var_names
    assert "性别" in var_names


def test_auto_group_comparison_all_branches():
    rng = np.random.default_rng(42)

    # 1) 2 groups, normal, equal variance -> Student t
    df_student = pd.DataFrame(
        {
            "group": ["A"] * 25 + ["B"] * 25,
            "val": np.concatenate([rng.normal(10, 2, 25), rng.normal(12, 2, 25)]),
        }
    )
    r1 = run_analysis(
        AnalysisRequest(protocol_id="auto_group_comparison_v1", data=df_student, outcome="val", group="group")
    )
    assert r1.metadata["selected_protocol_id"] == "independent_t_test_student_v1"
    assert len(r1.decision_trace) >= 3

    # 2) 2 groups, normal, unequal variance -> Welch t
    df_welch = pd.DataFrame(
        {
            "group": ["A"] * 30 + ["B"] * 30,
            "val": np.concatenate([rng.normal(10, 1.0, 30), rng.normal(12, 8.0, 30)]),
        }
    )
    r2 = run_analysis(
        AnalysisRequest(protocol_id="auto_group_comparison_v1", data=df_welch, outcome="val", group="group")
    )
    assert r2.metadata["selected_protocol_id"] == "independent_t_test_welch_v1"

    # 3) 2 groups, skewed -> Mann-Whitney U
    df_skew2 = pd.DataFrame(
        {
            "group": ["A"] * 30 + ["B"] * 30,
            "val": np.concatenate([rng.exponential(2.0, 30), rng.exponential(5.0, 30)]),
        }
    )
    r3 = run_analysis(
        AnalysisRequest(protocol_id="auto_group_comparison_v1", data=df_skew2, outcome="val", group="group")
    )
    assert r3.metadata["selected_protocol_id"] == "mann_whitney_u_v1"

    # 4) 3 groups, normal, equal variance -> ANOVA + Tukey
    df_anova = pd.DataFrame(
        {
            "group": ["A"] * 20 + ["B"] * 20 + ["C"] * 20,
            "val": np.concatenate([
                rng.normal(10, 2, 20),
                rng.normal(13, 2, 20),
                rng.normal(16, 2, 20),
            ]),
        }
    )
    r4 = run_analysis(
        AnalysisRequest(protocol_id="auto_group_comparison_v1", data=df_anova, outcome="val", group="group")
    )
    assert r4.metadata["selected_protocol_id"] == "one_way_anova_tukey_v1"

    # 5) 3 groups, skewed -> Kruskal-Wallis + Dunn
    df_kw = pd.DataFrame(
        {
            "group": ["A"] * 25 + ["B"] * 25 + ["C"] * 25,
            "val": np.concatenate([
                rng.exponential(1.0, 25),
                rng.exponential(3.0, 25),
                rng.exponential(6.0, 25),
            ]),
        }
    )
    r5 = run_analysis(
        AnalysisRequest(protocol_id="auto_group_comparison_v1", data=df_kw, outcome="val", group="group")
    )
    assert r5.metadata["selected_protocol_id"] == "kruskal_wallis_dunn_v1"


def test_chi_square_and_fisher_auto_switching():
    # Large 2x2 -> Pearson chi2
    rows_big = (
        [("A", "Yes")] * 30
        + [("A", "No")] * 20
        + [("B", "Yes")] * 15
        + [("B", "No")] * 35
    )
    r_big = run_analysis(
        AnalysisRequest(
            protocol_id="chi_square_fisher_v1",
            data=pd.DataFrame(rows_big, columns=["grp", "out"]),
            outcome="out",
            group="grp",
        )
    )
    assert r_big.metadata["test_code"] == "chi2_pearson"
    assert r_big.effect_size["cramers_v"] > 0

    # N >= 40, 1 <= min_expected < 5 -> Yates continuity correction
    rows_yates = (
        [("A", "Yes")] * 3
        + [("A", "No")] * 17
        + [("B", "Yes")] * 4
        + [("B", "No")] * 26
    )
    r_yates = run_analysis(
        AnalysisRequest(
            protocol_id="chi_square_fisher_v1",
            data=pd.DataFrame(rows_yates, columns=["grp", "out"]),
            outcome="out",
            group="grp",
        )
    )
    assert r_yates.metadata["test_code"] == "chi2_yates"

    # Small N < 40 -> Fisher exact
    rows_small = (
        [("A", "Yes")] * 7
        + [("A", "No")] * 3
        + [("B", "Yes")] * 2
        + [("B", "No")] * 8
    )
    r_small = run_analysis(
        AnalysisRequest(
            protocol_id="chi_square_fisher_v1",
            data=pd.DataFrame(rows_small, columns=["grp", "out"]),
            outcome="out",
            group="grp",
        )
    )
    assert r_small.metadata["test_code"] == "fisher_exact"


def test_auto_correlation_branching():
    rng = np.random.default_rng(7)
    x_norm = rng.normal(0, 1, 50)
    y_norm = 0.7 * x_norm + rng.normal(0, 0.5, 50)
    r_p = run_analysis(
        AnalysisRequest(
            protocol_id="auto_correlation_v1",
            data=pd.DataFrame({"x": x_norm, "y": y_norm}),
            outcome="y",
            predictors=("x",),
        )
    )
    assert r_p.metadata["selected_protocol_id"] == "pearson_correlation_v1"

    x_skew = rng.exponential(2.0, 50)
    y_skew = x_skew ** 2 + rng.exponential(1.0, 50)
    r_s = run_analysis(
        AnalysisRequest(
            protocol_id="auto_correlation_v1",
            data=pd.DataFrame({"x": x_skew, "y": y_skew}),
            outcome="y",
            predictors=("x",),
        )
    )
    assert r_s.metadata["selected_protocol_id"] == "spearman_correlation_v1"


def test_logistic_regression_matches_statsmodels():
    rng = np.random.default_rng(12)
    n = 120
    age = rng.normal(55, 10, n)
    grp = rng.choice(["对照", "干预"], size=n)
    logit_p = -1.5 + 0.05 * (age - 55) + 0.9 * (grp == "干预")
    p = 1 / (1 + np.exp(-logit_p))
    y = rng.binomial(1, p)

    df = pd.DataFrame({"年龄": age, "组别": grp, "再入院": y})
    res = run_analysis(
        AnalysisRequest(
            protocol_id="logistic_regression_v1",
            data=df,
            outcome="再入院",
            predictors=("年龄", "组别"),
        )
    )

    x_ref = pd.DataFrame({"年龄": age, "组别_干预": (grp == "干预").astype(float)})
    ref_model = sm.Logit(y, sm.add_constant(x_ref)).fit(disp=False)

    assert res.statistics["coefficients"]["年龄"]["estimate"] == pytest.approx(
        ref_model.params["年龄"], rel=1e-6
    )
    assert res.statistics["coefficients"]["组别_干预"]["or"] == pytest.approx(
        np.exp(ref_model.params["组别_干预"]), rel=1e-6
    )
    assert res.statistics["aic"] == pytest.approx(ref_model.aic, rel=1e-6)


@pytest.mark.skipif(not is_r_available(), reason="R runtime is not available")
def test_clinical_cross_engine_r():
    rng = np.random.default_rng(12)
    n = 100
    age = rng.normal(55, 10, n)
    grp = rng.choice(["对照", "干预"], size=n)
    logit_p = -0.8 + 0.04 * (age - 55) + 0.8 * (grp == "干预")
    y = rng.binomial(1, 1 / (1 + np.exp(-logit_p)))
    df = pd.DataFrame({"年龄": age, "组别": grp, "再入院": y})

    rep_log = cross_validate(
        AnalysisRequest(
            protocol_id="logistic_regression_v1",
            data=df,
            outcome="再入院",
            predictors=("年龄", "组别"),
        )
    )
    assert rep_log.passed, rep_log.failed_comparisons

    rep_chi = cross_validate(
        AnalysisRequest(
            protocol_id="chi_square_fisher_v1",
            data=df,
            outcome="再入院",
            group="组别",
        )
    )
    assert rep_chi.passed, rep_chi.failed_comparisons

    rep_cmp = cross_validate(
        AnalysisRequest(
            protocol_id="auto_group_comparison_v1",
            data=df,
            outcome="年龄",
            group="组别",
        )
    )
    assert rep_cmp.passed, rep_cmp.failed_comparisons


def test_regression_vif_auc_epv_diagnostics_dual_engine_and_reporting():
    from researchstat.reporting import build_three_line_table_data, generate_chinese_narrative

    rng = np.random.default_rng(123)
    n = 48
    x1 = rng.normal(50, 10, n)
    x2 = x1 + rng.normal(0, 1.0, n)  # Intentional high collinearity (VIF >> 10)
    x3 = rng.normal(0, 1, n)
    y_lin = 2.0 + 0.5 * x1 - 0.1 * x3 + rng.normal(0, 2.0, n)
    # Sparse events for EPV < 10 check (4 predictors, ~12 events -> EPV ~3)
    logit_p = -1.2 + 0.06 * (x1 - 50) + 0.6 * x3
    y_bin = rng.binomial(1, 1 / (1 + np.exp(-logit_p)))
    df = pd.DataFrame({"x1": x1, "x2": x2, "x3": x3, "x4": rng.normal(0, 1, n), "y_lin": y_lin, "y_bin": y_bin})

    reg = ProtocolRegistry.load_clinical()
    req_lin = AnalysisRequest(protocol_id="linear_regression_v1", data=df, outcome="y_lin", predictors=("x1", "x2", "x3"))
    res_lin = run_analysis(req_lin, registry=reg)
    assert res_lin.statistics["max_vif"] >= 10.0
    assert any("严重多重共线性" in w for w in res_lin.warnings)
    tbl_lin = build_three_line_table_data(res_lin)
    assert any("VIF=" in fn and "严重共线性" in fn for fn in tbl_lin.footnotes)
    nar_lin = generate_chinese_narrative(res_lin)
    assert "最大 VIF=" in nar_lin["results_section"]

    req_lr = AnalysisRequest(protocol_id="logistic_regression_v1", data=df, outcome="y_bin", predictors=("x1", "x2", "x3", "x4"))
    res_lr = run_analysis(req_lr, registry=reg)
    assert 0.5 <= res_lr.statistics["auc"] <= 1.0
    assert res_lr.statistics["epv"] < 10.0
    assert any("EPV=" in w and "过拟合" in w for w in res_lr.warnings)
    tbl_lr = build_three_line_table_data(res_lr)
    assert any("ROC-AUC" in fn and "EPV=" in fn and "过拟合" in fn for fn in tbl_lr.footnotes)
    nar_lr = generate_chinese_narrative(res_lr)
    assert "ROC-AUC=" in nar_lr["results_section"]
    assert "EPV=" in nar_lr["results_section"]

    if is_r_available():
        rep_lin = cross_validate(req_lin, registry=reg)
        assert rep_lin.passed, rep_lin.failed_comparisons
        rep_lr = cross_validate(req_lr, registry=reg)
        assert rep_lr.passed, rep_lr.failed_comparisons

