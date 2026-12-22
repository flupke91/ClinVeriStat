import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from researchstat.engine import AnalysisRequest, is_r_available, run_analysis
from researchstat.io import profile_dataset
from researchstat.planner import ClinicalAIPlanner, LLMSettings
from researchstat.reporting import generate_chinese_narrative
from researchstat.validation import cross_validate


def test_large_sample_switches_to_anderson_darling_no_crash():
    rng = np.random.default_rng(100)
    n_per_group = 6000  # total n = 12,000 (> 5000 per group!)
    df = pd.DataFrame(
        {
            "group": ["A"] * n_per_group + ["B"] * n_per_group,
            "val": np.concatenate(
                [rng.normal(50.0, 10.0, n_per_group), rng.normal(52.0, 10.0, n_per_group)]
            ),
        }
    )

    prof = profile_dataset(df)
    val_col = next(c for c in prof.columns if c.name == "val")
    assert "AD P=" in val_col.summary_text

    res = run_analysis(
        AnalysisRequest(
            protocol_id="auto_group_comparison_v1",
            data=df,
            outcome="val",
            group="group",
        )
    )
    assert any(a.name.startswith("anderson_darling:") for a in res.assumptions)
    assert not any(a.name.startswith("shapiro_wilk:") for a in res.assumptions)

    nar = generate_chinese_narrative(res)
    assert "Anderson-Darling" in nar["methods_section"]

    if is_r_available():
        rep = cross_validate(
            AnalysisRequest(
                protocol_id="independent_t_test_student_v1",
                data=df,
                outcome="val",
                group="group",
            )
        )
        assert rep.passed, rep.failed_comparisons
        assert any(a.name.startswith("anderson_darling:") for a in rep.r_result.assumptions)


def test_large_sample_table1_no_crash():
    rng = np.random.default_rng(101)
    n_per_group = 5500  # > 5000 per group
    df = pd.DataFrame(
        {
            "分组": ["对照"] * n_per_group + ["干预"] * n_per_group,
            "年龄": rng.normal(60, 8, n_per_group * 2),
            "费用": rng.exponential(5000, n_per_group * 2),
            "性别": rng.choice(["男", "女"], size=n_per_group * 2),
        }
    )
    res = run_analysis(
        AnalysisRequest(protocol_id="table1_clinical_v1", data=df, outcome="", group="分组")
    )
    assert res.statistics["total_n"] == n_per_group * 2
    assert any(a.name.startswith("anderson_darling:") for a in res.assumptions)


def test_llm_planner_parses_think_tags_and_markdown_fences():
    df = pd.DataFrame(
        {
            "分组": ["A", "B"] * 10,
            "得分": np.linspace(10, 29, 20),
        }
    )
    prof = profile_dataset(df)

    class _ReasoningCompletions:
        def create(self, **kwargs):
            raw = (
                "<think>先分析变量类型：分组为二分类，得分为连续。</think>\n"
                "```json\n"
                + json.dumps(
                    {
                        "recommended_protocol_id": "auto_group_comparison_v1",
                        "outcome": "得分",
                        "group": "分组",
                        "reason": "两组定量比较。",
                        "confidence": 0.9,
                    },
                    ensure_ascii=False,
                )
                + "\n```"
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=raw))]
            )

    planner = ClinicalAIPlanner(
        settings=LLMSettings(mode="ollama", model_name="deepseek-r1:7b"),
        client_factory=lambda s: SimpleNamespace(
            chat=SimpleNamespace(completions=_ReasoningCompletions())
        ),
    )
    rec = planner.recommend("比较两组得分", prof)
    assert rec.planner_source == "llm_ollama"
    assert rec.recommended_protocol_id == "auto_group_comparison_v1"
    assert rec.outcome == "得分"
    assert rec.group == "分组"


def test_llm_planner_retries_without_response_format():
    df = pd.DataFrame({"分组": ["A", "B"] * 10, "得分": np.linspace(10, 29, 20)})
    prof = profile_dataset(df)
    calls = []

    class _NoRFCompletions:
        def create(self, **kwargs):
            calls.append("response_format" in kwargs)
            if "response_format" in kwargs:
                raise RuntimeError("response_format json_object unsupported by backend")
            content = json.dumps(
                {
                    "recommended_protocol_id": "auto_group_comparison_v1",
                    "outcome": "得分",
                    "group": "分组",
                    "reason": "兼容重试成功。",
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    planner = ClinicalAIPlanner(
        settings=LLMSettings(mode="openai", api_key="sk-test", api_base_url="https://api.example.com/v1"),
        client_factory=lambda s: SimpleNamespace(
            chat=SimpleNamespace(completions=_NoRFCompletions())
        ),
    )
    rec = planner.recommend("比较两组得分", prof)
    assert calls == [True, False]
    assert rec.planner_source == "llm_openai"
    assert rec.recommended_protocol_id == "auto_group_comparison_v1"
