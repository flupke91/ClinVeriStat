# ResearchStat AI

AI-native statistical analysis and reproducibility platform for scientific research.

[![CI](https://github.com/flupke91/ResearchStat-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/flupke91/ResearchStat-AI/actions/workflows/ci.yml)

[English](docs/README.en.md) | [简体中文](docs/README.zh-CN.md) | [日本語](docs/README.ja.md)

## What It Does

ResearchStat AI turns a natural-language analysis request into a protocol-bound,
human-reviewed, cross-engine validated, and fully audited statistical workflow.

```text
AI planning
  -> Protocol binding
  -> Human review
  -> Python/R engines
  -> Cross-engine validation
  -> Audit trail
  -> Publication figures
```

## Core Features

- Protocol Registry: YAML-defined methods, assumptions, posthoc, alpha, missing-data policy, and effect sizes.
- AI Planner: natural language to a structured plan, restricted to registered protocols.
- Human Review: accept or override a recommendation and record the reason.
- Multi Engine: same request on Python and R with numeric tolerance checks.
- Audit Trail: `analysis_record.json` for every analysis.
- Figure Engine: editable SVG, PDF, TIFF at 300 DPI, with scatter, boxplot, violin, and survival plots.
- Privacy: field masking, identifier hashing, and temporary-workspace cleanup.
- MCP: stdio, SSE, and streamable-http transports.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[figure,test,mcp]"
.\.venv\Scripts\python.exe -m pytest -q
```

```python
import pandas as pd
from researchstat.workflow import run_analysis_workflow

data = pd.DataFrame({
    "group": ["ctrl"] * 10 + ["trt"] * 10,
    "value": [1.2, 2.1, 1.8, 3.0, 2.5] * 2 + [3.1, 4.2, 3.8, 5.0, 4.5] * 2,
})

output = run_analysis_workflow(
    user_input="compare value between two groups",
    data=data,
    outcome="value",
    group="group",
    audit_dir="audit",
)
print(output["result"].model_dump())
```

## Documentation

- Project plan: `PROJECT_PLAN.md`
- V1 acceptance: `docs/V1_ACCEPTANCE.md`
- Research lessons: `docs/RESEARCH_LESSONS.md`
- Open source ecosystem: `docs/ECOSYSTEM.md`

## License

MIT. See `LICENSE`; third-party licenses are listed in `NOTICE`.
