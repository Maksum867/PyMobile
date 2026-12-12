"""Developer tools: interactive widget inspector and on-device hot reload."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..log import get_logger

__all__ = [
    "HotReloadBundle",
    "HotReloadClient",
    "HotReloadServer",
    "adb_reverse_port",
    "find_inspected_node",
    "format_inspector_tree",
    "inspect_widget_tree",
]

_log = get_logger("devtools")


# ---------------------------------------------------------------------------
# Widget Inspector
# ---------------------------------------------------------------------------


def _normalize_tree_source(target: Any) -> dict[str, Any]:
    """Extract a plain serialised widget tree dictionary from App/Screen/Widget/dict."""
    if isinstance(target, dict):
        return target
    # App-like
    navigator = getattr(target, "navigator", None)
    if navigator is not None:
        current = getattr(navigator, "current", None)
        if current is not None and hasattr(current, "to_dict"):
            return dict(current.to_dict())
    bridge = getattr(target, "bridge", None)
    last_tree = getattr(bridge, "last_tree", None) if bridge is not None else None
    if isinstance(last_tree, dict):
        return dict(last_tree)
    if hasattr(target, "to_dict"):
        return dict(target.to_dict())
    raise TypeError(
        f"Cannot inspect {type(target).__name__}: expected App, Screen, Widget, or dict"
    )


def _measure_bounds(
    tree: dict[str, Any],
    *,
    width: int,
    height: int,
) -> dict[str, dict[str, int]]:
    """Compute approximate dp bounding boxes keyed by widget id."""
    bounds: dict[str, dict[str, int]] = {}
    root = tree.get("root") if isinstance(tree.get("root"), dict) else tree

    def _walk(node: dict[str, Any], x: int, y: int, avail_w: int) -> int:
        wid = str(node.get("id") or "")
        style = node.get("style") or {}
        props = node.get("props") or {}
        raw_pad = style.get("padding")
        pad = int(raw_pad or 0) if isinstance(raw_pad, (int, float)) else 0
        raw_w = style.get("width")
        w = int(raw_w) if isinstance(raw_w, (int, float)) else avail_w
        raw_h = style.get("height")
        explicit_h = int(raw_h) if isinstance(raw_h, (int, float)) else None
        children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        cursor_y = y + pad
        if node.get("type") == "Row" and children:
            col_w = max(1, (w - 2 * pad) // len(children))
            row_h = 0
            for idx, child in enumerate(children):
                ch = _walk(child, x + pad + idx * col_w, cursor_y, col_w)
                row_h = max(row_h, ch)
            total_h = explicit_h if explicit_h is not None else max(36, row_h + 2 * pad)
        elif children:
            raw_spacing = props.get("spacing")
            spacing = int(raw_spacing or 8) if isinstance(raw_spacing, (int, float)) else 8
            for idx, child in enumerate(children):
                ch = _walk(child, x + pad, cursor_y, max(1, w - 2 * pad))
                cursor_y += ch + (spacing if idx + 1 < len(children) else 0)
            content_h = cursor_y - y + pad
            total_h = explicit_h if explicit_h is not None else max(36, content_h)
        else:
            total_h = explicit_h if explicit_h is not None else 44
        if wid:
            bounds[wid] = {
                "x": x,
                "y": y,
                "width": w,
                "height": min(height, total_h),
            }
        return total_h

    if isinstance(root, dict):
        _walk(root, 0, 0, width)
    return bounds


def _build_inspector_node(
    node: dict[str, Any],
    *,
    bounds_map: dict[str, dict[str, int]],
    depth: int = 0,
    parent_wid: str | None = None,
) -> dict[str, Any]:
    wid = str(node.get("id") or "")
    # Strip frame generation prefix ("3:button-1" -> "button-1") for canonical display,
    # while keeping data_wid verbatim so browser inspector matches [data-wid].
    canonical_wid = wid.split(":", 1)[1] if ":" in wid and wid.split(":", 1)[0].isdigit() else wid
    props = dict(node.get("props") or {})
    style = dict(node.get("style") or {})
    bounds = bounds_map.get(wid) or bounds_map.get(canonical_wid) or {}
    children = [
        _build_inspector_node(
            child,
            bounds_map=bounds_map,
            depth=depth + 1,
            parent_wid=wid or canonical_wid,
        )
        for child in (node.get("children") or [])
        if isinstance(child, dict)
    ]
    return {
        "wid": wid,
        "canonical_wid": canonical_wid,
        "data_wid": wid,
        "type": str(node.get("type") or node.get("screen") or "Screen"),
        "screen": node.get("screen"),
        "parent_wid": parent_wid,
        "depth": depth,
        "props": props,
        "style": style,
        "bounds": bounds,
        "children": children,
    }


def inspect_widget_tree(
    target: Any,
    *,
    width: int = 360,
    height: int = 640,
) -> dict[str, Any]:
    """Return a structured inspector tree with ``data-wid``, props, style, and bounds."""
    raw = _normalize_tree_source(target)
    bounds_map = _measure_bounds(raw, width=width, height=height)
    maybe_root = raw.get("root")
    root_node: dict[str, Any] = maybe_root if isinstance(maybe_root, dict) else raw
    tree = _build_inspector_node(root_node, bounds_map=bounds_map)
    if raw.get("screen") and not tree.get("screen"):
        tree["screen"] = raw["screen"]
    return tree


def find_inspected_node(inspector_tree: dict[str, Any], wid: str) -> dict[str, Any] | None:
    """Locate a node in an inspector tree by exact ``wid`` or ``canonical_wid``."""
    target = wid.strip()
    if not target:
        return None
    if inspector_tree.get("wid") == target or inspector_tree.get("canonical_wid") == target:
        return inspector_tree
    for child in inspector_tree.get("children") or []:
        found = find_inspected_node(child, target)
        if found is not None:
            return found
    return None


def format_inspector_tree(inspector_tree: dict[str, Any], *, indent: int = 0) -> str:
    """Render an inspector tree as human-readable indented lines."""
    lines: list[str] = []

    def _visit(node: dict[str, Any], depth: int) -> None:
        pad = "  " * depth
        wtype = node.get("type", "Widget")
        wid = node.get("wid") or node.get("canonical_wid") or ""
        bounds = node.get("bounds") or {}
        b_str = (
            f" [{bounds['x']},{bounds['y']} {bounds['width']}x{bounds['height']}]" if bounds else ""
        )
        props = node.get("props") or {}
        summary = ""
        for key in ("text", "title", "label", "placeholder"):
            if key in props and props[key] not in (None, ""):
                summary = f" {key}={props[key]!r}"
                break
        id_str = f" #{wid}" if wid else ""
        lines.append(f"{pad}{wtype}{id_str}{summary}{b_str}")
        for child in node.get("children") or []:
            _visit(child, depth + 1)

    _visit(inspector_tree, indent)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# On-Device Hot Reload
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HotReloadBundle:
    """Delta bundle of modified Python sources pushed to a running app."""

    version: int
    changed_files: dict[str, str] = field(default_factory=dict)
    deleted_files: tuple[str, ...] = ()
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "changed_files": dict(self.changed_files),
            "deleted_files": list(self.deleted_files),
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> HotReloadBundle:
        return cls(
            version=int(raw.get("version") or 0),
            changed_files={str(k): str(v) for k, v in (raw.get("changed_files") or {}).items()},
            deleted_files=tuple(str(p) for p in (raw.get("deleted_files") or ())),
            timestamp=float(raw.get("timestamp") or time.time()),
        )


def adb_reverse_port(
    adb_path: str,
    port: int,
    *,
    serial: str | None = None,
) -> bool:
    """Forward ``tcp:<port>`` on the Android device back to the host via ``adb reverse``."""
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(["reverse", f"tcp:{int(port)}", f"tcp:{int(port)}"])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
        return proc.returncode == 0
    except OSError:
        return False


class HotReloadServer:
    """Host-side HTTP delta server watching Python sources and serving updates to a device."""

    def __init__(
        self,
        source_dir: str | Path,
        *,
        host: str = "127.0.0.1",
        port: int = 8766,
        package: str = "org.pymobile.app",
        extensions: tuple[str, ...] = (".py",),
    ) -> None:
        self.source_dir = Path(source_dir).resolve()
        self.host = host
        self.port = int(port)
        self.package = package
        self.extensions = tuple(extensions)
        self._lock = threading.Lock()
        self._version = 0
        self._hashes: dict[str, str] = {}
        self._history: list[HotReloadBundle] = []
        self._latest_inspector: dict[str, Any] | None = None
        self._server: ThreadingHTTPServer | None = None
        self._watcher: Any = None
        self._poll_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._snapshot_initial()

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    @property
    def latest_inspector(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._latest_inspector) if self._latest_inspector is not None else None

    def _collect_sources(self) -> dict[str, str]:
        files: dict[str, str] = {}
        if not self.source_dir.is_dir():
            return files
        for path in sorted(self.source_dir.rglob("*")):
            if not path.is_file() or path.suffix not in self.extensions:
                continue
            rel = path.relative_to(self.source_dir).as_posix()
            if "/__pycache__/" in f"/{rel}" or rel.startswith("."):
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except OSError:
                continue
            files[rel] = content
        return files

    def _snapshot_initial(self) -> None:
        files = self._collect_sources()
        with self._lock:
            self._hashes = {
                rel: hashlib.sha256(text.encode("utf-8")).hexdigest() for rel, text in files.items()
            }

    def scan_once(self) -> HotReloadBundle | None:
        """Scan ``source_dir`` for changed or deleted files and publish a bundle if any."""
        files = self._collect_sources()
        with self._lock:
            new_hashes = {
                rel: hashlib.sha256(text.encode("utf-8")).hexdigest() for rel, text in files.items()
            }
            changed = {
                rel: files[rel]
                for rel, digest in new_hashes.items()
                if self._hashes.get(rel) != digest
            }
            deleted = tuple(sorted(set(self._hashes) - set(new_hashes)))
            if not changed and not deleted:
                return None
            self._hashes = new_hashes
            self._version += 1
            bundle = HotReloadBundle(
                version=self._version,
                changed_files=changed,
                deleted_files=deleted,
            )
            self._history.append(bundle)
            return bundle

    def bundle_since(self, since_version: int) -> HotReloadBundle:
        """Return a merged delta bundle from ``since_version`` up to the latest version."""
        with self._lock:
            if since_version <= 0:
                files = self._collect_sources()
                return HotReloadBundle(
                    version=self._version,
                    changed_files=files,
                    deleted_files=(),
                )
            merged_changed: dict[str, str] = {}
            merged_deleted: set[str] = set()
            for bundle in self._history:
                if bundle.version > since_version:
                    for rel in bundle.deleted_files:
                        merged_changed.pop(rel, None)
                        merged_deleted.add(rel)
                    for rel, content in bundle.changed_files.items():
                        merged_deleted.discard(rel)
                        merged_changed[rel] = content
            return HotReloadBundle(
                version=self._version,
                changed_files=merged_changed,
                deleted_files=tuple(sorted(merged_deleted)),
            )

    def start(self, *, watch: bool = True, poll_interval: float = 0.4) -> int:
        """Start the HTTP server (and optional FileWatcher) in background threads."""
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                _log.debug(fmt, *args)

            def _send_json(self, code: int, payload: Any) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urlsplit(self.path)
                route = parsed.path.rstrip("/") or "/"
                query = parse_qs(parsed.query)
                if route == "/status":
                    self._send_json(
                        200,
                        {
                            "version": parent.version,
                            "package": parent.package,
                            "files": sorted(parent._hashes),
                        },
                    )
                    return
                if route == "/bundle":
                    since = int((query.get("since") or ["0"])[0] or "0")
                    bundle = parent.bundle_since(since)
                    self._send_json(200, bundle.to_dict())
                    return
                if route == "/inspector":
                    self._send_json(200, parent.latest_inspector or {})
                    return
                self._send_json(404, {"error": "not_found"})

            def do_POST(self) -> None:
                parsed = urlsplit(self.path)
                route = parsed.path.rstrip("/") or "/"
                if route == "/ack":
                    length = int(self.headers.get("Content-Length") or "0")
                    raw = self.rfile.read(min(length, 2 * 1024 * 1024)) if length > 0 else b"{}"
                    try:
                        data = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        data = {}
                    if isinstance(data, dict) and isinstance(data.get("inspector"), dict):
                        with parent._lock:
                            parent._latest_inspector = data["inspector"]
                    self._send_json(200, {"ok": True, "version": parent.version})
                    return
                self._send_json(404, {"error": "not_found"})

        server = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = int(server.server_port)
        self._server = server
        threading.Thread(
            target=server.serve_forever, name="PyMobile-HotReload-HTTP", daemon=True
        ).start()
        if watch:
            from .watcher import FileWatcher

            self._stop_event.clear()
            self._watcher = FileWatcher([self.source_dir], suffixes=self.extensions)

            def _watch_loop() -> None:
                while not self._stop_event.is_set():
                    try:
                        if self._watcher is not None and self._watcher.poll():
                            self.scan_once()
                    except Exception:
                        _log.exception("hot reload watcher poll failed")
                    self._stop_event.wait(poll_interval)

            self._poll_thread = threading.Thread(
                target=_watch_loop, name="PyMobile-HotReload-Watcher", daemon=True
            )
            self._poll_thread.start()
        return self.port

    def stop(self) -> None:
        """Stop the hot reload HTTP server and file watcher."""
        self._stop_event.set()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=1.0)
            self._poll_thread = None


class HotReloadClient:
    """Device-side hot reload client: fetches delta bundles, reloads modules, rebuilds UI."""

    def __init__(
        self,
        app: Any,
        *,
        server_url: str,
        target_dir: str | Path,
        poll_interval_s: float = 0.5,
    ) -> None:
        self.app = app
        self.server_url = server_url.rstrip("/")
        self.target_dir = Path(target_dir).resolve()
        self.poll_interval_s = float(poll_interval_s)
        self.version = 0
        self.reload_count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _module_name_for(self, rel_path: str) -> str | None:
        if not rel_path.endswith(".py"):
            return None
        stem = rel_path[:-3].replace("/", ".")
        if stem.endswith(".__init__"):
            stem = stem[: -len(".__init__")]
        return stem or None

    def apply_bundle(self, bundle: HotReloadBundle) -> list[str]:
        """Write changed files to ``target_dir``, reload affected modules, and rebuild screens."""
        self.target_dir.mkdir(parents=True, exist_ok=True)
        for rel in bundle.deleted_files:
            target = (self.target_dir / rel).resolve()
            if target.is_relative_to(self.target_dir) and target.is_file():
                target.unlink()

        written_paths: list[Path] = []
        for rel, content in bundle.changed_files.items():
            target = (self.target_dir / rel).resolve()
            if not target.is_relative_to(self.target_dir):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written_paths.append(target)
            if target.suffix == ".py":
                try:
                    cached = Path(importlib.util.cache_from_source(str(target)))
                    cached.unlink(missing_ok=True)
                except (NotImplementedError, OSError):
                    pass

        reloaded_modules: list[str] = []
        importlib.invalidate_caches()
        for rel in sorted(bundle.changed_files):
            mod_name = self._module_name_for(rel)
            if mod_name and mod_name in sys.modules and not mod_name.startswith("pymobile."):
                try:
                    importlib.reload(sys.modules[mod_name])
                    reloaded_modules.append(mod_name)
                except Exception:
                    _log.exception("failed to reload module %s", mod_name)

        self.version = max(self.version, bundle.version)
        self.reload_count += 1
        self._rebuild_app_screens()
        return reloaded_modules

    def _rebuild_app_screens(self) -> None:
        def _do_rebuild() -> None:
            navigator = getattr(self.app, "navigator", None)
            if navigator is not None:
                for screen in getattr(navigator, "stack", ()):
                    if hasattr(screen, "refresh"):
                        screen.refresh()
                    elif hasattr(screen, "invalidate"):
                        screen.invalidate()
            if hasattr(self.app, "render"):
                self.app.render()

        call_ui = getattr(self.app, "_call_on_ui", None)
        if callable(call_ui):
            call_ui(_do_rebuild)
        else:
            _do_rebuild()

    def poll_once(self) -> bool:
        """Fetch pending deltas from ``server_url`` and apply them if newer."""
        url = f"{self.server_url}/bundle?since={self.version}"
        try:
            with urllib.request.urlopen(url, timeout=3.0) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, ValueError):
            return False

        bundle = HotReloadBundle.from_dict(raw)
        if not bundle.changed_files and not bundle.deleted_files:
            self.version = max(self.version, bundle.version)
            return False

        self.apply_bundle(bundle)
        self._post_ack()
        return True

    def _post_ack(self) -> None:
        inspector = {}
        try:
            inspector = inspect_widget_tree(self.app)
        except Exception:
            inspector = {}
        body = json.dumps({"version": self.version, "inspector": inspector}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.server_url}/ack",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.0):
                pass
        except Exception:
            # The inspector is optional by design: the app keeps running when
            # nothing listens on the other end. Logged at debug so a silent
            # hot-reload failure can still be diagnosed.
            _log.debug("could not push to the desktop preview", exc_info=True)

    def start(self) -> None:
        """Start background polling for hot-reload bundles."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.is_set():
                self.poll_once()
                self._stop.wait(self.poll_interval_s)

        self._thread = threading.Thread(target=_loop, name="PyMobile-HotReload-Client", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop background hot reload polling."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self._thread = None
