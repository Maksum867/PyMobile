"""CLI commands for Android native wheels (``pymobile wheels``)."""

from __future__ import annotations

import argparse

from . import cli
from .compiler.wheels import (
    SUPPORTED_NATIVE_PACKAGES,
    add_wheel,
    check_wheels,
    list_wheels,
    remove_wheel,
)

__all__ = ["cmd_wheels_add", "cmd_wheels_check", "cmd_wheels_list", "cmd_wheels_remove"]


def cmd_wheels_add(args: argparse.Namespace) -> int:
    """Add native/universal Android wheels to the project and ``pymobile.toml``."""
    config = cli._load(args)
    abis = [args.abi] if getattr(args, "abi", None) else list(config.abis)
    find_links = list(getattr(args, "find_links", None) or ())
    index_url = getattr(args, "index_url", None)
    no_deps = bool(getattr(args, "no_deps", False))

    total = 0
    for target in args.wheels:
        added = add_wheel(
            config,
            target,
            abis=abis,
            index_url=index_url,
            find_links=find_links,
            no_deps=no_deps,
        )
        for info in added:
            total += 1
            kind = "native" if info.is_native else "pure-Python"
            cli._out.ok(
                f"added {info.name} {info.version} ({kind}, {', '.join(info.abis)}) "
                f"-> {info.path.relative_to(config.root)}"
            )
            for issue in info.alignment_issues:
                cli._out.warn(f"{info.path.name}: {issue}")
    if total == 0:
        cli._out.warn("no wheels added")
    return 0


def cmd_wheels_list(args: argparse.Namespace) -> int:
    """List wheels configured in the project and supported flagship native packages."""
    config = cli._load(args)
    installed = list_wheels(config)
    if not installed and not config.wheels:
        cli._out.info("no wheels configured in pymobile.toml")
        cli._out.info(
            "supported native packages: "
            + ", ".join(spec.name for spec in SUPPORTED_NATIVE_PACKAGES.values())
        )
        return 0
    for entry in config.wheels:
        cli._out.field("configured", entry)
    for info in installed:
        so_note = f"{len(info.so_entries)} .so" if info.so_entries else "pure-Python"
        cli._out.ok(f"{info.name} {info.version} [{', '.join(info.abis)}] ({so_note})")
        for issue in info.alignment_issues:
            cli._out.warn(f"  {issue}")
    return 0


def cmd_wheels_check(args: argparse.Namespace) -> int:
    """Validate configured native wheels against target ABIs and 16 KB alignment."""
    config = cli._load(args)
    if not config.wheels:
        cli._out.info("no wheels configured")
        return 0
    results = check_wheels(config)
    for result in results:
        if result.compatible:
            cli._out.ok(f"{result.entry}: {result.detail}")
        else:
            cli._out.error(f"{result.entry}: {result.detail}")
        for warning in result.warnings:
            cli._out.warn(f"  {warning}")
    if any(not item.compatible for item in results):
        return 1
    return 0


def cmd_wheels_remove(args: argparse.Namespace) -> int:
    """Remove a wheel entry from ``pymobile.toml`` and project ``wheels/``."""
    config = cli._load(args)
    removed = remove_wheel(config, args.target)
    if not removed:
        cli._out.warn(f"no matching wheel found for {args.target!r}")
        return 1
    for item in removed:
        cli._out.ok(f"removed {item}")
    return 0
