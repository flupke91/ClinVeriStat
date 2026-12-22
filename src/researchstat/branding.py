"""Global configurable branding settings.

Reads from environment variables and an optional `.env` file so the platform
name, logo text, copyright footer, and export document headers can be changed
in one place without modifying business logic.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field


_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


class BrandingConfig(BaseModel):
    app_name: str = Field(default="循证数核临床科研统计交叉验证系统")
    app_short_name: str = Field(default="循证数核")
    app_subtitle: str = Field(
        default="协议约束 · 双引擎交叉验证 · 本地隐私安全的临床科研统计平台"
    )
    app_version: str = Field(default="1.2.0")
    logo_text: str = Field(default="循证数核")
    copyright_text: str = Field(
        default="© 2026 循证数核临床科研统计交叉验证系统 · 开源自主可控医学科研统计平台"
    )
    export_header: str = Field(
        default="循证数核临床科研统计交叉验证系统 — 临床科研统计分析报告"
    )
    institution_name: str = Field(default="")


def get_branding(env_file: str | Path | None = None) -> BrandingConfig:
    """Load branding configuration from environment variables and optional `.env`."""
    target_env = (
        Path(env_file) if env_file is not None else _DEFAULT_REPO_ROOT / ".env"
    )
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    return BrandingConfig(
        app_name=os.environ.get("APP_NAME", "循证数核临床科研统计交叉验证系统"),
        app_short_name=os.environ.get("APP_SHORT_NAME", "循证数核"),
        app_subtitle=os.environ.get(
            "APP_SUBTITLE",
            "协议约束 · 双引擎交叉验证 · 本地隐私安全的临床科研统计平台",
        ),
        app_version=os.environ.get("APP_VERSION", "1.0.0"),
        logo_text=os.environ.get("LOGO_TEXT", "循证数核"),
        copyright_text=os.environ.get(
            "COPYRIGHT_TEXT",
            "© 2026 循证数核临床科研统计交叉验证系统 · 开源自主可控医学科研统计平台",
        ),
        export_header=os.environ.get(
            "EXPORT_HEADER", "循证数核临床科研统计交叉验证系统 — 临床科研统计分析报告"
        ),
        institution_name=os.environ.get("INSTITUTION_NAME", ""),
    )


__all__ = ["BrandingConfig", "get_branding"]
