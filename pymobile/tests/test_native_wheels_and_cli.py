"""Tests for Android native wheels (numpy, Pillow, cryptography, orjson, pydantic-core) and CLI."""

from __future__ import annotations

import importlib.machinery
import json
import struct
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from pymobile import cli
from pymobile.compiler.pipeline import BuildPipeline
from pymobile.compiler.wheels import (
    SUPPORTED_NATIVE_PACKAGES,
    add_wheel,
    check_wheels,
    inspect_wheel,
    list_wheels,
    prepare_wheels,
    remove_wheel,
)
from pymobile.core.config import load_config
from pymobile.core.wheel_loader import (
    MANIFEST_FILENAME,
    NativeWheelFinder,
    install_wheel_loader,
    mangle_extension_filename,
)
from pymobile.errors import PyMobileError


def _make_minimal_elf64(machine: int, align: int = 0x4000) -> bytes:
    """Build a minimal 64-bit little-endian ELF header + one PT_LOAD program header."""
    e_ident = b"\x7fELF\x02\x01\x01" + b"\x00" * 9
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        e_ident,
        3,  # ET_DYN
        machine,
        1,
        0,
        64,  # e_phoff
        0,
        0,
        64,  # e_ehsize
        56,  # e_phentsize
        1,  # e_phnum
        64,
        0,
        0,
    )
    phdr = struct.pack(
        "<IIQQQQQQ",
        1,  # PT_LOAD
        5,  # PF_R | PF_X
        0,
        0,
        0,
        0x1000,
        0x1000,
        align,
    )
    return header + phdr + b"\x00" * 128


def _write_wheel(
    directory: Path,
    filename: str,
    files: dict[str, bytes],
    *,
    purelib: bool = False,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    wheel_path = directory / filename
    dist = filename.split("-")[0]
    ver = filename.split("-")[1]
    dist_info = f"{dist}-{ver}.dist-info"
    all_files = dict(files)
    all_files.setdefault(
        f"{dist_info}/WHEEL",
        (
            "Wheel-Version: 1.0\n"
            "Generator: test\n"
            f"Root-Is-Purelib: {'true' if purelib else 'false'}\n"
        ).encode(),
    )
    all_files.setdefault(
        f"{dist_info}/METADATA",
        f"Metadata-Version: 2.1\nName: {dist}\nVersion: {ver}\n".encode(),
    )
    all_files.setdefault(f"{dist_info}/RECORD", b"")

    with zipfile.ZipFile(wheel_path, "w") as archive:
        for member, data in all_files.items():
            archive.writestr(member, data)
    return wheel_path


def _create_app_project(root: Path, *, abis: str = '["arm64-v8a"]') -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pymobile.toml").write_text(
        "[app]\n"
        'name = "WheelDemo"\n'
        'package = "com.example.wheeldemo"\n'
        'version = "1.0.0"\n'
        f"abis = {abis}\n",
        encoding="utf-8",
    )
    (root / "main.py").write_text(
        "import numpy\n"
        "from pymobile import App, Label, Screen\n\n"
        "class Home(Screen):\n"
        "    def build(self):\n"
        '        return Label("NumPy ready")\n\n'
        'App("WheelDemo").run(Home())\n',
        encoding="utf-8",
    )
    return root


def test_supported_native_packages_cover_flagship_android_distributions() -> None:
    assert set(SUPPORTED_NATIVE_PACKAGES) == {
        "numpy",
        "pillow",
        "cryptography",
        "orjson",
        "pydantic-core",
    }
    assert SUPPORTED_NATIVE_PACKAGES["cryptography"].supports_abi3 is True
    assert SUPPORTED_NATIVE_PACKAGES["orjson"].supports_abi3 is True
    assert SUPPORTED_NATIVE_PACKAGES["pydantic-core"].supports_abi3 is True


def test_inspect_wheel_accepts_android_arm64_x86_64_and_abi3_wheels(tmp_path: Path) -> None:
    numpy_ext = "numpy/_core/_multiarray_umath.cpython-314-aarch64-linux-android.so"
    arm64_whl = _write_wheel(
        tmp_path,
        "numpy-2.2.0-cp314-cp314-android_24_arm64_v8a.whl",
        {
            "numpy/__init__.py": b"__version__ = '2.2.0'\n",
            numpy_ext: _make_minimal_elf64(183, 0x4000),
        },
    )
    info = inspect_wheel(arm64_whl, target_abis=("arm64-v8a",), min_sdk=24)
    assert info.name == "numpy"
    assert info.version == "2.2.0"
    assert info.abis == ("arm64-v8a",)
    assert info.is_native is True
    assert info.alignment_issues == ()

    abi3_whl = _write_wheel(
        tmp_path,
        "orjson-3.10.0-cp311-abi3-android_24_x86_64.whl",
        {
            "orjson/__init__.py": b"",
            "orjson/orjson.abi3.so": _make_minimal_elf64(62, 0x4000),
        },
    )
    abi3_info = inspect_wheel(abi3_whl, target_abis=("x86_64",), min_sdk=24)
    assert abi3_info.abis == ("x86_64",)
    assert abi3_info.alignment_issues == ()


