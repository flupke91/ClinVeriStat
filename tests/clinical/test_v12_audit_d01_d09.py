"""Regression tests for full-audit findings D01-D09."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

from researchstat.audit import create_analysis_record
from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.engine.r_engine import REngineExecutionError
from researchstat.io import profile_dataset
from researchstat.planner import ClinicalAIPlanner, LLMSettings
from researchstat.protocols import ProtocolRegistry
from researchstat.reporting import (
    export_docx_report,
    generate_chinese_narrative,
    render_audit_markdown,
)
from researchstat.reporting.docx_three_line import _compute_col_widths_dxa
from researchstat.validation import cross_validate
from researchstat.web import create_app


def _extract_docx_all_text(docx_path: Path) -> str:
    doc = Document(str(docx_path))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


@pytest.mark.parametrize(
    "exc",
    [
        REngineExecutionError("R 引擎执行超时（>45s），已中止进程。"),
        REngineExecutionError("there is no package called 'car'"),
        REngineExecutionError("R 引擎返回了非法或损坏的 JSON 结果。"),
    ],
)
def test_d01_r_failure_gracefully_falls_back_to_python(tmp_path, monkeypatch, exc):
    df = pd.DataFrame(
        {
            "grp": ["对照组"] * 12 + ["干预组"] * 12,
            "score": [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21]
            + [20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31],
        }
    )
    client = TestClient(create_app(work_root=tmp_path / "web"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("d01.csv", df.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    ds_id = r_up.json()["dataset_id"]

    def _boom(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr("researchstat.web.routes.is_r_available", lambda: True)
    monkeypatch.setattr("researchstat.web.routes.cross_validate", _boom)

    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "independent_t_test_student_v1",
            "group": "grp",
            "outcome": "score",
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_exec.status_code == 200
    body = r_exec.json()
    cs = body["cross_engine_summary"]
    assert cs["passed"] is None
    assert cs["fallback_to_python"] is True
    assert "R 执行失败，已回退 Python 单引擎" in cs["message"]
    assert "R 执行失败，已回退 Python 单引擎" in body["narrative"]["results_section"]
    assert "R 执行失败，已回退 Python 单引擎" in body["audit_markdown"]
    assert "通过（一致性认证）" not in body["audit_markdown"]

    # Word report also explicitly marks fallback (never PASS)
    docx_resp = client.get(body["export_docx_url"])
    assert docx_resp.status_code == 200
    docx_path = tmp_path / "fallback.docx"
    docx_path.write_bytes(docx_resp.content)
    txt = _extract_docx_all_text(docx_path)
    assert "R 执行失败，已回退 Python 单引擎" in txt
    assert "通过（一致性认证）" not in txt


def test_d01_r_subprocess_timeout_raises_r_engine_error(monkeypatch):
    from researchstat.engine.r_engine import run_analysis as run_r

    df = pd.DataFrame({"grp": ["A", "A", "B", "B"], "y": [1.0, 2.0, 3.0, 4.0]})
    req = AnalysisRequest(protocol_id="independent_t_test_student_v1", data=df, outcome="y", group="grp")

    def _timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="Rscript", timeout=1)

    monkeypatch.setattr("researchstat.engine.r_engine.find_rscript", lambda: "Rscript")
    monkeypatch.setattr("researchstat.engine.r_engine.subprocess.run", _timeout)
    with pytest.raises(REngineExecutionError, match="超时"):
        run_r(req)


def test_d02_chinese_text_ordinal_dual_engine_and_unrecognized_rejection(tmp_path):
    reg = ProtocolRegistry.load_clinical()

    # 2-group Chinese text ordinal ["轻", "中", "重"]
    df2 = pd.DataFrame(
        {
            "组别": ["对照组"] * 12 + ["干预组"] * 12,
            "程度": ["轻"] * 2 + ["中"] * 4 + ["重"] * 6 + ["轻"] * 6 + ["中"] * 4 + ["重"] * 2,
            "疗效": ["恶化"] * 2 + ["无效"] * 4 + ["有效"] * 6 + ["恶化"] * 1 + ["无效"] * 2 + ["有效"] * 9,
        }
    )
    req_cmp2 = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df2,
        outcome="程度",
        group="组别",
        scale_overrides={"程度": "ordinal"},
    )
    res2 = run_analysis(req_cmp2, registry=reg)
    assert res2.metadata["selected_protocol_id"] == "mann_whitney_u_v1"
    assert res2.metadata["ordinal_level_orders"]["程度"] == ["轻", "中", "重"]
    assert "轻 < 中 < 重" in res2.decision_trace[0].decision
    if is_r_available():
        rep2 = cross_validate(req_cmp2, registry=reg)
        assert rep2.passed, rep2.failed_comparisons

    # 3-group Chinese text ordinal ["轻度", "中度", "重度"]
    df3 = pd.DataFrame(
        {
            "组别": ["A"] * 10 + ["B"] * 10 + ["C"] * 10,
            "程度": (["轻度"] * 7 + ["中度"] * 2 + ["重度"] * 1)
            + (["轻度"] * 2 + ["中度"] * 6 + ["重度"] * 2)
            + (["轻度"] * 1 + ["中度"] * 2 + ["重度"] * 7),
        }
    )
    req_cmp3 = AnalysisRequest(
        protocol_id="auto_group_comparison_v1",
        data=df3,
        outcome="程度",
        group="组别",
        scale_overrides={"程度": "ordinal"},
    )
    res3 = run_analysis(req_cmp3, registry=reg)
    assert res3.metadata["selected_protocol_id"] == "kruskal_wallis_dunn_v1"
    if is_r_available():
        rep3 = cross_validate(req_cmp3, registry=reg)
        assert rep3.passed, rep3.failed_comparisons

    # Text ordinal in auto_correlation_v1 & spearman_correlation_v1
    req_corr = AnalysisRequest(
        protocol_id="auto_correlation_v1",
        data=df2,
        outcome="疗效",
        predictors=("程度",),
        scale_overrides={"程度": "ordinal", "疗效": "ordinal"},
    )
    res_corr = run_analysis(req_corr, registry=reg)
    assert res_corr.metadata["selected_protocol_id"] == "spearman_correlation_v1"
    if is_r_available():
        rep_corr = cross_validate(req_corr, registry=reg)
        assert rep_corr.passed, rep_corr.failed_comparisons

    # Unrecognized text ordinal MUST raise clean 400 listing original values (never silent Unicode ranking)
    df_bad = pd.DataFrame(
        {
            "组别": ["A"] * 6 + ["B"] * 6,
            "自定义": ["甲等", "乙等", "丙等"] * 4,
        }
    )
    client = TestClient(create_app(work_root=tmp_path / "web_ord"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("bad_ord.csv", df_bad.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": r_up.json()["dataset_id"],
            "final_protocol_id": "auto_group_comparison_v1",
            "group": "组别",
            "outcome": "自定义",
            "scale_overrides": {"自定义": "ordinal"},
            "cross_validate_r": False,
        },
    )
    assert r_exec.status_code == 400
    assert "甲等" in r_exec.json()["detail"] and "丙等" in r_exec.json()["detail"]


def test_d03_one_sided_critical_pvalue_matches_1_minus_2alpha_ci():
    reg = ProtocolRegistry.load_clinical()
    # Construct two groups where one-sided P is strictly between 0.025 and 0.05
    a = np.array([48.0, 49.0, 50.0, 51.0, 52.0, 49.5, 50.5, 48.5, 51.5, 50.0])
    b = np.array([50.2, 51.2, 52.2, 53.2, 54.2, 51.7, 52.7, 50.7, 53.7, 52.2]) - 1.1
    df = pd.DataFrame({"grp": ["干预组"] * 10 + ["对照组"] * 10, "val": np.concatenate([a, b])})

    res95 = run_analysis(
        AnalysisRequest(
            protocol_id="independent_t_test_student_v1",
            data=df,
            outcome="val",
            group="grp",
            alpha=0.05,
            ci_level=0.95,
            alternative="less",
            reference_levels={"grp": "对照组"},
        ),
        registry=reg,
    )
    res90 = run_analysis(
        AnalysisRequest(
            protocol_id="independent_t_test_student_v1",
            data=df,
            outcome="val",
            group="grp",
            alpha=0.05,
            ci_level=0.90,
            alternative="less",
            reference_levels={"grp": "对照组"},
        ),
        registry=reg,
    )
    p1 = res95.p_values["one_sided"]
    assert 0.025 < p1 < 0.05, p1
    # 95% CI crosses 0, while aligned 90% CI (1-2α) stays strictly below 0
    assert res95.statistics["mean_diff_ci_upper"] > 0
    assert res90.statistics["mean_diff_ci_upper"] < 0

    # Planner defaults one-sided α=0.05 -> ci_level=0.90
    prof = profile_dataset(df)
    planner = ClinicalAIPlanner(settings=LLMSettings(mode="offline"))
    rec = planner.recommend("单侧检验比较干预组是否低于对照组（α=0.05）", prof)
    assert rec.alternative == "less"
    assert rec.ci_level == pytest.approx(0.90)


def test_d04_d05_planner_role_gate_and_unsupported_designs():
    df = pd.DataFrame(
        {
            "分组": ["对照组"] * 15 + ["干预组"] * 15,
            "评分": [str(i) if i != 0 else "-" for i in range(30)],
        }
    )
    prof = profile_dataset(df)

    # D04a: offline wizard with mixed_warning column (no clean continuous column) -> needs_more_info
    offline = ClinicalAIPlanner(settings=LLMSettings(mode="offline"))
    rec_mix = offline.recommend("比较两组评分差异", prof)
    assert rec_mix.status == "needs_more_info"
    assert "结局变量" in rec_mix.fallback_reason

    # D04b: LLM returns hallucinated outcome -> cleaned to None -> MUST become needs_more_info
    class _FakeHallucOutcome:
        def create(self, **_kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "auto_group_comparison_v1",
                    "group": "分组",
                    "outcome": "不存在的结局列",
                    "reason": "模拟幻觉结局",
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    llm_planner = ClinicalAIPlanner(
        settings=LLMSettings(mode="openai", api_base_url="https://api.example.com/v1", api_key="sk-x", model_name="m"),
        client_factory=lambda _s: SimpleNamespace(chat=SimpleNamespace(completions=_FakeHallucOutcome())),
    )
    rec_hall = llm_planner.recommend("比较两组结局", prof)
    assert rec_hall.status == "needs_more_info"
    assert rec_hall.outcome is None
    assert "不存在的结局列" in rec_hall.fallback_reason
    assert "结局变量" in rec_hall.fallback_reason

    # D05: unsupported research designs MUST NOT silently default to Table 1
    for query in (
        "做 Kaplan-Meier 生存分析",
        "构建 Cox 比例风险回归模型",
        "执行重复测量方差分析",
    ):
        rec_unsup = offline.recommend(query, prof)
        assert rec_unsup.status == "needs_more_info", query
        assert rec_unsup.recommended_protocol_id is None, query
        assert rec_unsup.alternatives, query


def test_d07_wide_16_group_table1_docx_positive_widths(tmp_path):
    headers = ["特征变量", "合计"] + [f"组{i}" for i in range(1, 17)] + ["统计量", "P 值"]
    assert len(headers) == 20
    rows = [["年龄 (x̄±s)", "55.2±8.1"] + ["55.0±8.0"] * 16 + ["F=0.42", "0.971"]]

    widths = _compute_col_widths_dxa(headers, rows, total_dxa=9638)
    assert len(widths) == 20
    assert all(w > 0 for w in widths), widths
    assert sum(widths) == 9638

    # End-to-end 16-group Table 1 docx XML verification
    rng = np.random.default_rng(7)
    grps = [f"G{i:02d}" for i in range(1, 17)]
    df = pd.DataFrame(
        {
            "中心分组": np.repeat(grps, 6),
            "年龄": rng.normal(55, 7, 16 * 6),
        }
    )
    reg = ProtocolRegistry.load_clinical()
    res = run_analysis(AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="中心分组"), registry=reg)
    docx_path = export_docx_report(res, tmp_path / "wide_t1.docx", narrative=generate_chinese_narrative(res))
    doc = Document(str(docx_path))
    tbl = doc.tables[0]._tbl
    grid_ws = [int(el.get(qn("w:w"))) for el in tbl.find(qn("w:tblGrid")).findall(qn("w:gridCol"))]
    assert len(grid_ws) == 20
    assert all(w > 0 for w in grid_ws), grid_ws
    assert sum(grid_ws) == 9638


def test_n01_three_group_planner_vs_two_group_onesided(tmp_path):
    rng = np.random.default_rng(42)
    df3 = pd.DataFrame(
        {
            "分组": ["A"] * 12 + ["B"] * 12 + ["C"] * 12,
            "评分": np.concatenate([rng.normal(10, 2, 12), rng.normal(13, 2, 12), rng.normal(16, 2, 12)]),
        }
    )
    prof3 = profile_dataset(df3)
    planner = ClinicalAIPlanner(settings=LLMSettings(mode="offline"))
    rec3 = planner.recommend("单侧比较三组评分是否升高", prof3)
    assert rec3.recommended_protocol_id == "auto_group_comparison_v1"
    assert rec3.alternative == "two-sided"
    assert rec3.ci_level == pytest.approx(0.95)

    client = TestClient(create_app(work_root=tmp_path / "web_n01"))
    r_up3 = client.post(
        "/api/datasets/upload",
        files={"file": ("n01_3g.csv", df3.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    r_exec3 = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": r_up3.json()["dataset_id"],
            "final_protocol_id": rec3.recommended_protocol_id,
            "group": rec3.group,
            "outcome": rec3.outcome,
            "alpha": rec3.alpha,
            "ci_level": rec3.ci_level,
            "alternative": rec3.alternative,
            "cross_validate_r": is_r_available(),
            "generate_figure": False,
        },
    )
    assert r_exec3.status_code == 200
    params3 = r_exec3.json()["result"]["parameters"]
    assert params3["alternative"] == "two-sided"
    assert params3["ci_level"] == pytest.approx(0.95)

    # 2-group one-sided must stay greater / 0.90
    df2 = pd.DataFrame(
        {
            "分组": ["对照组"] * 12 + ["干预组"] * 12,
            "评分": np.concatenate([rng.normal(10, 2, 12), rng.normal(13, 2, 12)]),
        }
    )
    prof2 = profile_dataset(df2)
    rec2 = planner.recommend("单侧检验比较干预组是否高于对照组", prof2)
    assert rec2.recommended_protocol_id == "auto_group_comparison_v1"
    assert rec2.alternative == "greater"
    assert rec2.ci_level == pytest.approx(0.90)


def test_n03_invalid_rscript_path_oserror_and_invalid_timeout(tmp_path, monkeypatch):
    from researchstat.engine.r_engine import run_analysis as run_r

    df = pd.DataFrame(
        {
            "grp": ["对照组"] * 10 + ["干预组"] * 10,
            "score": [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29],
        }
    )
    client = TestClient(create_app(work_root=tmp_path / "web_n03"))
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("n03.csv", df.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    ds_id = r_up.json()["dataset_id"]

    # 1. Missing RSCRIPT_PATH -> is_r_available() is False and API returns Python result (no 500)
    monkeypatch.setenv("RSCRIPT_PATH", "Z:/definitely_missing/Rscript.exe")
    assert is_r_available() is False
    r_miss = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "independent_t_test_student_v1",
            "group": "grp",
            "outcome": "score",
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_miss.status_code == 200
    assert r_miss.json()["cross_engine_summary"]["r_available"] is False
    assert r_miss.json()["cross_engine_summary"]["passed"] is None

    # 2. OSError / FileNotFoundError on subprocess.run -> converted to REngineExecutionError -> fallback
    monkeypatch.delenv("RSCRIPT_PATH", raising=False)
    monkeypatch.setattr("researchstat.engine.r_engine.find_rscript", lambda: "Rscript")

    def _boom_fnf(*_args, **_kwargs):
        raise FileNotFoundError("Rscript vanished before exec")

    monkeypatch.setattr("researchstat.engine.r_engine.subprocess.run", _boom_fnf)
    req = AnalysisRequest(protocol_id="independent_t_test_student_v1", data=df, outcome="score", group="grp")
    with pytest.raises(REngineExecutionError, match="启动 R 子进程失败"):
        run_r(req)

    monkeypatch.setattr("researchstat.web.routes.is_r_available", lambda: True)
    r_oserr = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "independent_t_test_student_v1",
            "group": "grp",
            "outcome": "score",
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_oserr.status_code == 200
    assert r_oserr.json()["cross_engine_summary"]["fallback_to_python"] is True
    assert r_oserr.json()["cross_engine_summary"]["passed"] is None

    # 3. Invalid, zero, negative, infinite, NaN timeout configs -> REngineExecutionError (never raw ValueError)
    for bad_timeout in ("abc", "0", "-5", "inf", "nan"):
        monkeypatch.setenv("RESEARCHSTAT_R_TIMEOUT", bad_timeout)
        with pytest.raises(REngineExecutionError, match="RESEARCHSTAT_R_TIMEOUT"):
            run_r(req)
        r_bad = client.post(
            "/api/analysis/execute",
            json={
                "dataset_id": ds_id,
                "final_protocol_id": "independent_t_test_student_v1",
                "group": "grp",
                "outcome": "score",
                "cross_validate_r": True,
                "generate_figure": False,
            },
        )
        assert r_bad.status_code == 200, bad_timeout
        assert r_bad.json()["cross_engine_summary"]["fallback_to_python"] is True
        assert r_bad.json()["cross_engine_summary"]["passed"] is None

