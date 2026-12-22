import zipfile
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from researchstat.engine import is_r_available
from researchstat.web import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(work_root=tmp_path)
    return TestClient(app)


def test_system_info_and_protocols(client):
    r_sys = client.get("/api/system/info")
    assert r_sys.status_code == 200
    body = r_sys.json()
    assert body["branding"]["app_name"]
    assert body["python_engine"]["name"] == "python"
    assert body["nist_certified"] is True
    assert "privacy_status" in body

    r_prot = client.get("/api/protocols")
    assert r_prot.status_code == 200
    prot = r_prot.json()
    assert prot["total"] == 16
    ids = {p["id"] for p in prot["protocols"]}
    assert "table1_clinical_v1" in ids
    assert "auto_group_comparison_v1" in ids
    assert "logistic_regression_v1" in ids


def test_upload_gbk_and_dirty_error_returns_400(client):
    csv_bytes = (
        "姓名,分组,评分\n"
        "张三,A,10\n"
        "李四,B,NA\n"
        "王五,A,12\n"
    ).encode("gbk")
    r_ok = client.post(
        "/api/datasets/upload",
        files={"file": ("测试.csv", csv_bytes, "text/csv")},
        data={"treat_999_as_missing": "true"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["row_count"] == 3

    r_bad = client.post(
        "/api/datasets/upload",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert r_bad.status_code == 400
    assert "detail" in r_bad.json()


def test_full_demo_flow_with_privacy_planner_dual_engine_and_exports(client):
    # 1. Load built-in clinical nursing demo dataset
    r_demo = client.post("/api/datasets/demo")
    assert r_demo.status_code == 200
    ds = r_demo.json()
    ds_id = ds["dataset_id"]
    assert ds["row_count"] == 120
    assert "患者姓名" in ds["profile"]["sensitive_columns"]

    # 2. Toggle privacy redaction ON then OFF check
    r_priv = client.post(
        f"/api/datasets/{ds_id}/privacy",
        json={"enabled": True, "mode": "redact"},
    )
    assert r_priv.status_code == 200
    assert r_priv.json()["privacy_applied"] is True
    assert r_priv.json()["preview_rows"][0]["患者姓名"] == "[已脱敏]"
    assert r_priv.json()["dataset_hash"] != ds["dataset_hash"]

    # 3. Constrained AI Planner (offline wizard)
    r_plan = client.post(
        "/api/planner/recommend",
        json={
            "dataset_id": ds_id,
            "user_input": "比较循证干预组与常规护理组的住院总费用_元差异",
        },
    )
    assert r_plan.status_code == 200
    rec = r_plan.json()
    assert rec["recommended_protocol_id"] == "auto_group_comparison_v1"
    assert rec["outcome"] == "住院总费用_元"
    assert rec["group"] == "护理分组"

    # 4. Execute Auto Group Comparison (with R dual-engine cross-validation if available)
    r_exec = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "user_input": "比较住院总费用_元",
            "recommended_protocol_id": rec["recommended_protocol_id"],
            "final_protocol_id": rec["recommended_protocol_id"],
            "outcome": "住院总费用_元",
            "group": "护理分组",
            "alpha": 0.05,
            "cross_validate_r": True,
            "generate_figure": True,
        },
    )
    assert r_exec.status_code == 200
    run_data = r_exec.json()
    assert run_data["result"]["metadata"]["selected_protocol_id"] == "mann_whitney_u_v1"
    assert len(run_data["result"]["decision_trace"]) >= 3
    if is_r_available():
        assert run_data["cross_engine_summary"]["passed"] is True

    # 5. Figure, DOCX, and ZIP exports
    r_png = client.get(run_data["figure_urls"]["png"])
    assert r_png.status_code == 200
    assert r_png.content[:4] == b"\x89PNG"

    r_docx = client.get(run_data["export_docx_url"])
    assert r_docx.status_code == 200
    assert len(r_docx.content) > 5000

    r_zip = client.get(run_data["export_bundle_url"])
    assert r_zip.status_code == 200
    with zipfile.ZipFile(BytesIO(r_zip.content)) as zf:
        names = set(zf.namelist())
        assert "audit_record.json" in names
        assert "audit_report.md" in names
        assert any(n.endswith(".docx") for n in names)

    # 6. Table 1 execution
    r_t1 = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "table1_clinical_v1",
            "group": "护理分组",
            "cross_validate_r": False,
            "generate_figure": True,
        },
    )
    assert r_t1.status_code == 200
    assert r_t1.json()["three_line_table"]["headers"][0] == "基线特征"

    # 7. Logistic regression execution with R cross-validation
    r_lr = client.post(
        "/api/analysis/execute",
        json={
            "dataset_id": ds_id,
            "final_protocol_id": "logistic_regression_v1",
            "outcome": "30天再入院",
            "predictors": ["年龄", "干预后焦虑评分_SAS", "护理分组"],
            "cross_validate_r": True,
            "generate_figure": False,
        },
    )
    assert r_lr.status_code == 200
    if is_r_available():
        assert r_lr.json()["cross_engine_summary"]["passed"] is True


def test_llm_settings_switch_and_spa_served(client):
    r_upd = client.post(
        "/api/settings/llm",
        json={
            "mode": "ollama",
            "api_base_url": "http://127.0.0.1:11434/v1",
            "model_name": "qwen2.5:7b",
        },
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["privacy_status"]["level"] == "local_llm"
    assert r_upd.json()["privacy_status"]["data_leaves_machine"] is False

    r_spa = client.get("/")
    assert r_spa.status_code == 200
    assert "<div id=\"root\">" in r_spa.text