def test_inspect_wheel_rejects_desktop_platforms_wrong_elf_arch_and_unsafe_paths(
    tmp_path: Path,
) -> None:
    desktop = _write_wheel(
        tmp_path,
        "numpy-2.2.0-cp314-cp314-manylinux_2_17_aarch64.whl",
        {"numpy/__init__.py": b""},
    )
    with pytest.raises(PyMobileError, match="Desktop wheel platform"):
        inspect_wheel(desktop, target_abis=("arm64-v8a",))

    wrong_arch = _write_wheel(
        tmp_path,
        "orjson-3.10.0-cp314-cp314-android_24_arm64_v8a.whl",
        {"orjson/orjson.cpython-314.so": _make_minimal_elf64(62, 0x4000)},
    )
    with pytest.raises(PyMobileError, match="ELF architecture"):
        inspect_wheel(wrong_arch, target_abis=("arm64-v8a",))

    traversal = tmp_path / "bad-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(traversal, "w") as zf:
        zf.writestr("../escape.py", b"x = 1\n")
        zf.writestr("bad-1.0.0.dist-info/WHEEL", b"Root-Is-Purelib: true\n")
    with pytest.raises(PyMobileError, match="unsafe path"):
        inspect_wheel(traversal, target_abis=("arm64-v8a",))


def test_inspect_wheel_reports_4kb_elf_alignment_warning(tmp_path: Path) -> None:
    whl = _write_wheel(
        tmp_path,
        "pillow-11.0.0-cp314-cp314-android_24_arm64_v8a.whl",
        {
            "PIL/__init__.py": b"",
            "PIL/_imaging.cpython-314-aarch64-linux-android.so": _make_minimal_elf64(183, 0x1000),
        },
    )
    info = inspect_wheel(whl, target_abis=("arm64-v8a",))
    assert len(info.alignment_issues) == 1
    assert "0x1000" in info.alignment_issues[0]


def test_wheels_cli_add_list_check_and_remove_local_wheel(tmp_path: Path, capsys) -> None:
    proj = _create_app_project(tmp_path / "app")
    whl = _write_wheel(
        tmp_path / "downloads",
        "cryptography-44.0.0-cp311-abi3-android_24_arm64_v8a.whl",
        {
            "cryptography/__init__.py": b"__all__ = []\n",
            "cryptography/hazmat/bindings/_rust.abi3.so": _make_minimal_elf64(183, 0x4000),
        },
    )

    rc = cli.main(["wheels", "add", str(whl), "--config", str(proj)])
    assert rc == 0
    config = load_config(proj)
    assert config.wheels == [
        "wheels/arm64-v8a/cryptography-44.0.0-cp311-abi3-android_24_arm64_v8a.whl"
    ]

    assert cli.main(["wheels", "list", "--config", str(proj)]) == 0
    assert "cryptography 44.0.0" in capsys.readouterr().out

    assert cli.main(["wheels", "check", "--config", str(proj)]) == 0
    assert "ready:" in capsys.readouterr().out

    assert cli.main(["wheels", "remove", "cryptography", "--config", str(proj)]) == 0
    assert load_config(proj).wheels == []
    assert list_wheels(load_config(proj)) == []


