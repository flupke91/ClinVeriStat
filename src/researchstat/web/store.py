"""In-memory session store and managed artifact directory for the Web API."""

from __future__ import annotations

import os
import secrets
import shutil
import tempfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from ..audit.records import AnalysisRecord
from ..engine.models import AnalysisResult
from ..io.profiler import DatasetProfile
from ..planner.llm_planner import LLMSettings, get_llm_settings
from ..review.models import PlanReview


@dataclass
class DatasetSession:
    dataset_id: str
    filename: str
    file_format: str
    encoding: str | None
    raw_df: pd.DataFrame
    active_df: pd.DataFrame
    variable_labels: dict[str, str]
    value_labels: dict[str, dict[Any, str]]
    cleaning_report: dict[str, Any]
    warnings: list[str]
    profile: DatasetProfile
    dataset_hash: str
    privacy_applied: bool = False
    privacy_mode: str = "redact"
    masked_columns: list[str] = field(default_factory=list)
    scale_overrides: dict[str, str] = field(default_factory=dict)
    raw_source_bytes: bytes | None = None
    raw_source_path: Path | None = None


@dataclass
class AnalysisRunSession:
    run_id: str
    dataset_id: str
    result: AnalysisResult
    record: AnalysisRecord
    review: PlanReview
    narrative: dict[str, str]
    three_line_table: dict[str, Any]
    cross_engine_summary: dict[str, Any] | None
    figure_paths: dict[str, Path] = field(default_factory=dict)
    run_dir: Path | None = None


class SessionStore:
    def __init__(
        self,
        work_root: str | Path | None = None,
        env_file: str | Path | None = None,
    ) -> None:
        self.work_root = (
            Path(work_root)
            if work_root is not None
            else Path(tempfile.mkdtemp(prefix="clinveristat-web-"))
        )
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.audit_dir = self.work_root / "audit"
        self.audit_dir.mkdir(parents=True, exist_ok=True)
        if env_file is not None:
            self.env_file = Path(env_file)
        elif work_root is not None:
            # Keep isolated test/custom workspaces from mutating repo root .env
            self.env_file = self.work_root / ".env"
        else:
            self.env_file = Path(__file__).resolve().parents[3] / ".env"
        self.datasets: OrderedDict[str, DatasetSession] = OrderedDict()
        self.runs: OrderedDict[str, AnalysisRunSession] = OrderedDict()
        self.max_datasets = 30
        self.max_runs = 50
        self.hash_salt = os.environ.get("RESEARCHSTAT_HASH_SALT") or secrets.token_hex(16)
        self.llm_settings: LLMSettings = get_llm_settings(env_file=self.env_file)

    def put_dataset(self, session: DatasetSession) -> None:
        self.datasets[session.dataset_id] = session
        self.datasets.move_to_end(session.dataset_id)
        while len(self.datasets) > self.max_datasets:
            self.datasets.popitem(last=False)

    def put_run(self, session: AnalysisRunSession) -> None:
        self.runs[session.run_id] = session
        self.runs.move_to_end(session.run_id)
        while len(self.runs) > self.max_runs:
            _, evicted = self.runs.popitem(last=False)
            if evicted.run_dir and evicted.run_dir.is_dir():
                shutil.rmtree(evicted.run_dir, ignore_errors=True)

    def run_dir(self, run_id: str) -> Path:
        path = self.work_root / "runs" / run_id
        path.mkdir(parents=True, exist_ok=True)
        return path
