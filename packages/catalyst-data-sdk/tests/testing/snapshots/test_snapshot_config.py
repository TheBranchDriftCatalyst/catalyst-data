import pytest
from catalyst_data_sdk.testing.snapshots.config import SnapshotConfig
from pydantic import ValidationError


def test_project_relative_root_is_independent_of_working_directory(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    config = project / "pyproject.toml"
    config.write_text('[tool.catalyst-data.snapshots]\nroot = "snapshots"\n')
    monkeypatch.chdir(tmp_path)
    assert SnapshotConfig.from_project(config).root == project / "snapshots"
    assert SnapshotConfig.from_project(config, override=str(tmp_path / "alternate")).root == tmp_path / "alternate"
    config.write_text('[tool.catalyst-data.snapshots]\nroot = "snapshots"\nunknown = true\n')
    with pytest.raises(ValidationError):
        SnapshotConfig.from_project(config)


def test_table_path_is_retargetable_by_a_non_portfoliarr_host(tmp_path):
    """A host that keeps snapshot settings under its own key can point at it."""
    project = tmp_path / "project"
    project.mkdir()
    config = project / "pyproject.toml"
    config.write_text('[tool.other-host.captures]\nroot = "captures"\n')
    assert (
        SnapshotConfig.from_project(config, table_path=("tool", "other-host", "captures")).root == project / "captures"
    )
    # The default table path still reads portfoliarr's historical location.
    config.write_text(
        '[tool.other-host.captures]\nroot = "captures"\n[tool.catalyst-data.snapshots]\nroot = "snapshots"\n'
    )
    assert SnapshotConfig.from_project(config).root == project / "snapshots"


def test_absent_table_falls_back_to_the_configured_default_root(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    config = project / "pyproject.toml"
    config.write_text('[project]\nname = "host"\n')
    assert SnapshotConfig.from_project(config).root == project / "snapshots"
    assert SnapshotConfig.from_project(config, default_root="captures").root == project / "captures"
    assert SnapshotConfig.from_project(config, table_path=("tool", "missing")).root == project / "snapshots"
