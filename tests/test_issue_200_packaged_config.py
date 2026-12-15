"""Regression tests for OPP#200.

hatchling used to build wheels without the repo-root ``config/default.yaml``,
so ``pip install omni-pre-processor`` followed by ``opp-mcp-server`` outside a
checkout raised ``FileNotFoundError: No OPP config found``. The fix ships the
file as ``opp/config/default.yaml`` and adds that copy as the lowest-priority
discovery candidate.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import opp.config as opp_config


def _write_config(path: Path, marker: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"html: simple\n# {marker}\n", encoding="utf-8")
    return path


def _simulate_wheel_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_packaged: bool = True,
) -> Path:
    """Point ``opp.config.__file__`` at a fake site-packages layout.

    The package copy sits where hatch's force-include puts it:
    ``opp/config/default.yaml`` next to the loader module. CWD is an empty
    directory and ``$OPP_CONFIG_PATH`` is unset, so the checkout this test runs
    from cannot leak in as a discovery candidate.
    """
    package_config = tmp_path / "site-packages" / "opp" / "config"
    package_config.mkdir(parents=True)
    module_file = package_config / "__init__.py"
    module_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(opp_config, "__file__", str(module_file))

    empty_cwd = tmp_path / "cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)
    monkeypatch.delenv("OPP_CONFIG_PATH", raising=False)

    packaged = package_config / "default.yaml"
    if with_packaged:
        _write_config(packaged, "packaged copy")
    return packaged


def test_env_config_wins_over_packaged_copy(tmp_path, monkeypatch):
    packaged = _simulate_wheel_layout(tmp_path, monkeypatch)
    assert packaged.exists()
    explicit = _write_config(tmp_path / "explicit" / "custom.yaml", "explicit")
    monkeypatch.setenv("OPP_CONFIG_PATH", str(explicit))

    assert opp_config.OPPConfig().config_path == explicit


def test_cwd_config_wins_over_packaged_copy(tmp_path, monkeypatch):
    packaged = _simulate_wheel_layout(tmp_path, monkeypatch)
    assert packaged.exists()
    cwd_config = _write_config(Path.cwd() / "config" / "default.yaml", "cwd")

    assert opp_config.OPPConfig().config_path == cwd_config


def test_packaged_copy_is_found_when_nothing_else_exists(tmp_path, monkeypatch):
    packaged = _simulate_wheel_layout(tmp_path, monkeypatch)

    assert opp_config.OPPConfig().config_path == packaged


def test_no_config_anywhere_still_raises(tmp_path, monkeypatch):
    """No silent success: an empty install with no config must fail loudly."""
    _simulate_wheel_layout(tmp_path, monkeypatch, with_packaged=False)

    with pytest.raises(FileNotFoundError, match="No OPP config found"):
        opp_config.OPPConfig()


def test_explicit_missing_path_still_fails_with_not_found(tmp_path, monkeypatch):
    """OPP#206 is unchanged: an explicit bad path never falls back."""
    _simulate_wheel_layout(tmp_path, monkeypatch)

    with pytest.raises(opp_config.OPPConfigError) as excinfo:
        opp_config.OPPConfig(tmp_path / "does-not-exist.yaml")
    assert excinfo.value.code == "OPP_CONFIG_NOT_FOUND"
