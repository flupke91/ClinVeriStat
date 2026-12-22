import io

import numpy as np
import openpyxl
import pandas as pd
import pyreadstat
import pytest

from researchstat.io import DataLoadError, load_clinical_dataset, profile_dataset


def test_csv_gbk_chinese_headers_and_default_preserves_999():
    csv_text = (
        "姓名,分组,年龄,疼痛评分,住院费用\n"
        "张三,干预组,45,3.5,999\n"
        "李四,对照组,NA,-,1200\n"
        "王五,干预组,62,4.2,缺失\n"
        "赵六,对照组,58,,800\n"
    )
    raw = csv_text.encode("gbk")

    # DEFAULT: only unambiguous blanks/NA/缺失 are cleaned; 999 & '-' are PRESERVED!
    loaded = load_clinical_dataset(raw, filename="临床护理.csv")
    assert loaded.encoding in {"gb18030", "gbk"}
    assert list(loaded.data.columns) == ["姓名", "分组", "年龄", "疼痛评分", "住院费用"]
    assert pd.isna(loaded.data.loc[1, "年龄"])
    assert pd.isna(loaded.data.loc[3, "疼痛评分"])
    assert pd.isna(loaded.data.loc[2, "住院费用"])
    # CRITICAL SAFETY CHECK: real clinical value 999 MUST NOT be wiped by default!
    assert float(loaded.data.loc[0, "住院费用"]) == 999.0
    # '-' is preserved by default & flagged in detected_potential_missing_codes
    assert loaded.data.loc[1, "疼痛评分"] == "-"
    detected = loaded.cleaning_report["detected_potential_missing_codes"]
    assert "住院费用" in detected and "999" in detected["住院费用"]
    assert "疼痛评分" in detected and "-" in detected["疼痛评分"]

    # OPT-IN: user explicitly enables custom missing codes ("999", "-")
    cleaned_optin = load_clinical_dataset(
        raw, filename="临床护理.csv", custom_missing_codes=("999", "-")
    )
    assert pd.isna(cleaned_optin.data.loc[0, "住院费用"])
    assert pd.isna(cleaned_optin.data.loc[1, "疼痛评分"])


def test_csv_utf8_sig_and_mixed_type_warning():
    csv_text = (
        "分组,舒张压\n"
        "A,80\n"
        "A,85\n"
        "B,偏高\n"
        "B,78\n"
        "A,82\n"
    )
    raw = csv_text.encode("utf-8-sig")
    loaded = load_clinical_dataset(raw, filename="bp.csv")

    assert loaded.encoding == "utf-8-sig"
    assert len(loaded.cleaning_report["mixed_type_columns"]) == 1
    assert loaded.cleaning_report["mixed_type_columns"][0]["column"] == "舒张压"
    assert any("混合类型" in w for w in loaded.warnings)


def test_xlsx_loading(tmp_path):
    path = tmp_path / "ward.xlsx"
    df = pd.DataFrame({"分组": ["对照组", "干预组"], "得分": [65.5, 78.0]})
    df.to_excel(path, index=False, engine="openpyxl")

    loaded = load_clinical_dataset(path)
    assert loaded.file_format == "xlsx"
    assert loaded.data.shape == (2, 2)


def test_sav_loading_preserves_labels(tmp_path):
    path = tmp_path / "clinical_demo.sav"
    df = pd.DataFrame({"group": [1, 2, 1, 2], "score": [10.0, 15.0, 11.0, 16.0]})
    pyreadstat.write_sav(
        df,
        str(path),
        column_labels={"group": "治疗分组", "score": "舒适度评分"},
        variable_value_labels={"group": {1: "常规护理", 2: "循证护理"}},
    )

    loaded = load_clinical_dataset(path)
    assert loaded.file_format == "sav"
    assert loaded.variable_labels["group"] == "治疗分组"
    assert loaded.variable_labels["score"] == "舒适度评分"
    assert loaded.value_labels["group"][1] == "常规护理"


def test_profiler_never_leaks_sensitive_values():
    df = pd.DataFrame(
        {
            "姓名": ["绝密患者甲", "绝密患者乙", "绝密患者丙", "绝密患者丁"],
            "联系电话": ["13800001111", "13800002222", "13800003333", "13800004444"],
            "分组": ["对照组", "对照组", "干预组", "干预组"],
            "年龄": [50, 52, 48, 51],
        }
    )
    prof = profile_dataset(df)
    serialized = prof.model_dump_json()

    assert "姓名" in prof.sensitive_columns
    assert "联系电话" in prof.sensitive_columns
    assert "绝密患者甲" not in serialized
    assert "13800001111" not in serialized


def test_empty_file_raises_friendly_error():
    with pytest.raises(DataLoadError):
        load_clinical_dataset(b"", filename="empty.csv")
