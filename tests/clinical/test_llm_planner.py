import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from researchstat.audit import create_analysis_record
from researchstat.engine import run_analysis
from researchstat.io import profile_dataset
from researchstat.planner import (
    ClinicalAIPlanner,
    LLMSettings,
    confirm_clinical_plan,
    normalize_api_base_url,
    sanitize_api_key,
    save_llm_settings,
)
from researchstat.review import ReviewAction


def _clinical_df():
    rng = np.random.default_rng(21)
    n = 60
    return pd.DataFrame(
        {
            "姓名": [f"绝密患者_{i}" for i in range(n)],
            "联系电话": [f"1380000{i:04d}" for i in range(n)],
            "分组": ["对照组"] * 30 + ["干预组"] * 30,
            "性别": rng.choice(["男", "女"], size=n),
            "年龄": rng.normal(55, 8, n),
            "疼痛评分": np.concatenate([rng.normal(6.5, 1.2, 30), rng.normal(4.2, 1.1, 30)]),
            "住院天数": rng.exponential(8.0, n),
            "再入院": rng.binomial(1, 0.35, n),
        }
    )


def test_offline_chinese_wizard_all_scenarios():
    df = _clinical_df()
    prof = profile_dataset(df)
    planner = ClinicalAIPlanner(settings=LLMSettings(mode="offline"))

    r_t1 = planner.recommend("帮我生成按分组的临床基线特征表 Table 1", prof)
    assert r_t1.planner_source == "offline_wizard"
    assert r_t1.recommended_protocol_id == "table1_clinical_v1"
    assert r_t1.group == "分组"
    assert "姓名" not in r_t1.variables
    assert "联系电话" not in r_t1.variables

    r_cmp = planner.recommend("比较干预组和对照组患者的疼痛评分差异", prof)
    assert r_cmp.recommended_protocol_id == "auto_group_comparison_v1"
    assert r_cmp.group == "分组"
    assert r_cmp.outcome == "疼痛评分"
    assert any("Shapiro-Wilk" in a for a in r_cmp.assumptions_to_check)

    r_chi = planner.recommend("用卡方检验比较分组与性别构成比差异", prof)
    assert r_chi.recommended_protocol_id == "chi_square_fisher_v1"

    r_cor = planner.recommend("分析年龄与住院天数的相关性", prof)
    assert r_cor.recommended_protocol_id == "auto_correlation_v1"

    r_lr = planner.recommend("做二元Logistic回归分析再入院的危险因素", prof)
    assert r_lr.recommended_protocol_id == "logistic_regression_v1"
    assert r_lr.outcome == "再入院"
    assert "姓名" not in r_lr.predictors


def test_llm_planner_never_sends_raw_sensitive_rows():
    df = _clinical_df()
    prof = profile_dataset(df)
    captured = {}

    class _FakeCompletions:
        def create(self, **kwargs):
            captured["messages"] = kwargs["messages"]
            content = json.dumps(
                {
                    "recommended_protocol_id": "auto_group_comparison_v1",
                    "outcome": "疼痛评分",
                    "group": "分组",
                    "reason": "两组连续疼痛评分对比，需先检正态与方差齐性。",
                    "confidence": 0.92,
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://api.example.com/v1",
            api_key="sk-test-key",
            model_name="gpt-4o-mini",
        ),
        client_factory=lambda s: fake_client,
    )
    rec = planner.recommend("比较两组疼痛评分", prof)
    assert rec.planner_source == "llm_openai"
    assert rec.recommended_protocol_id == "auto_group_comparison_v1"
    assert rec.requires_human_review is True
    assert rec.privacy_audit["raw_rows_sent"] is False

    prompt_blob = json.dumps(captured["messages"], ensure_ascii=False)
    assert "绝密患者_0" not in prompt_blob
    assert "13800000000" not in prompt_blob


def test_llm_planner_blocks_unregistered_protocol_hallucination():
    df = _clinical_df()
    prof = profile_dataset(df)

    class _HallucinatingCompletions:
        def create(self, **kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "spss_magic_test_v9",
                    "outcome": "疼痛评分",
                    "group": "分组",
                    "reason": "编造的协议",
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=_HallucinatingCompletions())
    )
    planner = ClinicalAIPlanner(
        settings=LLMSettings(mode="ollama", model_name="qwen2.5:7b"),
        client_factory=lambda s: fake_client,
    )
    rec = planner.recommend("比较两组疼痛评分", prof)
    assert rec.planner_source == "offline_wizard"
    assert rec.recommended_protocol_id == "auto_group_comparison_v1"
    assert "未注册协议" in rec.fallback_reason


