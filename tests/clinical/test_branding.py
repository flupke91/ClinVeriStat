from pathlib import Path

from config.branding import BrandingConfig, get_branding


def test_default_branding():
    cfg = get_branding(env_file=Path("nonexistent.env"))
    assert isinstance(cfg, BrandingConfig)
    assert cfg.app_name
    assert cfg.logo_text
    assert cfg.export_header
    assert cfg.copyright_text


def test_branding_env_override(monkeypatch, tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text(
        "APP_NAME=循证护理统计台\n"
        "LOGO_TEXT=EBNStat\n"
        "EXPORT_HEADER=自定义导出抬头\n",
        encoding="utf-8",
    )
    for key in ("APP_NAME", "LOGO_TEXT", "EXPORT_HEADER"):
        monkeypatch.delenv(key, raising=False)

    cfg = get_branding(env_file=env_path)
    assert cfg.app_name == "循证护理统计台"
    assert cfg.logo_text == "EBNStat"
    assert cfg.export_header == "自定义导出抬头"
