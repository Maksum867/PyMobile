"""Tests for the 100+ verified package registry and on-device smoke test runner."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from pymobile.cli import main as cli_main
from pymobile.compiler.package_registry import (
    MINIMUM_KPI_PACKAGES,
    VERIFIED_PACKAGES,
    check_project_packages,
    generate_device_smoke_script,
    list_packages,
    lookup_package,
    run_device_smoke_via_adb,
)
from pymobile.core.config import ProjectConfig

requires_pillow = pytest.mark.skipif(
    importlib.util.find_spec("PIL") is None, reason="Pillow is not installed"
)


def test_verified_package_registry_contains_at_least_one_hundred_packages() -> None:
    assert len(VERIFIED_PACKAGES) >= MINIMUM_KPI_PACKAGES
    pure = list_packages(kind="pure-python")
    native = list_packages(kind="native-wheel")
    assert len(pure) >= 80
    assert len(native) >= 15

    for entry in VERIFIED_PACKAGES.values():
        assert entry.name
        assert entry.import_name
        assert entry.smoke_code
        compile(entry.smoke_code, f"<smoke:{entry.name}>", "exec")

    assert lookup_package("Pillow>=10.0") is not None
    assert lookup_package("httpx==0.27.0") is not None


def test_check_project_packages_classifies_verified_and_unknown_requirements(
    tmp_path: Path,
) -> None:
    cfg = ProjectConfig(
        name="RegApp",
        package="com.example.reg",
        dependencies=["httpx>=0.27", "totally-unknown-pkg-xyz==1.0"],
        wheels=["numpy", "orjson"],
        root=tmp_path,
    )
    report = check_project_packages(cfg)
    assert report.registry_total >= MINIMUM_KPI_PACKAGES
    assert report.verified_count == 3
    assert report.unknown_count == 1
    by_norm = {item.normalized: item for item in report.items}
    assert by_norm["httpx"].verified is True
    assert by_norm["numpy"].kind == "native-wheel"
    assert by_norm["totally-unknown-pkg-xyz"].verified is False


@requires_pillow
def test_generate_device_smoke_script_runs_and_reports_json_status(tmp_path: Path) -> None:
    script_text = generate_device_smoke_script(["packaging", "pillow", "httpx"])
    script_path = tmp_path / "smoke.py"
    script_path.write_text(script_text, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    statuses = {row["name"]: row["status"] for row in payload["results"]}
    assert statuses["packaging"] == "passed"
    assert statuses["pillow"] == "passed"
    assert statuses["httpx"] in ("passed", "not_installed")


def test_run_device_smoke_via_adb_pushes_and_executes_script_on_device(
    tmp_path: Path, monkeypatch: object
) -> None:
    script = tmp_path / "smoke.py"
    script.write_text("print('{}')", encoding="utf-8")
    commands: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        if "shell" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    {"python": "3.14.0", "results": [{"name": "numpy", "status": "passed"}]}
                ),
                "",
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _fake_run)  # type: ignore[attr-defined]
    res = run_device_smoke_via_adb("/usr/bin/adb", "com.example.demo", script, serial="emu-1")
    assert res["results"][0]["status"] == "passed"
    assert any("push" in cmd for cmd in commands)
    assert any("run-as" in cmd and "com.example.demo" in cmd for cmd in commands)


def test_cli_registry_list_and_check_output_json_and_kpi(tmp_path: Path, capsys: object) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pymobile.toml").write_text(
        '[app]\nname = "Demo"\npackage = "com.example.demo"\n'
        'dependencies = ["httpx", "pydantic"]\n',
        encoding="utf-8",
    )
    rc_list = cli_main(["registry", "list", "--json"])
    assert rc_list == 0
    listed = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert listed["total"] >= MINIMUM_KPI_PACKAGES

    rc_check = cli_main(["registry", "check", "--config", str(proj / "pymobile.toml"), "--json"])
    assert rc_check == 0
    checked = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert checked["verified_count"] == 2
    assert checked["unknown_count"] == 0