def test_llm_planner_timeout_degrades_gracefully():
    df = _clinical_df()
    prof = profile_dataset(df)

    class _BrokenCompletions:
        def create(self, **kwargs):
            raise TimeoutError("connection timed out")

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=_BrokenCompletions())
    )
    planner = ClinicalAIPlanner(
        settings=LLMSettings(mode="ollama", model_name="qwen2.5:7b"),
        client_factory=lambda s: fake_client,
    )
    rec = planner.recommend("比较两组疼痛评分", prof)
    assert rec.planner_source == "offline_wizard"
    assert rec.recommended_protocol_id == "auto_group_comparison_v1"
    assert "降级" in rec.fallback_reason


def test_human_review_confirm_accept_and_override():
    df = _clinical_df()
    prof = profile_dataset(df)
    planner = ClinicalAIPlanner(settings=LLMSettings(mode="offline"))
    rec = planner.recommend("比较干预组和对照组疼痛评分", prof)

    rev_acc, req_acc = confirm_clinical_plan(rec, data=df)
    assert rev_acc.action is ReviewAction.ACCEPT
    res = run_analysis(req_acc)
    record = create_analysis_record(req_acc, res, "比较疼痛评分", human_review=rev_acc)
    assert record.human_review.action is ReviewAction.ACCEPT

    rev_ovr, req_ovr = confirm_clinical_plan(
        rec,
        data=df,
        final_protocol_id="mann_whitney_u_v1",
        review_reason="研究者指定非参数检验",
    )
    assert rev_ovr.action is ReviewAction.OVERRIDE
    assert req_ovr.protocol_id == "mann_whitney_u_v1"
    res2 = run_analysis(req_ovr)
    assert res2.method == "mann_whitney_u"


def test_normalize_api_base_url_and_sanitize_key():
    assert normalize_api_base_url("https://oneapi.example.com") == "https://oneapi.example.com/v1"
    assert normalize_api_base_url("https://relay.example.com/v1/chat/completions/") == "https://relay.example.com/v1"
    assert normalize_api_base_url("https://dashscope.aliyuncs.com/compatible-mode/v1/") == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert normalize_api_base_url("relay.example.com") == "https://relay.example.com/v1"
    assert normalize_api_base_url("127.0.0.1:11434") == "http://127.0.0.1:11434/v1"
    assert normalize_api_base_url("") == "http://127.0.0.1:11434/v1"

    assert sanitize_api_key("  Bearer sk-abc123  ") == "sk-abc123"
    assert sanitize_api_key("bearer sk-xyz") == "sk-xyz"
    assert sanitize_api_key("  sk-plain  ") == "sk-plain"


def test_relay_connection_falls_back_to_chat_completions_when_models_blocked(monkeypatch):
    class _NotFoundResp:
        status_code = 404

        def json(self):
            return {"error": "not found"}

    monkeypatch.setattr("researchstat.planner.llm_planner.httpx.get", lambda *a, **kw: _NotFoundResp())

    class _ChatCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_ChatCompletions()))
    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://relay.example.com",
            api_key="Bearer sk-relay-test",
            model_name="gpt-4o-mini",
        ),
        client_factory=lambda s: fake_client,
    )
    res = planner.test_connection()
    assert res["ok"] is True
    assert res["probe_method"] == "chat_completions"
    assert res["normalized_base_url"] == "https://relay.example.com/v1"
    assert res["models"] == ["gpt-4o-mini"]


