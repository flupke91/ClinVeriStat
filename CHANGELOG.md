# Changelog

## 1.2.0 (V1.0 Clinical Platform) - 2026-12-20

### Added

- **Configurable institution/department branding** (`config/branding.py`, `src/researchstat/branding.py`, `.env.example`) across UI, headers, footers, Word reports, and audit logs.
- **Clinical Protocol Registry extension** (`clinical_v1.yaml`, `ProtocolRegistry.load_clinical()`, 16 total protocols preserving all 11 original V1 protocols untouched): Table 1 (`table1_clinical_v1`), foolproof auto group comparison (`auto_group_comparison_v1`), chi-square/Yates/Fisher auto-switch (`chi_square_fisher_v1`), auto correlation (`auto_correlation_v1`), and binary logistic regression (`logistic_regression_v1` with OR & 95% CI).
- **Fault-tolerant clinical data loader & privacy-safe profiler** (`src/researchstat/io/`): CSV (UTF-8/UTF-8-SIG/GB18030/GBK), XLSX, and SPSS SAV (retaining variable/value labels) with mixed-type column warnings and aggregate-only profiling.
- **Publication-ready reporting suite** (`src/researchstat/reporting/`): Chinese Medical Association A4 three-line Word (`.docx`) exporter (fixed widths, `tblHeader`, `cantSplit`, `keep_with_next`, zero vertical lines), deterministic Chinese methods/results narrative templates, 300 dpi CJK figure export (`export_png`, `cjk_font`, `bbox_inches="tight"`), and ZIP audit bundle exporter.
- **Constrained Clinical AI Planner** (`src/researchstat/planner/llm_planner.py`): OpenAI-compatible & local Ollama/vLLM endpoints with zero raw-row leakage, YAML allowlist anti-hallucination guard, `<think>`/Markdown JSON extraction, `response_format` fallback retry, offline Chinese wizard fallback, and mandatory Human-in-the-loop review (`confirm_clinical_plan`).
- **FastAPI backend + modern light-theme React/Vite/Tailwind Web UI** (`src/researchstat/web/`, `frontend/`), single-command launchers (`start.bat`, `run_platform.py`).
- **Clinical nursing demo package & docs**: `examples/clinical_demo/` with 120-patient simulated dataset & automated Python vs R 4.6.2 cross-validation report, `docs/USER_MANUAL.md` (software copyright format), `docs/V1_PLATFORM_SUMMARY.md`, and `scripts/test_real_llm_planner.py`.

### Fixed & Hardened

- **Python 3.11–3.13 annotation compatibility**: added `from __future__ import annotations` in `src/researchstat/protocols/registry.py`.
- **Safe missing-value defaults**: `999`/`-99`/`-` are **preserved by default** (non-destructively flagged) and only cleaned when explicitly opted in via UI or `custom_missing_codes`, preventing silent deletion of real clinical values.
- **Large-sample normality safety (`n > 5000`)**: both Python and R automatically switch to Stephens (1986) Anderson-Darling normality test (verified up to `n = 12,000` across engines).
- **Cross-engine UTF-8 & MLE alignment**: R engine reads CSV as UTF-8, uses `enc2utf8` + `radix` sorting (matching Python Unicode order on Chinese categories), computes exact Fisher-information SE at converged MLE for logistic regression, and automatically excludes PII columns from Table 1.
- **Word visual QA fixes**: fixed `U`/`chi2_yates` line breaks, orphan headings, duplicate group suffixes, `P=<0.001` formatting, and negative-prefix binary outcome detection (`未再入院`/`再入院`).
- **CI workflow**: switched to Python 3.12 with `[figure,test,mcp,web,clinical]` extras.

## 1.1.0 - 2026-08-06

### Added

- Detailed Simplified Chinese README with generated figure outputs, audit
  examples, and MCP tool examples.
- Agent-friendly tutorial with copy-paste prompts and a ready-to-run sample
  dataset.
- Paper draft in `docs/PAPER.md`.
- Beginner tutorial in `docs/TUTORIAL.md`.
- GitHub ecosystem metadata: `CITATION.cff`, `codemeta.json`,
  `CONTRIBUTING.md`, `SECURITY.md`, and `CODE_OF_CONDUCT.md`.
- README badges for CI, release, license, and Python version.

## 1.0.1 - 2026-08-06

### Fixed

- Golden figure test now uses a cross-platform structural baseline instead of an
  exact SVG hash, so Windows and Linux CI produce stable results.

## 1.0.0 - 2026-08-06

### Added

- Protocol Registry with 11 V1 protocols.
- Python and R statistical execution engines.
- Cross-engine validation with NIST StRD and R official datasets.
- Audit Trail with `analysis_record.json`.
- Human Review accept/override workflow.
- AI Statistical Planner with 15-scenario benchmark.
- Professional Figure Engine with SVG/PDF/TIFF output.
- Privacy masking and temporary workspace cleanup.
- Dockerfile and Docker Compose profiles.
- MCP server with stdio, sse, and streamable-http transports.
- Performance benchmark for 10000 rows.
- Multilingual documentation: English, Simplified Chinese, and Japanese.

### Notes

- Docker image not built on this machine because Docker is unavailable.
- MCP not yet tested against third-party MCP clients.