def test_add_wheel_resolves_package_requirement_via_pip_android_platform_tags(
    tmp_path: Path,
) -> None:
    proj = _create_app_project(tmp_path / "app")
    captured_commands: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        captured_commands.append(list(cmd))
        dest_idx = cmd.index("--dest") + 1
        dest_dir = Path(cmd[dest_idx])
        pydantic_ext = "pydantic_core/_pydantic_core.cpython-314-aarch64-linux-android.so"
        _write_wheel(
            dest_dir,
            "pydantic_core-2.27.0-cp314-cp314-android_24_arm64_v8a.whl",
            {
                "pydantic_core/__init__.py": b"",
                pydantic_ext: _make_minimal_elf64(183, 0x4000),
            },
        )
        return type("Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    with patch("pymobile.compiler.wheels.subprocess.run", side_effect=fake_run):
        added = add_wheel(proj, "pydantic-core")

    assert len(added) == 1
    assert added[0].name == "pydantic_core"
    assert "--only-binary=:all:" in captured_commands[0]
    assert "android_24_arm64_v8a" in captured_commands[0]
    assert "pydantic-core" in load_config(proj).wheels
    results = check_wheels(load_config(proj))
    assert len(results) == 1 and results[0].compatible is True
    removed = remove_wheel(proj, "pydantic-core")
    assert "pydantic-core" in removed
    assert any(item.endswith(".whl") for item in removed)


def test_prepare_wheels_maps_extensions_and_support_libs_for_all_five_packages(
    tmp_path: Path,
) -> None:
    proj = _create_app_project(tmp_path / "app")
    wheelhouse = tmp_path / "wheelhouse"
    numpy_ext = "numpy/_core/_multiarray_umath.cpython-314-aarch64-linux-android.so"
    pydantic_ext = "pydantic_core/_pydantic_core.cpython-314-aarch64-linux-android.so"
    wheels = [
        _write_wheel(
            wheelhouse,
            "numpy-2.2.0-cp314-cp314-android_24_arm64_v8a.whl",
            {
                "numpy/__init__.py": b"__version__ = '2.2.0'\n",
                numpy_ext: _make_minimal_elf64(183, 0x4000),
                "numpy.libs/libopenblas.so": _make_minimal_elf64(183, 0x4000),
            },
        ),
        _write_wheel(
            wheelhouse,
            "pillow-11.0.0-cp314-cp314-android_24_arm64_v8a.whl",
            {
                "PIL/__init__.py": b"",
                "PIL/_imaging.cpython-314-aarch64-linux-android.so": _make_minimal_elf64(
                    183, 0x4000
                ),
            },
        ),
        _write_wheel(
            wheelhouse,
            "cryptography-44.0.0-cp311-abi3-android_24_arm64_v8a.whl",
            {
                "cryptography/__init__.py": b"",
                "cryptography/hazmat/bindings/_rust.abi3.so": _make_minimal_elf64(183, 0x4000),
            },
        ),
        _write_wheel(
            wheelhouse,
            "orjson-3.10.0-cp311-abi3-android_24_arm64_v8a.whl",
            {
                "orjson/__init__.py": b"",
                "orjson/orjson.abi3.so": _make_minimal_elf64(183, 0x4000),
            },
        ),
        _write_wheel(
            wheelhouse,
            "pydantic_core-2.27.0-cp314-cp314-android_24_arm64_v8a.whl",
            {
                "pydantic_core/__init__.py": b"",
                pydantic_ext: _make_minimal_elf64(183, 0x4000),
            },
        ),
    ]
    for whl in wheels:
        add_wheel(proj, str(whl))

    config = load_config(proj)
    prepared = prepare_wheels(config, tmp_path / "work")
    arm_libs = prepared.native_libs["arm64-v8a"]
    assert "libopenblas.so" in arm_libs
    assert mangle_extension_filename("numpy._core._multiarray_umath") in arm_libs
    assert mangle_extension_filename("PIL._imaging") in arm_libs
    assert mangle_extension_filename("cryptography.hazmat.bindings._rust") in arm_libs
    assert mangle_extension_filename("orjson.orjson") in arm_libs
    assert mangle_extension_filename("pydantic_core._pydantic_core") in arm_libs

    manifest = json.loads(prepared.extra_assets[f"assets/app/{MANIFEST_FILENAME}"].decode("utf-8"))
    assert manifest["extensions"]["numpy._core._multiarray_umath"].startswith("libpyext__")
    assert "assets/python/lib/python3.14/sitecustomize.py" in prepared.extra_assets


def test_numpy_app_packages_wheel_and_loads_extension_from_native_lib_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = _create_app_project(tmp_path / "numpy_app")
    numpy_ext = "numpy/_core/_multiarray_umath.cpython-314-aarch64-linux-android.so"
    numpy_whl = _write_wheel(
        tmp_path / "whl",
        "numpy-2.2.0-cp314-cp314-android_24_arm64_v8a.whl",
        {
            "numpy/__init__.py": (
                b"from numpy._core import _multiarray_umath\ndef sum_list(xs): return sum(xs)\n"
            ),
            "numpy/_core/__init__.py": b"",
            numpy_ext: _make_minimal_elf64(183, 0x4000),
        },
    )
    add_wheel(proj, str(numpy_whl))

    result = BuildPipeline(load_config(proj), use_cache=False).run()
    assert result.apk.is_file()

    extracted = tmp_path / "device_fs"
    with zipfile.ZipFile(result.apk) as apk:
        names = set(apk.namelist())
        mangled = mangle_extension_filename("numpy._core._multiarray_umath")
        assert f"lib/arm64-v8a/{mangled}" in names
        assert f"assets/app/{MANIFEST_FILENAME}" in names
        assert "assets/app/numpy/__init__.py" in names
        apk.extractall(extracted)

    app_dir = extracted / "assets" / "app"
    lib_dir = extracted / "lib" / "arm64-v8a"
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    finder = install_wheel_loader(
        manifest_path=app_dir / MANIFEST_FILENAME,
        lib_dir=lib_dir,
    )
    assert isinstance(finder, NativeWheelFinder)
    spec = finder.find_spec("numpy._core._multiarray_umath", None)
    assert spec is not None
    assert isinstance(spec.loader, importlib.machinery.ExtensionFileLoader)
    assert Path(spec.origin or "").resolve() == (lib_dir / mangled).resolve()