def test_save_llm_settings_preserves_branding_vars(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# 品牌配置\n"
        "APP_NAME=测试平台\n"
        "LLM_MODE=offline\n"
        "RSCRIPT_PATH=C:/R/Rscript.exe\n",
        encoding="utf-8",
    )
    save_llm_settings(
        LLMSettings(
            mode="openai",
            api_base_url="https://relay.example.com/v1/chat/completions",
            api_key="Bearer sk-saved-1234",
            model_name="gpt-4o-mini",
        ),
        env_file=env_file,
    )
    text = env_file.read_text(encoding="utf-8")
    assert "# 品牌配置" in text
    assert "APP_NAME=测试平台" in text
    assert "RSCRIPT_PATH=C:/R/Rscript.exe" in text
    assert "LLM_MODE=openai" in text
    assert "LLM_API_BASE_URL=https://relay.example.com/v1" in text
    assert "LLM_API_KEY=sk-saved-1234" in text
    assert "LLM_MODEL_NAME=gpt-4o-mini" in text


def test_cloud_llm_intercepts_unsupported_design_before_network_call():
    df = _clinical_df()
    prof = profile_dataset(df)
    called = {"count": 0}

    class _CountingCompletions:
        def create(self, **kwargs):
            called["count"] += 1
            raise AssertionError("Should not invoke remote LLM for unsupported KM/Cox design")

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_CountingCompletions()))
    for mode in ("openai", "ollama"):
        planner = ClinicalAIPlanner(
            settings=LLMSettings(
                mode=mode,
                api_base_url="https://api.example.com/v1",
                api_key="sk-test-key",
                model_name="glm-test",
            ),
            client_factory=lambda s: fake_client,
        )
        rec = planner.recommend("基于随访天数做 Kaplan-Meier 生存分析和 Cox 比例风险回归", prof)
        assert rec.status == "needs_more_info"
        assert rec.recommended_protocol_id is None
        assert rec.privacy_audit["raw_rows_sent"] is False
        assert called["count"] == 0


def test_raw_llm_output_tolerates_null_collections_and_null_dict_values():
    df = _clinical_df()
    prof = profile_dataset(df)

    class _NullHeavyCompletions:
        def create(self, **kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "logistic_regression_v1",
                    "outcome": "再入院",
                    "group": None,
                    "predictors": None,
                    "variables": ["年龄", None, "  "],
                    "reference_levels": {"性别": None, "分组": "对照组"},
                    "scales": None,
                    "reason": None,
                    "confidence": 0.88,
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_NullHeavyCompletions()))
    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://api.example.com/v1",
            api_key="sk-test-key",
            model_name="glm-test",
        ),
        client_factory=lambda s: fake_client,
    )
    rec = planner.recommend("分析再入院的影响因素", prof)
    assert rec.planner_source == "llm_openai"
    assert rec.recommended_protocol_id == "logistic_regression_v1"
    assert rec.variables == ["年龄"]
    assert rec.reference_levels.get("分组") == "对照组"


def test_llm_correlation_role_normalization_marks_ready():
    df = _clinical_df()
    prof = profile_dataset(df)

    class _CorrCompletions:
        def create(self, **kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "auto_correlation_v1",
                    "outcome": None,
                    "predictors": ["年龄", "住院天数"],
                    "reason": "双变量连续指标相关性分析",
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_CorrCompletions()))
    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://api.example.com/v1",
            api_key="sk-test-key",
            model_name="glm-test",
        ),
        client_factory=lambda s: fake_client,
    )
    rec = planner.recommend("分析年龄和住院天数的相关性", prof)
    assert rec.status == "ready"
    assert rec.predictors == ["年龄"]
    assert rec.outcome == "住院天数"


def test_llm_one_sided_linked_ci_and_table1_cleanup():
    df = _clinical_df()
    prof = profile_dataset(df)

    responses = iter(
        [
            {
                "recommended_protocol_id": "auto_group_comparison_v1",
                "group": "分组",
                "outcome": "疼痛评分",
                "alpha": 0.01,
                "ci_level": 0.99,
                "alternative": "greater",
                "reason": "单侧检验比较两组疼痛评分",
            },
            {
                "recommended_protocol_id": "table1_clinical_v1",
                "group": "分组",
                "outcome": "分组",
                "variables": ["分组", "年龄", "性别"],
                "reason": "基线特征表 Table 1",
            },
        ]
    )

    class _SeqCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(next(responses), ensure_ascii=False)
                        )
                    )
                ]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_SeqCompletions()))
    planner = ClinicalAIPlanner(
        settings=LLMSettings(
            mode="openai",
            api_base_url="https://api.example.com/v1",
            api_key="sk-test-key",
            model_name="glm-test",
        ),
        client_factory=lambda s: fake_client,
    )

    r_one = planner.recommend("比较干预组疼痛评分是否显著高于对照组（单侧检验，α=0.01）", prof)
    assert r_one.alternative == "greater"
    assert r_one.alpha == 0.01
    assert r_one.ci_level == 0.98

    r_t1 = planner.recommend("生成按分组的基线特征表 Table 1", prof)
    assert r_t1.outcome is None
    assert "分组" not in r_t1.variables
    assert "年龄" in r_t1.variables


