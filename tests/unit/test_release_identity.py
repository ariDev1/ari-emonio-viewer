from __future__ import annotations

from pathlib import Path
import tomllib

from emonio_viewer import __version__


def test_v0433_testing_release_identity_is_consistent() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == "0.4.33"
    assert project["project"]["scripts"]["emonio-viewer"] == "emonio_viewer.main_v0416:main"
    assert __version__ == "0.4.33"
    overview = Path("ARI_EMONIO_VIEWER_TECHNICAL_OVERVIEW.md").read_text(encoding="utf-8")
    assert "**Current testing branch:** v0.4.33 Testing" in overview
    assert "The `testing` branch is v0.4.33 Testing" in overview
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [0.4.33]" in changelog
    assert "ARI Electrical Visualization Standard" in changelog
    launcher = Path("start-emonio-viewer.sh").read_text(encoding="utf-8")
    assert 'VIEWER_URL="${VIEWER_URL_BASE}/?v=${APP_VERSION}"' in launcher


def test_v0433_readme_keeps_v0414_as_trusted_release_baseline() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "trusted field baseline is **v0.4.14**" in readme
    assert "**v0.4.33 Testing**" in readme
    assert "Negative-Condition Monitor" in readme
    assert "trusted field baseline is **v0.4.33**" not in readme
