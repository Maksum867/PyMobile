"""CLI subcommands for ``pymobile registry``."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import cli
from .compiler.package_registry import (
    MINIMUM_KPI_PACKAGES,
    VERIFIED_PACKAGES,
    check_project_packages,
    generate_device_smoke_script,
    list_packages,
)

__all__ = ["cmd_registry_check", "cmd_registry_list", "cmd_registry_smoke"]


def cmd_registry_list(args: argparse.Namespace) -> int:
    """List verified pure-Python and native-wheel packages."""
    items = list_packages(
        kind=getattr(args, "kind", None),
        category=getattr(args, "category", None),
    )
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "total": len(VERIFIED_PACKAGES),
                    "kpi_target": MINIMUM_KPI_PACKAGES,
                    "packages": [item.to_dict() for item in items],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    cli._out.info(
        f"{len(items)} verified packages shown "
        f"(catalog total: {len(VERIFIED_PACKAGES)} / KPI target: {MINIMUM_KPI_PACKAGES})"
    )
    for item in items:
        cli._out.field(item.name, f"{item.kind} · {item.category} · {item.status}")
    return 0


def cmd_registry_check(args: argparse.Namespace) -> int:
    """Check pymobile.toml dependencies and wheels against the verified registry."""
    config = cli._load(args)
    report = check_project_packages(config)
    if getattr(args, "json", False):
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        return 0 if report.unknown_count == 0 else 1
    if not report.items:
        cli._out.info(
            f"no dependencies or wheels declared (registry has {report.registry_total} packages)"
        )
        return 0
    for item in report.items:
        if item.verified:
            cli._out.ok(f"{item.requirement}: {item.kind} ({item.status})")
        else:
            cli._out.warn(f"{item.requirement}: {item.notes}")
    cli._out.info(
        f"{report.verified_count}/{len(report.items)} verified "
        f"(registry total: {report.registry_total})"
    )
    return 0


def cmd_registry_smoke(args: argparse.Namespace) -> int:
    """Generate a device smoke-test script for registered packages."""
    packages = getattr(args, "packages", None) or None
    script = generate_device_smoke_script(packages)
    output = getattr(args, "output", None)
    if output:
        dest = Path(output).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(script, encoding="utf-8")
        cli._out.ok(f"wrote device smoke script to {dest}")
        return 0
    print(script)
    return 0
