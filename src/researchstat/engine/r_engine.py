"""R subprocess adapter for the statistical execution engine."""

from __future__ import annotations

from contextlib import contextmanager
import importlib.resources
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

from ..protocols.registry import ProtocolRegistry
from .models import AnalysisRequest, AnalysisResult


class REngineError(Exception):
    """Base error for the R engine adapter."""


class REngineUnavailableError(REngineError):
    """Raised when Rscript cannot be located."""


class REngineExecutionError(REngineError):
    """Raised when the R subprocess fails."""


_R_SCRIPT = Path(__file__).resolve().parents[3] / "r_engine" / "run_analysis.R"


@contextmanager
def _resolve_r_script() -> Iterator[Path]:
    """Resolve the packaged R runner script for both editable and wheel installs."""
    resource = importlib.resources.files("researchstat.engine.scripts").joinpath(
        "run_analysis.R"
    )
    if resource.is_file():
        with importlib.resources.as_file(resource) as path:
            yield path
            return
    if _R_SCRIPT.exists():
        yield _R_SCRIPT
        return
    raise REngineError(
        "Packaged R analysis script 'run_analysis.R' could not be found."
    )


def _parse_r_timeout() -> float:
    raw = os.environ.get("RESEARCHSTAT_R_TIMEOUT")
    if raw is None or not raw.strip():
        return 45.0
    try:
        val = float(raw.strip())
    except ValueError as exc:
        raise REngineExecutionError(
            f"RESEARCHSTAT_R_TIMEOUT 配置无效（必须为有限正数秒）：{raw!r}"
        ) from exc
    if not math.isfinite(val) or val <= 0:
        raise REngineExecutionError(
            f"RESEARCHSTAT_R_TIMEOUT 配置无效（必须为有限正数秒）：{raw!r}"
        )
    return val


def find_rscript() -> str:
    configured = os.environ.get("RSCRIPT_PATH")
    if configured is not None and configured.strip():
        raw = configured.strip()
        cand = Path(raw)
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
        resolved = shutil.which(raw)
        if resolved:
            return resolved
        raise REngineUnavailableError(
            f"配置的 RSCRIPT_PATH 不存在或不可执行：{raw}"
        )

    found = shutil.which("Rscript")
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA")
    search_roots: list[Path] = [Path(os.environ.get("R_ROOT", "C:/Program Files/R"))]
    if local_app_data:
        search_roots.append(Path(local_app_data) / "Programs" / "R")

    for r_root in search_roots:
        if r_root.exists():
            candidates = sorted(
                [
                    *r_root.glob("bin/Rscript.exe"),
                    *r_root.glob("bin/x64/Rscript.exe"),
                    *r_root.glob("*/bin/Rscript.exe"),
                    *r_root.glob("*/bin/x64/Rscript.exe"),
                ],
                reverse=True,
            )
            if candidates:
                return str(candidates[0])

    raise REngineUnavailableError(
        "Rscript not found. Set RSCRIPT_PATH or install R."
    )


def is_r_available() -> bool:
    try:
        find_rscript()
        return True
    except REngineUnavailableError:
        return False


def _r_libs_user() -> str | None:
    configured = os.environ.get("R_LIBS_USER")
    if configured:
        return configured
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        win_lib_root = Path(local_app_data) / "R" / "win-library"
        if win_lib_root.exists():
            version_dirs = sorted(
                (p for p in win_lib_root.iterdir() if p.is_dir()),
                key=lambda p: p.name,
                reverse=True,
            )
            if version_dirs:
                return str(version_dirs[0])
    return None


class REngine:
    """Protocol-bound R execution engine."""

    def run(
        self,
        request: AnalysisRequest,
        registry: ProtocolRegistry | None = None,
    ) -> AnalysisResult:
        return run_analysis(request, registry=registry)


def run_analysis(
    request: AnalysisRequest,
    registry: ProtocolRegistry | None = None,
) -> AnalysisResult:
    if registry is None:
        default_reg = ProtocolRegistry.load_default()
        if request.protocol_id in default_reg:
            registry = default_reg
        else:
            registry = ProtocolRegistry.load_clinical()
    protocol = registry.get(request.protocol_id)

    alpha = request.alpha if request.alpha is not None else protocol.alpha
    ci_level = (
        float(request.ci_level)
        if request.ci_level is not None
        else round(1.0 - float(alpha), 10)
    )
    predictor_types: dict[str, str] = {}
    for col in request.predictors:
        if col not in request.data.columns:
            continue
        series = request.data[col]
        if pd.api.types.is_bool_dtype(series):
            predictor_types[col] = "bool"
        elif pd.api.types.is_numeric_dtype(series):
            predictor_types[col] = "numeric"
        else:
            predictor_types[col] = "categorical"

    params: dict[str, Any] = {
        "protocol_id": request.protocol_id,
        "method": protocol.method.value,
        "outcome": request.outcome,
        "group": request.group,
        "factor2": request.factor2,
        "paired_by": request.paired_by,
        "predictors": list(request.predictors),
        "predictor_types": predictor_types,
        "variables": list(request.variables),
        "categorical_vars": list(request.categorical_vars),
        "positive_label": request.positive_label,
        "alpha": alpha,
        "ci_level": ci_level,
        "alternative": request.alternative,
        "reference_label": request.reference_label,
        "reference_levels": dict(request.reference_levels or {}),
        "scale_overrides": dict(request.scale_overrides or {}),
        "variance": protocol.assumptions.variance.value,
    }

    rscript = find_rscript()
    with tempfile.TemporaryDirectory(prefix="researchstat-r-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        data_path = tmp_path / "data.csv"
        params_path = tmp_path / "params.json"
        output_path = tmp_path / "output.json"

        request.data.to_csv(data_path, index=False, encoding="utf-8")
        params_path.write_text(
            json.dumps(params, ensure_ascii=False), encoding="utf-8"
        )

        env = os.environ.copy()
        r_libs = _r_libs_user()
        if r_libs:
            env["R_LIBS_USER"] = r_libs

        timeout_sec = _parse_r_timeout()
        with _resolve_r_script() as r_script_path:
            try:
                completed = subprocess.run(
                    [
                        rscript,
                        str(r_script_path),
                        str(params_path),
                        str(data_path),
                        str(output_path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise REngineExecutionError(
                    f"R 引擎执行超时（>{timeout_sec:g}s），已中止进程。"
                ) from exc
            except OSError as exc:
                raise REngineExecutionError(
                    f"启动 R 子进程失败：{exc}"
                ) from exc

        if completed.returncode != 0:
            detail = completed.stderr.strip()
            if output_path.exists():
                try:
                    error_data = json.loads(output_path.read_text(encoding="utf-8"))
                    detail = error_data.get("error", detail)
                except (json.JSONDecodeError, OSError):
                    pass
            raise REngineExecutionError(detail or "R 子进程异常退出")

        try:
            output = json.loads(output_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise REngineExecutionError("R 引擎返回了非法或损坏的 JSON 结果。") from exc

    for key in ("statistics", "p_values", "effect_size", "parameters", "metadata"):
        if output.get(key) == []:
            output[key] = {}

    return AnalysisResult.model_validate(output)
