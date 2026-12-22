"""V1.1 Clinical Workbench tests: custom alpha/CI, one-sided direction, multi-ref, ordinal override."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.protocols import ProtocolRegistry
from researchstat.reporting import build_three_line_table_data, generate_chinese_narrative
from researchstat.validation import cross_validate
from researchstat.web import create_app


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(work_root=tmp_path))


def _make_clinical_df() -> pd.DataFrame:
    rng = np.random.default_rng(123)
    n = 90
    grp = np.array(["常规护理组"] * 45 + ["循证干预组"] * 45)
    stage = rng.choice([1, 2, 3], size=n)
    sex = rng.choice(["男", "女"], size=n)
    age = rng.normal(58, 9, size=n)
    sas = np.where(grp == "循证干预组", rng.normal(42, 6, size=n), rng.normal(51, 6, size=n))
    cost = np.where(grp == "循证干预组", rng.lognormal(9.1, 0.45, size=n), rng.lognormal(9.6, 0.45, size=n))
    logits = -4.0 + 0.04 * age + 0.7 * (stage == 3) - 0.8 * (grp == "循证干预组") + 0.3 * (sex == "男")
    prob = 1.0 / (1.0 + np.exp(-logits))
    readm = np.where(rng.random(n) < prob, "再入院", "未再入院")
    return pd.DataFrame(
        {
            "护理分组": grp,
            "性别": sex,
            "疾病分期": stage,
            "年龄": np.round(age, 1),
            "SAS评分": np.round(sas, 2),
            "住院费用": np.round(cost, 2),
            "30天再入院": readm,
        }
    )


def test_branding_and_enriched_16_protocols_api(client):
    r_brand = client.get("/api/branding")
    assert r_brand.status_code == 200
    assert r_brand.json()["app_name"]

    r_prot = client.get("/api/protocols")
    assert r_prot.status_code == 200
    body = r_prot.json()
    assert body["total"] == 16
    by_id = {p["id"]: p for p in body["protocols"]}
    assert by_id["table1_clinical_v1"]["dual_engine"] is False
    assert by_id["table1_clinical_v1"]["menu_group"] == "baseline"
    assert by_id["independent_t_test_student_v1"]["supports_alternative"] is True
    assert by_id["one_way_anova_tukey_v1"]["supports_alternative"] is False
    assert by_id["logistic_regression_v1"]["supports_positive_label"] is True
    assert by_id["logistic_regression_v1"]["supports_reference_levels"] is True


def test_custom_alpha_and_99_ci_linear_and_logistic_cross_engine():
    df = _make_clinical_df()
    reg = ProtocolRegistry.load_clinical()

    req_lin = AnalysisRequest(
        protocol_id="linear_regression_v1",
        data=df,
        outcome="SAS评分",
        predictors=("年龄", "疾病分期", "护理分组"),
        alpha=0.01,
        ci_level=0.99,
        reference_levels={"护理分组": "常规护理组", "疾病分期": "2"},
        scale_overrides={"疾病分期": "nominal"},
    )
    py_lin = run_analysis(req_lin, registry=reg)
    tbl_lin = build_three_line_table_data(py_lin)
    nar_lin = generate_chinese_narrative(py_lin)
    assert "99% CI" in tbl_lin.headers
    assert "α = 0.01" in " ".join(tbl_lin.footnotes)
    assert "疾病分期=2" in " ".join(tbl_lin.footnotes)
    assert "99% CI" in nar_lin["methods_section"]
    assert "疾病分期_2" not in py_lin.statistics["coefficients"]
    if is_r_available():
        rep_lin = cross_validate(req_lin, registry=reg)
        assert rep_lin.passed, [c for c in rep_lin.failed_comparisons]

    req_lr = AnalysisRequest(
        protocol_id="logistic_regression_v1",
        data=df,
        outcome="30天再入院",
        predictors=("年龄", "性别", "疾病分期", "护理分组"),
        alpha=0.01,
        ci_level=0.99,
        positive_label="再入院",
        reference_levels={"护理分组": "常规护理组", "性别": "女", "疾病分期": "1"},
        scale_overrides={"疾病分期": "nominal"},
    )
    py_lr = run_analysis(req_lr, registry=reg)
    tbl_lr = build_three_line_table_data(py_lr)
    nar_lr = generate_chinese_narrative(py_lr)
    assert "OR (99% CI)" in tbl_lr.headers
    assert "置信水平 99%" in " ".join(tbl_lr.footnotes)
    assert "性别=女" in " ".join(tbl_lr.footnotes)
    assert "疾病分期=1" in " ".join(tbl_lr.footnotes)
    assert "99% CI" in nar_lr["methods_section"]
    if is_r_available():
        rep_lr = cross_validate(req_lr, registry=reg)
        assert rep_lr.passed, [c for c in rep_lr.failed_comparisons]


def test_unambiguous_one_sided_direction_python_and_r():
    df = _make_clinical_df()
    reg = ProtocolRegistry.load_clinical()

    for pid in ("independent_t_test_student_v1", "mann_whitney_u_v1", "auto_group_comparison_v1"):
        for alt in ("less", "greater"):
            req = AnalysisRequest(
                protocol_id=pid,
                data=df,
                outcome="SAS评分" if "t_test" in pid else "住院费用",
                group="护理分组",
                alpha=0.05,
                alternative=alt,
                reference_levels={"护理分组": "常规护理组"},
            )
            res = run_analysis(req, registry=reg)
            assert res.metadata["target_group"] == "循证干预组"
            assert res.metadata["reference_group"] == "常规护理组"
            assert "one_sided" in res.p_values
            nar = generate_chinese_narrative(res)
            expected_sym = "<" if alt == "less" else ">"
            assert f"循证干预组 {expected_sym} 常规护理组" in nar["methods_section"]
            if is_r_available():
                rep = cross_validate(req, registry=reg)
                assert rep.passed, [c for c in rep.failed_comparisons]

    # Verify directional consistency: since 循证干预组 < 常规护理组, p(less) << p(greater)
    p_less = run_analysis(
        AnalysisRequest(
            protocol_id="independent_t_test_student_v1",
            data=df,
            outcome="SAS评分",
            group="护理分组",
            alternative="less",
            reference_levels={"护理分组": "常规护理组"},
        ),
        registry=reg,
    ).p_values["one_sided"]
    p_greater = run_analysis(
        AnalysisRequest(
            protocol_id="independent_t_test_student_v1",
            data=df,
            outcome="SAS评分",
            group="护理分组",
            alternative="greater",
            reference_levels={"护理分组": "常规护理组"},
        ),
        registry=reg,
    ).p_values["one_sided"]
    assert p_less < 0.01
    assert p_greater > 0.99

    # Correlation one-sided
    req_corr = AnalysisRequest(
        protocol_id="pearson_correlation_v1",
        data=df,
        outcome="住院费用",
        predictors=("年龄",),
        alternative="greater",
    )
    py_corr = run_analysis(req_corr, registry=reg)
    assert "one_sided" in py_corr.p_values
    if is_r_available():
        rep_corr = cross_validate(req_corr, registry=reg)
        assert rep_corr.passed, [c for c in rep_corr.failed_comparisons]


def test_ordinal_scale_override_runs_rank_sum_in_table1(client):
    r_demo = client.post("/api/datasets/demo")
    assert r_demo.status_code == 200
    ds_id = r_demo.json()["dataset_id"]

    # Override an existing categorical/numeric column as ordinal via /scales endpoint
    r_sc = client.post(
        f"/api/datasets/{ds_id}/scales",
        json={"scale_overrides": {"年龄": "continuous", "住院天数": "ordinal"}},
    )
    assert r_sc.status_code == 200
    assert r_sc.json()["scale_overrides"]["住院天数"] == "ordinal"

    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "table1_clinical_v1",
            "group": "护理分组",
            "alpha": 0.01,
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_exec.status_code == 200
    body = r_exec.json()
    assert body["cross_engine_summary"]["supported"] is False
    assert "单引擎汇总（口径/结构已核）" in body["narrative"]["results_section"]
    rows = body["result"]["statistics"]["rows"]
    ord_row = next(r for r in rows if r["variable"] == "住院天数")
    assert ord_row["distribution"] == "ordinal"
    assert "Mann-Whitney U" in ord_row["test_method"]
    assert any("等级（有序分类）" in fn for fn in body["three_line_table"]["footnotes"])
    assert any("α = 0.01" in fn for fn in body["three_line_table"]["footnotes"])
    assert "audit_record" in body and "audit_markdown" in body


def test_classic_v1_protocols_via_web_api(client):
    df = _make_clinical_df()
    # Add 3-group column and paired ID
    df["科室"] = ["内科"] * 30 + ["外科"] * 30 + ["重症"] * 30
    csv_bytes = df.to_csv(index=False).encode("utf-8-sig")
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("v11_test.csv", csv_bytes, "text/csv")},
    )
    assert r_up.status_code == 200
    ds_id = r_up.json()["dataset_id"]

    # Descriptive with 99% CI
    r_desc = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "descriptive_v1",
            "outcome": "年龄",
            "alpha": 0.01,
            "ci_level": 0.99,
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_desc.status_code == 200
    assert "99% CI" in " ".join(r_desc.json()["three_line_table"]["headers"])
    if is_r_available():
        assert r_desc.json()["cross_engine_summary"]["passed"] is True

    # One-way ANOVA
    r_aov = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "one_way_anova_tukey_v1",
            "group": "科室",
            "outcome": "SAS评分",
            "alpha": 0.05,
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_aov.status_code == 200
    assert r_aov.json()["three_line_table"]["headers"][0] == "变异来源"
    if is_r_available():
        assert r_aov.json()["cross_engine_summary"]["passed"] is True