def test_local_proxy_privacy_classification_and_clipped_json_recovery():
    from researchstat.planner.llm_planner import _extract_json_object, _is_local_url

    assert _is_local_url("http://127.0.0.1:8850/v1") is True
    assert _is_local_url("https://api.openai-compatible.example/v1") is False

    # OpenAI mode pointed at loopback proxy MUST NOT falsely claim zero-leak local_llm
    s_proxy = LLMSettings(mode="openai", api_base_url="http://127.0.0.1:8850/v1", api_key="k", model_name="deepseek-v4-flash")
    ps_proxy = s_proxy.privacy_status()
    assert ps_proxy["level"] == "local_proxy_schema_only"
    assert ps_proxy["data_leaves_machine"] is True

    # Ollama mode stays strictly local
    s_ollama = LLMSettings(mode="ollama", api_base_url="http://127.0.0.1:11434/v1", model_name="qwen2.5:7b")
    assert s_ollama.privacy_status()["level"] == "local_llm"
    assert s_ollama.privacy_status()["data_leaves_machine"] is False

    # non-standard OpenAI-compatible endpoint output missing leading '{"' with nested '{}' inside body
    clipped = 'recommended_protocol_id":"auto_group_comparison_v1","outcome":"疼痛评分","group":"分组","reference_levels":{},"scales":{"疼痛评分":"ordinal"},"reason":"ok"}'
    parsed = _extract_json_object(clipped)
    assert parsed["recommended_protocol_id"] == "auto_group_comparison_v1"
    assert parsed["scales"] == {"疼痛评分": "ordinal"}


def test_subtle_survival_hr_intercepted_before_network_and_scales_parsed():
    df = _clinical_df()
    prof = profile_dataset(df)

    class _NeverCall:
        def create(self, **kwargs):
            raise AssertionError("Subtle survival/HR prompt must be blocked before calling LLM")

    planner_block = ClinicalAIPlanner(
        settings=LLMSettings(mode="openai", api_base_url="https://api.example.com/v1", api_key="sk-test", model_name="m"),
        client_factory=lambda s: SimpleNamespace(chat=SimpleNamespace(completions=_NeverCall())),
    )
    for subtle_q in (
        "根据随访天数和死亡结局，估算中位生存时间并计算各因素的风险比HR",
        "用 log-rank 检验比较两组生存差异",
        "用 Wilcoxon 符号秩检验比较前后测",
    ):
        rec = planner_block.recommend(subtle_q, prof)
        assert rec.status == "needs_more_info"
        assert rec.recommended_protocol_id is None
        assert rec.privacy_audit["raw_rows_sent"] is False

    class _ScaleCompletions:
        def create(self, **kwargs):
            content = json.dumps(
                {
                    "recommended_protocol_id": "auto_group_comparison_v1",
                    "group": "分组",
                    "outcome": "疼痛评分",
                    "scales": {"疼痛评分": "ordinal"},
                    "reason": "按有序等级处理，参考双引擎输出；例如 P=0.003。",
                },
                ensure_ascii=False,
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    planner_ok = ClinicalAIPlanner(
        settings=LLMSettings(mode="openai", api_base_url="http://127.0.0.1:8850/v1", api_key="sk-test", model_name="m"),
        client_factory=lambda s: SimpleNamespace(chat=SimpleNamespace(completions=_ScaleCompletions())),
    )
    rec_ord = planner_ok.recommend("按有序等级比较两组疼痛评分", prof)
    assert rec_ord.scales.get("疼痛评分") == "ordinal"
    assert "本地代理端点规划" in rec_ord.source_badge
    assert "双引擎计算结果为准" in rec_ord.rationale_zh


