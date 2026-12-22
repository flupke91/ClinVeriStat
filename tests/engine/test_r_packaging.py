import importlib.resources

from researchstat.engine.r_engine import _resolve_r_script


def test_packaged_r_script_and_protocols_exist():
    r_resource = importlib.resources.files("researchstat.engine.scripts").joinpath(
        "run_analysis.R"
    )
    assert r_resource.is_file()

    yaml_resource = importlib.resources.files("researchstat.protocols.data").joinpath(
        "v1.yaml"
    )
    assert yaml_resource.is_file()

    with _resolve_r_script() as path:
        assert path.exists()
        assert path.name == "run_analysis.R"
