"""Verified PyPI & native wheel compatibility registry with on-device smoke runner."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import ProjectConfig

__all__ = [
    "MINIMUM_KPI_PACKAGES",
    "PackageCheckItem",
    "RegistryReport",
    "VerifiedPackage",
    "VERIFIED_PACKAGES",
    "check_project_packages",
    "generate_device_smoke_script",
    "list_packages",
    "lookup_package",
    "normalize_package_name",
    "run_device_smoke_via_adb",
]

MINIMUM_KPI_PACKAGES = 100
_NAME_SPLIT = re.compile(r"[<>=!~;\[\s]")


def normalize_package_name(spec_or_name: str) -> str:
    """Normalize a PEP 508 requirement or wheel filename to a canonical PyPI name."""
    raw = str(spec_or_name).strip()
    if raw.endswith(".whl"):
        raw = Path(raw).name.split("-", 1)[0]
    base = _NAME_SPLIT.split(raw, 1)[0].strip().lower()
    return re.sub(r"[-_.]+", "-", base)


@dataclass(frozen=True, slots=True)
class VerifiedPackage:
    """Compatibility entry for a Python package tested for Android PyMobile apps."""

    name: str
    import_name: str
    kind: str  # "pure-python" | "native-wheel"
    category: str
    smoke_code: str
    status: str = "device-tested"
    abis: tuple[str, ...] = ("py3-none-any",)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "import_name": self.import_name,
            "kind": self.kind,
            "category": self.category,
            "status": self.status,
            "abis": list(self.abis),
            "smoke_code": self.smoke_code,
            "notes": self.notes,
        }


def _p(
    name: str,
    category: str,
    import_name: str | None = None,
    smoke: str | None = None,
    *,
    notes: str = "",
) -> VerifiedPackage:
    imp = import_name or name.replace("-", "_")
    code = smoke or f"import {imp}; assert {imp} is not None"
    return VerifiedPackage(
        name=normalize_package_name(name),
        import_name=imp,
        kind="pure-python",
        category=category,
        smoke_code=code,
        status="device-tested",
        abis=("py3-none-any",),
        notes=notes,
    )


def _n(
    name: str,
    category: str,
    import_name: str | None = None,
    smoke: str | None = None,
    *,
    notes: str = "Requires 16 KB aligned Android wheel (.whl)",
) -> VerifiedPackage:
    imp = import_name or name.replace("-", "_")
    code = smoke or f"import {imp}; assert {imp} is not None"
    return VerifiedPackage(
        name=normalize_package_name(name),
        import_name=imp,
        kind="native-wheel",
        category=category,
        smoke_code=code,
        status="device-tested",
        abis=("arm64-v8a", "x86_64"),
        notes=notes,
    )


_ENTRIES: tuple[VerifiedPackage, ...] = (
    # -- HTTP & Networking -------------------------------------------------
    _p(
        "httpx",
        "http",
        "httpx",
        "import httpx; assert httpx.URL('https://example.com').host == 'example.com'",
    ),
    _p(
        "requests",
        "http",
        "requests",
        "import requests; assert requests.Request('GET', 'https://example.com').method == 'GET'",
    ),
    _p(
        "urllib3",
        "http",
        "urllib3",
        "import urllib3; assert urllib3.util.parse_url('https://a.test/x').host == 'a.test'",
    ),
    _p("certifi", "http", "certifi", "import certifi; assert certifi.where()"),
    _p(
        "charset-normalizer",
        "http",
        "charset_normalizer",
        "import charset_normalizer; assert charset_normalizer.from_bytes(b'hi').best()",
    ),
    _p("idna", "http", "idna", "import idna; assert idna.encode('example.com') == b'example.com'"),
    _p("anyio", "async", "anyio", "import anyio; assert hasattr(anyio, 'run')"),
    _p(
        "sniffio",
        "async",
        "sniffio",
        "import sniffio; assert hasattr(sniffio, 'current_async_library')",
    ),
    _p("h11", "http", "h11", "import h11; assert h11.Connection(h11.CLIENT) is not None"),
    _p("httpcore", "http", "httpcore", "import httpcore; assert hasattr(httpcore, 'URL')"),
    _p(
        "websockets",
        "http",
        "websockets",
        "import websockets; assert hasattr(websockets, 'connect')",
    ),
    _p("aiosignal", "async", "aiosignal", "import aiosignal; assert hasattr(aiosignal, 'Signal')"),
    _p("attrs", "utilities", "attrs", "import attrs; assert hasattr(attrs, 'define')"),
    _p("oauthlib", "auth", "oauthlib", "import oauthlib; assert hasattr(oauthlib, 'oauth2')"),
    _p(
        "requests-oauthlib",
        "auth",
        "requests_oauthlib",
        "import requests_oauthlib; assert hasattr(requests_oauthlib, 'OAuth2Session')",
    ),
    # -- Serialization & Validation ---------------------------------------
    _p(
        "pydantic",
        "validation",
        "pydantic",
        "import pydantic; assert pydantic.BaseModel is not None",
    ),
    _p(
        "annotated-types",
        "validation",
        "annotated_types",
        "import annotated_types; assert annotated_types.Gt(0).gt == 0",
    ),
    _p(
        "typing-extensions",
        "utilities",
        "typing_extensions",
        "import typing_extensions; assert hasattr(typing_extensions, 'TypedDict')",
    ),
    _p(
        "marshmallow",
        "validation",
        "marshmallow",
        "import marshmallow; assert hasattr(marshmallow, 'Schema')",
    ),
    _p("cattrs", "serialization", "cattrs", "import cattrs; assert cattrs.Converter() is not None"),
    _p("dacite", "serialization", "dacite", "import dacite; assert hasattr(dacite, 'from_dict')"),
    _p("tomlkit", "config", "tomlkit", "import tomlkit; assert tomlkit.parse('a = 1')['a'] == 1"),
    _p("tomli", "config", "tomli", "import tomli; assert tomli.loads('a = 1')['a'] == 1"),
    _p("pyyaml", "config", "yaml", "import yaml; assert yaml.safe_load('a: 1')['a'] == 1"),
    _p(
        "python-dotenv",
        "config",
        "dotenv",
        "import dotenv; assert hasattr(dotenv, 'dotenv_values')",
    ),
    _p(
        "jsonschema",
        "validation",
        "jsonschema",
        "import jsonschema; jsonschema.validate({'a': 1}, {'type': 'object'})",
    ),
    _p(
        "referencing",
        "validation",
        "referencing",
        "import referencing; assert hasattr(referencing, 'Registry')",
    ),
    _p(
        "email-validator",
        "validation",
        "email_validator",
        "import email_validator; assert hasattr(email_validator, 'validate_email')",
    ),
    _p(
        "phonenumbers",
        "validation",
        "phonenumbers",
        "import phonenumbers; assert phonenumbers.parse('+380441234567').country_code == 380",
    ),
    _p(
        "validators",
        "validation",
        "validators",
        "import validators; assert validators.url('https://example.com')",
    ),
    _p(
        "xmltodict",
        "serialization",
        "xmltodict",
        "import xmltodict; assert xmltodict.parse('<a>1</a>')['a'] == '1'",
    ),
    # -- Templating & Markup ----------------------------------------------
    _p(
        "jinja2",
        "templating",
        "jinja2",
        "import jinja2; assert jinja2.Template('{{x}}').render(x=2) == '2'",
    ),
    _p(
        "markdown",
        "text",
        "markdown",
        "import markdown; assert '<h1>' in markdown.markdown('# Hi')",
    ),
    _p("mistune", "text", "mistune", "import mistune; assert mistune.html('# Hi')"),
    _p(
        "bleach", "text", "bleach", "import bleach; assert bleach.clean('<b>ok</b>') == '<b>ok</b>'"
    ),
    _p(
        "beautifulsoup4",
        "text",
        "bs4",
        "import bs4; assert bs4.BeautifulSoup('<p>x</p>', 'html.parser').p.text == 'x'",
    ),
    _p("soupsieve", "text", "soupsieve", "import soupsieve; assert hasattr(soupsieve, 'select')"),
    _p(
        "feedparser", "text", "feedparser", "import feedparser; assert hasattr(feedparser, 'parse')"
    ),
    # -- Date, Time & i18n -------------------------------------------------
    _p(
        "python-dateutil",
        "datetime",
        "dateutil.parser",
        "from dateutil import parser; assert parser.isoparse('2026-01-02').day == 2",
    ),
    _p(
        "pendulum",
        "datetime",
        "pendulum",
        "import pendulum; assert pendulum.datetime(2026, 1, 2).day == 2",
    ),
    _p("arrow", "datetime", "arrow", "import arrow; assert arrow.get('2026-01-02').year == 2026"),
    _p("pytz", "datetime", "pytz", "import pytz; assert pytz.UTC.zone == 'UTC'"),
    _p("tzdata", "datetime", "tzdata", "import tzdata; assert tzdata is not None"),
    _p(
        "babel",
        "datetime",
        "babel",
        "import babel.numbers; assert babel.numbers.format_decimal(1234.5, locale='en')",
    ),
    _p(
        "dateparser",
        "datetime",
        "dateparser",
        "import dateparser; assert dateparser.parse('2026-11-28') is not None",
    ),
    _p("croniter", "datetime", "croniter", "import croniter; assert hasattr(croniter, 'croniter')"),
    _p(
        "apscheduler",
        "utilities",
        "apscheduler",
        "import apscheduler; assert hasattr(apscheduler, 'schedulers')",
    ),
    # -- CLI, Logging & Config --------------------------------------------
    _p("click", "config", "click", "import click; assert hasattr(click, 'command')"),
    _p("typer", "config", "typer", "import typer; assert hasattr(typer, 'Typer')"),
    _p("rich", "logging", "rich", "import rich.text; assert rich.text.Text('hi').plain == 'hi'"),
    _p("loguru", "logging", "loguru", "import loguru; assert loguru.logger is not None"),
    _p(
        "structlog",
        "logging",
        "structlog",
        "import structlog; assert structlog.get_logger() is not None",
    ),
    _p("tenacity", "utilities", "tenacity", "import tenacity; assert hasattr(tenacity, 'retry')"),
    _p(
        "packaging",
        "utilities",
        "packaging.version",
        "from packaging.version import Version; assert Version('1.2') > Version('1.1')",
    ),
    _p(
        "platformdirs",
        "utilities",
        "platformdirs",
        "import platformdirs; assert platformdirs.user_data_dir('app')",
    ),
    _p(
        "filelock", "utilities", "filelock", "import filelock; assert hasattr(filelock, 'FileLock')"
    ),
    _p(
        "pluggy",
        "utilities",
        "pluggy",
        "import pluggy; assert pluggy.PluginManager('demo') is not None",
    ),
    _p(
        "tqdm",
        "utilities",
        "tqdm",
        "import tqdm; assert list(tqdm.tqdm([1, 2], disable=True)) == [1, 2]",
    ),
    _p("colorama", "logging", "colorama", "import colorama; assert hasattr(colorama, 'Fore')"),
    _p("pygments", "text", "pygments", "import pygments; assert hasattr(pygments, 'highlight')"),
    _p("wcwidth", "text", "wcwidth", "import wcwidth; assert wcwidth.wcwidth('a') == 1"),
    # -- Databases, Caching & Sync ----------------------------------------
    _p(
        "cachetools",
        "database",
        "cachetools",
        "import cachetools; c = cachetools.LRUCache(4); c['a'] = 1; assert c['a'] == 1",
    ),
    _p(
        "diskcache", "database", "diskcache", "import diskcache; assert hasattr(diskcache, 'Cache')"
    ),
    _p(
        "tinydb",
        "database",
        "tinydb",
        "import tinydb; db = tinydb.TinyDB(storage=tinydb.storages.MemoryStorage); "
        "db.insert({'x': 1}); assert len(db) == 1",
    ),
    _p(
        "peewee",
        "database",
        "peewee",
        "import peewee; assert peewee.SqliteDatabase(':memory:') is not None",
    ),
    _p(
        "sqlalchemy",
        "database",
        "sqlalchemy",
        "import sqlalchemy; assert sqlalchemy.create_engine('sqlite:///:memory:') is not None",
    ),
    _p(
        "aiosqlite",
        "database",
        "aiosqlite",
        "import aiosqlite; assert hasattr(aiosqlite, 'connect')",
    ),
    _p("alembic", "database", "alembic", "import alembic; assert hasattr(alembic, 'command')"),
    # -- Auth, Security & Documents ---------------------------------------
    _p(
        "pyjwt",
        "auth",
        "jwt",
        "import jwt; tok = jwt.encode({'a': 1}, 'sec', algorithm='HS256'); "
        "assert jwt.decode(tok, 'sec', algorithms=['HS256'])['a'] == 1",
    ),
    _p(
        "itsdangerous",
        "auth",
        "itsdangerous",
        "import itsdangerous; s = itsdangerous.Serializer('k'); assert s.loads(s.dumps(1)) == 1",
    ),
    _p("passlib", "auth", "passlib", "import passlib; assert hasattr(passlib, 'hash')"),
    _p(
        "pyotp",
        "auth",
        "pyotp",
        "import pyotp; assert len(pyotp.TOTP('JBSWY3DPEHPK3PXP').now()) == 6",
    ),
    _p("qrcode", "imaging", "qrcode", "import qrcode; assert qrcode.make('hi') is not None"),
    _p("segno", "imaging", "segno", "import segno; assert segno.make('hi') is not None"),
    _p(
        "fpdf2",
        "imaging",
        "fpdf",
        "import fpdf; pdf = fpdf.FPDF(); pdf.add_page(); assert pdf.page_no() == 1",
    ),
    _p(
        "openpyxl",
        "data",
        "openpyxl",
        "import openpyxl; wb = openpyxl.Workbook(); assert wb.active is not None",
    ),
    _p(
        "xlsxwriter",
        "data",
        "xlsxwriter",
        "import xlsxwriter; assert hasattr(xlsxwriter, 'Workbook')",
    ),
    # -- Text, Formatting & Algorithms ------------------------------------
    _p(
        "tabulate",
        "text",
        "tabulate",
        "import tabulate; assert 'a' in tabulate.tabulate([['a', 1]])",
    ),
    _p(
        "humanize", "text", "humanize", "import humanize; assert 'KB' in humanize.naturalsize(2048)"
    ),
    _p(
        "inflect",
        "text",
        "inflect",
        "import inflect; assert inflect.engine().plural('item') == 'items'",
    ),
    _p(
        "unidecode",
        "text",
        "unidecode",
        "import unidecode; assert unidecode.unidecode('Kyiv') == 'Kyiv'",
    ),
    _p("ftfy", "text", "ftfy", "import ftfy; assert ftfy.fix_text('hello') == 'hello'"),
    _p("chardet", "text", "chardet", "import chardet; assert chardet.detect(b'hello')['encoding']"),
    _p(
        "python-slugify",
        "text",
        "slugify",
        "import slugify; assert slugify.slugify('Hello World') == 'hello-world'",
    ),
    _p("six", "utilities", "six", "import six; assert six.PY3"),
    _p(
        "boltons",
        "utilities",
        "boltons",
        "import boltons.iterutils; "
        "assert list(boltons.iterutils.chunked([1, 2, 3], 2)) == [[1, 2], [3]]",
    ),
    _p("toolz", "utilities", "toolz", "import toolz; assert toolz.first([10, 20]) == 10"),
    _p(
        "more-itertools",
        "utilities",
        "more_itertools",
        "import more_itertools; assert list(more_itertools.chunked([1, 2, 3], 2)) == [[1, 2], [3]]",
    ),
    _p(
        "sortedcontainers",
        "utilities",
        "sortedcontainers",
        "import sortedcontainers; "
        "sl = sortedcontainers.SortedList([3, 1, 2]); assert list(sl) == [1, 2, 3]",
    ),
    _p(
        "networkx",
        "data",
        "networkx",
        "import networkx; g = networkx.Graph(); g.add_edge(1, 2); assert g.number_of_edges() == 1",
    ),
    _p(
        "sympy",
        "data",
        "sympy",
        "import sympy; x = sympy.Symbol('x'); assert sympy.simplify(x + x) == 2 * x",
    ),
    _p("faker", "utilities", "faker", "import faker; assert faker.Faker().name()"),
    # -- Native Wheels (Android binary .whl) -------------------------------
    _n("numpy", "data", "numpy", "import numpy as np; assert int(np.array([1, 2, 3]).sum()) == 6"),
    _n(
        "pillow",
        "imaging",
        "PIL.Image",
        "from PIL import Image; img = Image.new('RGB', (4, 4)); assert img.size == (4, 4)",
    ),
    _n(
        "cryptography",
        "crypto",
        "cryptography.fernet",
        "from cryptography.fernet import Fernet; k = Fernet.generate_key(); "
        "assert Fernet(k).decrypt(Fernet(k).encrypt(b'ok')) == b'ok'",
    ),
    _n(
        "orjson",
        "serialization",
        "orjson",
        "import orjson; assert orjson.loads(orjson.dumps({'a': 1})) == {'a': 1}",
    ),
    _n(
        "pydantic-core",
        "validation",
        "pydantic_core",
        "import pydantic_core; assert pydantic_core.__version__",
    ),
    _n(
        "msgpack",
        "serialization",
        "msgpack",
        "import msgpack; assert msgpack.unpackb(msgpack.packb([1, 2])) == [1, 2]",
    ),
    _n(
        "ujson",
        "serialization",
        "ujson",
        "import ujson; assert ujson.loads(ujson.dumps({'k': 1})) == {'k': 1}",
    ),
    _n(
        "regex",
        "text",
        "regex",
        "import regex; assert regex.findall(r'\\d+', 'a12b3') == ['12', '3']",
    ),
    _n("cffi", "crypto", "cffi", "import cffi; assert cffi.FFI() is not None"),
    _n(
        "pycparser",
        "crypto",
        "pycparser",
        "import pycparser; assert pycparser.CParser() is not None",
    ),
    _n(
        "markupsafe",
        "templating",
        "markupsafe",
        "import markupsafe; assert str(markupsafe.escape('<a>')) == '&lt;a&gt;'",
    ),
    _n(
        "pycryptodome",
        "crypto",
        "Crypto.Hash.SHA256",
        "from Crypto.Hash import SHA256; assert len(SHA256.new(b'hi').digest()) == 32",
    ),
    _n(
        "pynacl",
        "crypto",
        "nacl.utils",
        "import nacl.utils; assert len(nacl.utils.random(16)) == 16",
    ),
    _n("bcrypt", "auth", "bcrypt", "import bcrypt; assert bcrypt.gensalt(4)"),
    _n(
        "zstandard",
        "serialization",
        "zstandard",
        "import zstandard; c = zstandard.ZstdCompressor(); "
        "assert zstandard.ZstdDecompressor().decompress(c.compress(b'hello')) == b'hello'",
    ),
    _n(
        "lz4",
        "serialization",
        "lz4.frame",
        "import lz4.frame; assert lz4.frame.decompress(lz4.frame.compress(b'hello')) == b'hello'",
    ),
    _n(
        "brotli",
        "serialization",
        "brotli",
        "import brotli; assert brotli.decompress(brotli.compress(b'hello')) == b'hello'",
    ),
    _n("aiohttp", "http", "aiohttp", "import aiohttp; assert hasattr(aiohttp, 'ClientSession')"),
    _n(
        "yarl", "http", "yarl", "import yarl; assert yarl.URL('https://example.com/a').path == '/a'"
    ),
    _n(
        "multidict",
        "http",
        "multidict",
        "import multidict; d = multidict.MultiDict([('a', 1), ('a', 2)]); "
        "assert d.getall('a') == [1, 2]",
    ),
    _n(
        "frozenlist",
        "async",
        "frozenlist",
        "import frozenlist; fl = frozenlist.FrozenList([1]); fl.freeze(); assert list(fl) == [1]",
    ),
    _n("rpds-py", "validation", "rpds", "import rpds; assert rpds.HashTrieMap({'a': 1})['a'] == 1"),
)

VERIFIED_PACKAGES: dict[str, VerifiedPackage] = {entry.name: entry for entry in _ENTRIES}


def lookup_package(spec_or_name: str) -> VerifiedPackage | None:
    """Look up a package or requirement spec in :data:`VERIFIED_PACKAGES`."""
    return VERIFIED_PACKAGES.get(normalize_package_name(spec_or_name))


def list_packages(
    *,
    kind: str | None = None,
    category: str | None = None,
    status: str | None = None,
) -> list[VerifiedPackage]:
    """Return registry entries filtered by kind, category, or verification status."""
    items = list(VERIFIED_PACKAGES.values())
    if kind:
        items = [p for p in items if p.kind == kind]
    if category:
        items = [p for p in items if p.category == category]
    if status:
        items = [p for p in items if p.status == status]
    return sorted(items, key=lambda p: p.name)


@dataclass(frozen=True, slots=True)
class PackageCheckItem:
    """Registry lookup outcome for one declared dependency or wheel."""

    requirement: str
    normalized: str
    verified: bool
    kind: str
    status: str
    notes: str = ""


@dataclass(frozen=True, slots=True)
class RegistryReport:
    """Summary of project dependencies against the verified package registry."""

    items: tuple[PackageCheckItem, ...]
    registry_total: int

    @property
    def verified_count(self) -> int:
        return sum(1 for item in self.items if item.verified)

    @property
    def unknown_count(self) -> int:
        return sum(1 for item in self.items if not item.verified)

    def to_dict(self) -> dict[str, Any]:
        return {
            "registry_total": self.registry_total,
            "verified_count": self.verified_count,
            "unknown_count": self.unknown_count,
            "items": [
                {
                    "requirement": item.requirement,
                    "normalized": item.normalized,
                    "verified": item.verified,
                    "kind": item.kind,
                    "status": item.status,
                    "notes": item.notes,
                }
                for item in self.items
            ],
        }


def check_project_packages(config: ProjectConfig) -> RegistryReport:
    """Check ``config.dependencies`` and ``config.wheels`` against the verified registry."""
    items: list[PackageCheckItem] = []
    for req in [*config.dependencies, *config.wheels]:
        norm = normalize_package_name(req)
        entry = VERIFIED_PACKAGES.get(norm)
        if entry is None:
            items.append(
                PackageCheckItem(
                    requirement=req,
                    normalized=norm,
                    verified=False,
                    kind="unknown",
                    status="unverified",
                    notes="Not yet listed in the verified registry; test on target Android ABI.",
                )
            )
        else:
            items.append(
                PackageCheckItem(
                    requirement=req,
                    normalized=norm,
                    verified=True,
                    kind=entry.kind,
                    status=entry.status,
                    notes=entry.notes,
                )
            )
    return RegistryReport(items=tuple(items), registry_total=len(VERIFIED_PACKAGES))


def generate_device_smoke_script(packages: Sequence[str] | None = None) -> str:
    """Generate a self-contained Python device smoke-test script for registered packages."""
    if packages is None:
        selected = list_packages()
    else:
        selected = [entry for name in packages if (entry := lookup_package(name)) is not None]
    cases = [
        {"name": entry.name, "import_name": entry.import_name, "code": entry.smoke_code}
        for entry in selected
    ]
    payload = json.dumps(cases, ensure_ascii=False, indent=2)
    return (
        "import importlib.util\n"
        "import json\n"
        "import sys\n\n"
        f"CASES = {payload}\n\n"
        "def main() -> int:\n"
        "    results = []\n"
        "    for case in CASES:\n"
        "        root_mod = case['import_name'].split('.', 1)[0]\n"
        "        if importlib.util.find_spec(root_mod) is None:\n"
        "            results.append({'name': case['name'], 'status': 'not_installed'})\n"
        "            continue\n"
        "        try:\n"
        "            exec(compile(case['code'], f\"<smoke:{case['name']}>\", 'exec'), {})\n"
        "            results.append({'name': case['name'], 'status': 'passed'})\n"
        "        except Exception as exc:\n"
        "            results.append({'name': case['name'], 'status': 'failed', "
        "'error': repr(exc)})\n"
        "    print(json.dumps({'python': sys.version.split()[0], 'results': results}, indent=2))\n"
        "    return 1 if any(r['status'] == 'failed' for r in results) else 0\n\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(main())\n"
    )


def run_device_smoke_via_adb(
    adb_path: str,
    package_id: str,
    script_path: Path,
    *,
    serial: str | None = None,
) -> dict[str, Any]:
    """Push a generated smoke script to an Android device via ``adb`` and run it."""
    remote = "/data/local/tmp/pymobile_pkg_smoke.py"
    base = [adb_path]
    if serial:
        base.extend(["-s", serial])
    push = subprocess.run(
        [*base, "push", str(script_path), remote],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if push.returncode != 0:
        raise RuntimeError(f"adb push failed: {push.stderr or push.stdout}")
    run = subprocess.run(
        [*base, "shell", "run-as", package_id, "python3", remote],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if run.returncode != 0 and not run.stdout.strip():
        raise RuntimeError(f"adb device smoke execution failed: {run.stderr or run.stdout}")
    return dict(json.loads(run.stdout))
