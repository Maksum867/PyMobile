"""CLI commands for native Android plugins (``pymobile plugin``)."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from . import cli
from .compiler.native_plugins import add_native_plugin, check_native_plugins

__all__ = ["cmd_plugin_add", "cmd_plugin_check", "cmd_plugin_list"]


def cmd_plugin_add(args: argparse.Namespace) -> int:
    """Scaffold a native plugin or register an existing plugin directory / ``.aar``."""
    config = cli._load(args)
    java_package = getattr(args, "package", None)
    target = add_native_plugin(config, args.target, java_package=java_package)
    try:
        shown = target.relative_to(config.root)
    except ValueError:
        shown = target
    cli._out.ok(f"native plugin ready -> {shown}")
    return 0


def cmd_plugin_list(args: argparse.Namespace) -> int:
    """List native plugins configured in ``pymobile.toml``."""
    config = cli._load(args)
    if not config.native_plugins:
        cli._out.info("no native plugins configured in pymobile.toml")
        return 0
    for entry in config.native_plugins:
        cli._out.field("plugin", entry)
    return 0


def cmd_plugin_check(args: argparse.Namespace) -> int:
    """Validate configured native plugins (manifests, AARs, .so alignment, Python wrappers)."""
    config = cli._load(args)
    if not config.native_plugins:
        cli._out.info("no native plugins configured")
        return 0
    with tempfile.TemporaryDirectory(prefix="pymobile-plugin-check-") as tmp:
        results = check_native_plugins(config, Path(tmp))
    for result in results:
        if result.ok:
            cli._out.ok(f"{result.entry}: {result.detail}")
        else:
            cli._out.error(f"{result.entry}: {result.detail}")
        for warning in result.warnings:
            cli._out.warn(f"  {warning}")
    if any(not item.ok for item in results):
        return 1
    return 0
