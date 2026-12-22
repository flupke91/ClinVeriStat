"""V1.2 AI-first analysis flow backend tests (suggestions, offline fallback, V1.1 params)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from researchstat.io import profile_dataset
from researchstat.planner import (
    ClinicalAIPlanner,
    LLMSettings,
    generate_suggested_analyses,
)
from researchstat.protocols import ProtocolRegistry
from researchstat.web import create_app


def _sample_df() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    n = 60
    return pd.DataFrame(
        {
            "患者姓名": [f"匿名_{i}" for i in range(n)],
            "护理分组": ["常规护理组"] * 30 + ["循证干预组"] * 30,
            "性别": rng.choice(["男", "女"], size=n),
            "年龄": np.round(rng.normal(60, 8, size=n), 1),
            "住院总费用_元": np.round(rng.lognormal(9.3, 0.4, size=n), 2),
            "30天再入院": rng.choice(["未再入院", "再入院"], size=n, p=[0.7, 0.3]),
        }
    )


def test_suggested_analyses_on_demo_and_upload(tmp_path):
    client = TestClient(create_app(work_root=tmp_path))
    reg = ProtocolRegistry.load_clinical()

    # Demo dataset
    r_demo = client.post("/api/datasets/demo")
    assert r_demo.status_code == 200
    s_demo = r_demo.json()["suggested_analyses"]
    assert 2 <= len(s_demo) <= 4
    for item in s_demo:
        assert item["title"] and item["summary"] and item["query_text"]
        plan = item["plan"]
        assert plan["recommended_protocol_id"] in reg
        assert "alpha" in plan and "ci_level" in plan and "scales" in plan
        assert plan["privacy_audit"]["raw_rows_sent"] is False

    # Custom uploaded CSV
    df = _sample_df()
    r_up = client.post(
        "/api/datasets/upload",
        files={"file": ("custom.csv", df.to_csv(index=False).encode("utf-8-sig"), "text/csv")},
    )
    assert r_up.status_code == 200
    s_up = r_up.json()["suggested_analyses"]
    assert 2 <= len(s_up) <= 4
    assert any(x["plan"]["recommended_protocol_id"] == "table1_clinical_v1" for x in s_up)
    assert any(x["plan"]["recommended_protocol_id"] == "auto_group_comparison_v1" for x in s_up)
    assert any(x["plan"]["recommended_protocol_id"] == "logistic_regression_v1" for x in s_up)


def test_planner_offline_fallback_returns_complete_v11_fields(tmp_path):
    client = TestClient(create_app(work_root=tmp_path))
    r_demo = client.post("/api/datasets/demo")
    ds_id = r_demo.json()["dataset_id"]

    # Force openai mode with empty key -> deterministic rule fallback
    client.post(
        "/api/settings/llm",
        json={
            "mode": "openai",
            "api_base_url": "https://api.example.com/v1",
            "api_key": "",
            "model_name": "gpt-4o-mini",
        },
    )
    r_plan = client.post(
        "/api/planner/recommend",
        json={
            "dataset_id": ds_id,
            "user_input": "比较不同护理分组的住院总费用_元差异，检验水准 0.01 单侧低于",
        },
    )
    assert r_plan.status_code == 200
    rec = r_plan.json()
    assert rec["planner_source"] == "offline_wizard"
    assert "规则引擎匹配（未配置大模型 Key）" in rec["source_badge"]
    assert rec["recommended_protocol_id"] == "auto_group_comparison_v1"
    assert rec["alpha"] == 0.01
    # D03: one-sided α=0.01 aligns to two-sided (1 - 2α) = 0.98 CI
    assert rec["ci_level"] == 0.98
    assert rec["alternative"] == "less"
    assert rec["rationale_zh"] == rec["reason"]
    assert rec["reference_levels"].get("护理分组") == "常规护理组"
    assert rec["scales"].get("住院总费用_元") == "continuous"


def test_planner_llm_forwards_valid_v11_params_and_filters_invalid():
    df = _sample_df()
    prof = profile_dataset(df)

    class _MockCompletions:
        def create(self, **kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "logistic_regression_v1",
                    "outcome": "30天再入院",
                    "predictors": ["年龄", "性别", "护理分组", "患者姓名"],
                    "alpha": 0.01,
                    "ci_level": 0.99,
                    "alternative": "less",  # invalid for logistic -> must clamp to two-sided
                    "positive_label": "再入院",
                    "reference_levels": {
                        "护理分组": "常规护理组",
                        "性别": "不存在的值",  # invalid -> must keep default
                    },
                    "scales": {"年龄": "continuous", "护理分组": "nominal"},
                    "reason": "以30天再入院为二分类结局，构建多因素 Logistic 回归模型。",
                    "confidence": 0.94,
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://api.example.com/v1",
            api_key="sk-mock",
            model_name="gpt-4o-mini",
        ),
        client_factory=lambda s: SimpleNamespace(
            chat=SimpleNamespace(completions=_MockCompletions())
        ),
    )
    rec = planner.recommend("分析30天再入院危险因素", prof)
    assert rec.planner_source == "llm_openai"
    assert "云端大模型规划" in rec.source_badge
    assert rec.alpha == 0.01
    assert rec.ci_level == 0.99
    assert rec.alternative == "two-sided"  # clamped!
    assert rec.positive_label == "再入院"
    assert rec.positive_event == "再入院"
    assert "患者姓名" not in rec.predictors
    assert rec.reference_levels["护理分组"] == "常规护理组"
    assert rec.reference_levels["性别"] in {"男", "女"}
    assert rec.privacy_audit["raw_rows_sent"] is False
    # Also ensure direct helper works cleanly
    assert len(generate_suggested_analyses(prof)) >= 2
