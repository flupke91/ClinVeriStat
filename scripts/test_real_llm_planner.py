"""Standalone diagnostic script to test a real OpenAI-compatible or local Ollama endpoint.

Reads configuration from `.env` (or environment variables):
  LLM_MODE=ollama|openai
  LLM_API_BASE_URL=...
  LLM_API_KEY=...
  LLM_MODEL_NAME=...

Usage:
  .\\.venv\\Scripts\\python.exe scripts\\test_real_llm_planner.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from researchstat.io import load_clinical_dataset, profile_dataset
from researchstat.planner import ClinicalAIPlanner, get_llm_settings
from researchstat.protocols import ProtocolRegistry


def main() -> int:
    settings = get_llm_settings()
    print(f"LLM_MODE       : {settings.mode}")
    print(f"API_BASE_URL   : {settings.api_base_url}")
    print(f"MODEL_NAME     : {settings.model_name}")
    print(f"API_KEY_SET    : {bool(settings.api_key)}")
    print(f"PRIVACY_STATUS : {settings.privacy_status()['label']}")

    planner = ClinicalAIPlanner(registry=ProtocolRegistry.load_clinical(), settings=settings)
    conn = planner.test_connection()
    print(f"CONNECTION     : ok={conn['ok']} | {conn['message']}")

    demo_csv = REPO_ROOT / "examples" / "clinical_demo" / "nursing_intervention_demo.csv"
    loaded = load_clinical_dataset(demo_csv)
    profile = profile_dataset(loaded.data, loaded.variable_labels, loaded.cleaning_report)

    prompts = [
        "帮我生成按护理分组比较的临床基线特征表 Table 1",
        "比较循证干预组与常规护理组的住院总费用_元差异",
        "分析年龄、干预后焦虑评分_SAS、护理分组对30天再入院的二元Logistic回归危险因素",
    ]
    for idx, prompt in enumerate(prompts, start=1):
        t0 = time.perf_counter()
        rec = planner.recommend(prompt, profile)
        dt = time.perf_counter() - t0
        print(f"\n[{idx}] Prompt: {prompt}")
        print(f"    source={rec.planner_source} latency={dt:.2f}s")
        print(f"    protocol={rec.recommended_protocol_id} group={rec.group} outcome={rec.outcome} predictors={rec.predictors}")
        print(f"    raw_rows_sent={rec.privacy_audit.get('raw_rows_sent')} redacted={rec.privacy_audit.get('redacted_sensitive_columns')}")
        if rec.fallback_reason:
            print(f"    fallback={rec.fallback_reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
