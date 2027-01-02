#!/usr/bin/env python3
"""Portal Hub - jedno menu dla wszystkich lokalnych portali.

Read-only dashboard: discovers listening TCP ports, Docker port maps and
/etc/hosts subdomains, probes HTTP(S) titles, and shows host/system state.
Binds to 0.0.0.0 so any device on the LAN can open the menu.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from collections import deque
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import bootcron, catalog, metrics, notify, resources, uribus, willmux
from .boot_page import BOOT_HTML
from .integrations_page import INTEGRATIONS_HTML

PORT = int(os.environ.get("PORTALHUB_PORT", os.environ.get("PORTAL_HUB_PORT", "18880")))
BIND = os.environ.get("PORTALHUB_BIND", os.environ.get("PORTAL_HUB_BIND", "0.0.0.0"))
STATE_TTL = 5.0
PROBE_TTL = 30.0
DISCOVERY_TTL = 10.0
PROBE_TIMEOUT = 1.2

LOCAL_PREFIXES = ("127.", "192.168.", "10.", "172.", "100.", "169.254.")
TLS_PORTS = {443, 7070, 7443, 8443, 18443}
HTTP_PORTS = {
    80, 443, 3000, 5000, 5001, 7070, 7443, 8000, 8001, 8008, 8080, 8081,
    8085, 8086, 8087, 8088, 8090, 8091, 8092, 8094, 8096, 8098, 8100, 8101,
    8103, 8104, 8105, 8106, 8108, 8109, 8113, 8114, 8115, 8119, 8120, 8121,
    8123, 8130, 8136, 8181, 8219, 8765, 8780, 8787, 8888, 11433, 11434,
    11437, 15001, 18081, 18123, 18443, 18765, 18766, 18769, 18789, 18799,
    18830, 18888, 18889, 18890, 19000,
}

#: kinds whose row gets an HTTP probe; a curated ``tool`` must be here or the menu
#: would show it as a port without an answer.
PROBED_KINDS = {"ui", "api", "ctl", "tool"}

# port -> (nazwa, rodzaj)  rodzaj: ui | api | ctl | tool | svc
CURATED = {
    18880: ("Portal Hub (to menu)", "ui"),
    18881: ("Retire — decyzje o wygaszeniu", "tool"),
    18882: ("Content — przegląd lockerless", "tool"),
    18081: ("Subactor Platform", "ui"),
    18443: ("Subactor Platform (TLS)", "ui"),
    7070: ("willmux / willpad", "ui"),
    18888: ("Konsola napraw (SHS)", "ui"),
    8090: ("twinpilot", "ui"),
    18769: ("planfile API", "api"),
    11437: ("oqllm gateway / mesh", "api"),
    8780: ("willman coordinator", "api"),
    18799: ("uribus / URTLog", "api"),
    18789: ("urtime service", "api"),
    8091: ("subactor control", "ctl"),
    18889: ("SHS router", "api"),
    8105: ("subactor org-core", "api"),
    8092: ("subactor hr-control", "api"),
    18092: ("subactor hr-control (2)", "api"),
    8098: ("subactor llm-gateway", "api"),
    8136: ("subactor analytics", "api"),
    8130: ("subactor browser-agent", "api"),
    8109: ("oql runtime-server", "api"),
    8113: ("connect-oql UI", "ui"),
    8114: ("connect-oql backend", "api"),
    8115: ("connect-runtime", "api"),
    8094: ("connect-template UI", "ui"),
    8096: ("connect-scenario UI", "ui"),
    8100: ("identification frontend", "ui"),
    8101: ("identification backend", "api"),
    8103: ("connect-id backend", "api"),
    8104: ("connect-manager backend", "api"),
    8106: ("connect-template backend", "api"),
    8108: ("connect-scenario backend", "api"),
    8119: ("connect-test backend", "api"),
    8120: ("connect-protocol backend", "api"),
    8121: ("connect-data backend", "api"),
    8123: ("oql-store", "api"),
    8219: ("c2004 maskauth", "api"),
    5432: ("c2004 postgres", "svc"),
    8080: ("lockerless web", "ui"),
    8765: ("koru", "ctl"),
    11433: ("ollama (host)", "api"),
    11434: ("ollama (python)", "api"),
    15001: ("docling", "api"),
    18830: ("mfa-broker", "api"),
    8088: ("artifact-viewer", "ui"),
    8400: ("TwinStudio", "ui"),
    8799: ("Paxlet (www)", "ui"),
    8791: ("plesk-twin-nginx", "ui"),
    8004: ("nlp2dsl worker", "ui"),
    8010: ("nlp2dsl backend", "ui"),
    18883: ("mqtt", "svc"),
    18123: ("clickhouse HTTP", "api"),
    19000: ("clickhouse native", "svc"),
    7443: ("heyasa production (LAN)", "ui"),
    18897: ("urtime lane A", "api"),
    18898: ("urtime lane B", "api"),
    18899: ("urtime lane C", "api"),
}

_cache: dict[str, object] = {}
# Rolling host samples for the 1-minute chart (bounded ring, ~200 s).
_METRICS: deque = deque(maxlen=60)
_lock = threading.Lock()

_vms_lock = threading.Lock()
_vms_refreshing = False
_vms_state: dict = {"ok": False, "items": [], "resources": {}, "error": "warming", "stale": True}
_vms_at = 0.0


def _refresh_vms() -> None:
    global _vms_refreshing, _vms_state, _vms_at
    try:
        data = willmux.fetch_vms()
    except Exception as error:  # noqa: BLE001
        data = {"ok": False, "items": [], "resources": {},
                "error": f"{type(error).__name__}: {error}"}
    with _vms_lock:
        _vms_state = data
        _vms_at = time.time()
        _vms_refreshing = False


def vms_snapshot(max_age: float = 10.0) -> dict:
    """Return cached VMs immediately; refresh in the background when stale."""
    global _vms_refreshing
    with _vms_lock:
        age = time.time() - _vms_at if _vms_at else None
        stale = age is None or age >= max_age
        if stale and not _vms_refreshing:
            _vms_refreshing = True
            threading.Thread(target=_refresh_vms, daemon=True).start()
        return {**_vms_state, "stale": stale, "age_seconds": round(age, 1) if age else None}


def _invalidate_vms() -> None:
    global _vms_at
    with _vms_lock:
        _vms_at = 0.0
    vms_snapshot(0.0)




def run(cmd: list[str], timeout: float = 3.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.stdout if proc.returncode == 0 else (proc.stdout or "")
    except Exception:
        return ""


def cached(key: str, ttl: float, builder):
    now = time.time()
    item = _cache.get(key)
    if item and now - float(item[0]) < ttl:  # type: ignore[index]
        return item[1]  # type: ignore[index]
    value = builder()
    _cache[key] = (now, value)
    return value


def _swap_context() -> dict[str, float]:
    """Live swap numbers for the release plan (percent, total GiB)."""
    values: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                values[parts[0][:-1]] = int(parts[1])
    except (OSError, ValueError):
        pass
    total = values.get("SwapTotal", 0)
    free = values.get("SwapFree", 0)
    percent = round(100 * (1 - free / total), 1) if total else 0.0
    return {"swapPercent": percent, "swapTotalGiB": round(total / 1024**2, 1)}


def resources_snapshot() -> dict:
    """Groups with priority and swap, plus a default release plan. Read-only."""

    def build() -> dict:
        groups = resources.collect()
        context = _swap_context()
        plan = resources.plan(
            groups,
            current_swap_percent=context["swapPercent"],
            target_swap_percent=float(os.environ.get("PORTALHUB_SWAP_TARGET", "80")),
            swap_total_gib=context["swapTotalGiB"],
        )
        return {
            "schema": "wellmanifest.portalhub/resources/v1",
            "groups": groups,
            "plan": plan,
            "swap": context,
            "priorities": resources.PRIORITIES,
        }

    return cached("resources", 10.0, build)


def resources_operations() -> dict:
    """Canonical operation layer (wellmanifest/nl-uri-dsl-llm).

    Each entry names an Action URI, the REST capsule that executes it and the
    arguments it takes, so a transport adapter (urirun → MCP / A2A) can project
    it without reading this source.
    """
    return {
        "schema": "wellmanifest.portalhub/operations/v1",
        "repository": "semcod/portalhub",
        "operations": [
            {
                "uri": "uri://portalhub/resources/list",
                "method": "GET",
                "rest": "/api/resources",
                "summary": "Grupy zasobów z priorytetem, swapem i istotnością",
                "arguments": {},
                "effect": "read",
            },
            {
                "uri": "uri://portalhub/resources/release",
                "method": "POST",
                "rest": "/api/resources/release",
                "summary": "Zwalnia wybrane grupy (ids + confirm)",
                "arguments": {
                    "ids": {"type": "array", "items": "string", "required": True},
                    "confirm": {"type": "boolean", "required": True},
                },
                "effect": "mutate",
                "authority": "loopback-or-token",
            },
            {
                "uri": "uri://portalhub/system/state",
                "method": "GET",
                "rest": "/api/state",
                "summary": "Stan hosta, portali, VMs i PSI",
                "arguments": {},
                "effect": "read",
            },
            {
                "uri": "uri://portalhub/vms/action",
                "method": "POST",
                "rest": "/api/vms/action",
                "summary": "Akcja oferowana przez willmux dla VM",
                "arguments": {
                    "id": {"type": "string", "required": True},
                    "action": {"type": "string", "required": True},
                },
                "effect": "mutate",
                "authority": "loopback-or-token",
            },
        ],
    }


def openapi_document(host: str = "127.0.0.1", port: int = PORT) -> dict:
    """Minimal OpenAPI 3.0 so `urirun add-openapi` can adopt these operations."""
    base = f"http://{host}:{port}"
    return {
        "openapi": "3.0.3",
        "info": {"title": "PortalHub", "version": "0.3.0"},
        "servers": [{"url": base}],
        "paths": {
            "/api/resources": {
                "get": {
                    "operationId": "portalhub_resources_list",
                    "summary": "Groups with priority, swap and importance",
                    "responses": {"200": {"description": "snapshot"}},
                }
            },
            "/api/resources/release": {
                "post": {
                    "operationId": "portalhub_resources_release",
                    "summary": "Release selected groups (ids + confirm)",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["ids", "confirm"],
                                    "properties": {
                                        "ids": {"type": "array", "items": {"type": "string"}},
                                        "confirm": {"type": "boolean"},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {"description": "released"},
                        "400": {"description": "confirm or ids missing"},
                        "403": {"description": "control denied"},
                    },
                }
            },
            "/api/state": {
                "get": {
                    "operationId": "portalhub_system_state",
                    "summary": "Host, portals, VMs and PSI",
                    "responses": {"200": {"description": "state"}},
                }
            },
            "/api/services": {
                "get": {
                    "operationId": "portalhub_services_list",
                    "summary": "Service catalog: one classified row per port",
                    "responses": {"200": {"description": "wellmanifest.portalhub/catalog/v1"}},
                }
            },
            "/api/portal/menu": {
                "get": {
                    "operationId": "portalhub_public_navigation",
                    "summary": "Public PersonAuth navigation",
                    "responses": {
                        "200": {"description": "wellmanifest.portal/menu/v1"},
                        "503": {"description": "PersonAuth catalogue unavailable"},
                    },
                }
            },
            "/api/menu": {
                "get": {
                    "operationId": "portalhub_legacy_local_menu",
                    "summary": "Legacy compatibility view of the local host",
                    "deprecated": True,
                    "description": "For host inventory use /api/services. For public navigation use /api/portal/menu.",
                    "responses": {"200": {"description": "Legacy compatibility payload"}},
                }
            },
            "/api/services/action": {
                "post": {
                    "operationId": "portalhub_services_action",
                    "summary": "Open, restart, stop, start, docker-* or locate one port",
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {
                            "type": "object", "required": ["port", "action"],
                            "properties": {"port": {"type": "integer"},
                                           "action": {"type": "string",
                                                      "enum": ["open", "restart", "stop", "start",
                                                               "docker-restart", "docker-stop",
                                                               "docker-start", "locate"]},
                                           "confirm": {"type": "boolean"}}}}},
                    },
                    "responses": {"200": {"description": "done"},
                                  "400": {"description": "action not offered or confirm missing"},
                                  "403": {"description": "control denied"}},
                }
            },
            "/api/alerts": {
                "get": {
                    "operationId": "portalhub_alerts_status",
                    "summary": "Resource triggers, channels (voice/desktop/e-mail) and history",
                    "responses": {"200": {"description": "wellmanifest.portalhub/alerts/v1"}},
                }
            },
            "/api/alerts/check": {
                "post": {
                    "operationId": "portalhub_alerts_check",
                    "summary": "Evaluate thresholds and notify (dryRun skips delivery)",
                    "responses": {"200": {"description": "alerts"}, "403": {"description": "control denied"}},
                }
            },
            "/api/alerts/config": {
                "post": {
                    "operationId": "portalhub_alerts_config",
                    "summary": "Persist alert settings, including per-threshold hysteresis bands",
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {
                            "type": "object",
                            "properties": {
                                "patch": {"type": "object", "description":
                                          "e.g. {email:{enabled:true,to:...}} or {hysteresis:{swap_percent:25}}"}}}}},
                    },
                    "responses": {"200": {"description": "wellmanifest.portalhub/alerts/v1 with ok=true"},
                                  "400": {"description": "invalid hysteresis band (0..100 per known threshold)"},
                                  "403": {"description": "control denied"}},
                }
            },
            "/api/thumbs": {
                "get": {
                    "operationId": "portalhub_thumbs_status",
                    "summary": "Thumbnail cache state (10 min TTL) for local URLs",
                    "responses": {"200": {"description": "wellmanifest.portalhub/thumbs/v1"}},
                }
            },
            "/api/metrics/history": {
                "get": {
                    "operationId": "portalhub_metrics_history",
                    "summary": "CPU/RAM/swap/GPU samples, 10 s cadence, 3 min window",
                    "responses": {"200": {"description": "wellmanifest.portalhub/metrics-history/v1"}},
                }
            },
            "/healthz": {
                "get": {
                    "operationId": "portalhub_health",
                    "summary": "Liveness",
                    "responses": {"200": {"description": "ok"}},
                }
            },
        },
    }


def resources_release(ids: list[str], *, confirm: bool) -> dict:
    """Stop the selected groups. The client sends ids, never commands."""
    wanted = {str(item) for item in ids if item}
    groups = resources.collect()
    by_id = {group["id"]: group for group in groups}
    steps = [
        {"id": gid, "name": by_id[gid]["name"], "priority": by_id[gid]["priority"],
         "swapMiB": by_id[gid]["swapMiB"], "action": by_id[gid]["action"]}
        for gid in sorted(wanted)
        if gid in by_id
    ]
    result = resources.release(steps, confirm=confirm)
    _cache.pop("resources", None)
    return result


def primary_ips() -> list[dict]:
    out = run(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    ips = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        iface, cidr = parts[1], parts[3]
        addr = cidr.split("/")[0]
        if iface.startswith(("br-", "docker", "virbr", "veth")):
            continue
        kind = "tailscale" if iface.startswith("tailscale") else "lan"
        ips.append({"iface": iface, "ip": addr, "kind": kind})
    ips.sort(key=lambda item: (item["kind"] != "lan", item["iface"]))
    return ips


def listeners() -> dict[int, dict]:
    out = run(["ss", "-H", "-ltnp"], 3.0)
    ports: dict[int, dict] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[3]
        if ":" not in local:
            continue
        addr, port = local.rsplit(":", 1)
        if not port.isdigit():
            continue
        addr = addr.strip("[]")
        process = ""
        pid = None
        match = re.search(r'users:\(\("([^"]+)",pid=(\d+)', line)
        if match:
            process = match.group(1)
            pid = int(match.group(2))
        item = ports.setdefault(
            int(port), {"port": int(port), "addrs": set(), "process": process, "pid": pid}
        )
        item["pid"] = item.get("pid") or pid
        item["addrs"].add(addr)
        if process and not item["process"]:
            item["process"] = process
    return ports


def docker_ports() -> tuple[dict[int, dict], list[dict]]:
    out = run(["docker", "ps", "--format", "{{.Names}}\t{{.Ports}}\t{{.Status}}"], 4.0)
    by_port: dict[int, dict] = {}
    containers = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name, ports, status = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
        mappings = []
        for token in ports.split(","):
            token = token.strip()
            if "->" not in token:
                continue
            left, right = token.split("->", 1)
            target = right.split("/")[0]
            host_port = left.rsplit(":", 1)[-1]
            if not host_port.isdigit():
                continue
            mappings.append({"host": int(host_port), "target": target})
            by_port.setdefault(
                int(host_port),
                {"container": name, "status": status, "target": target},
            )
        containers.append({"name": name, "status": status, "mappings": mappings})
    return by_port, containers


def docker_containers_all() -> list[dict]:
    """Every container, running or not: a stopped one must stay startable."""
    out = run(["docker", "ps", "-a", "--format",
               "{{.Names}}\t{{.Ports}}\t{{.Status}}\t{{.State}}"], 5.0)
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        name, ports, status, state = parts[0], parts[1], parts[2], parts[3]
        mappings = []
        for token in ports.split(","):
            token = token.strip()
            if "->" not in token:
                continue
            left, right = token.split("->", 1)
            host_port = left.rsplit(":", 1)[-1]
            if host_port.isdigit():
                mappings.append({"host": int(host_port), "target": right.split("/")[0]})
        rows.append({"name": name, "status": status, "state": state,
                     "running": state == "running", "mappings": mappings})
    # a stopped container publishes no ports in `docker ps`, so ask the config once
    pending = [row["name"] for row in rows if not row["running"] and not row["mappings"]]
    if pending:
        raw = run(["docker", "inspect", "--format",
                   "{{.Name}}\t{{json .HostConfig.PortBindings}}"] + pending[:40], 8.0)
        bindings: dict[str, list[dict]] = {}
        for line in raw.splitlines():
            if "\t" not in line:
                continue
            name, payload = line.split("\t", 1)
            try:
                spec = json.loads(payload or "{}")
            except ValueError:
                continue
            found = []
            for target, hosts in (spec or {}).items():
                for host in hosts or []:
                    port = str(host.get("HostPort") or "")
                    if port.isdigit():
                        found.append({"host": int(port), "target": target.split("/")[0]})
            bindings[name.lstrip("/")] = found
        for row in rows:
            if not row["running"] and not row["mappings"]:
                row["mappings"] = bindings.get(row["name"], [])
    return rows


def host_entries() -> dict[str, list[str]]:
    entries: dict[str, list[str]] = {}
    try:
        text = Path("/etc/hosts").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return entries
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        ip, names = parts[0], parts[1:]
        if not ip.startswith(LOCAL_PREFIXES):
            continue
        bucket = entries.setdefault(ip, [])
        for name in names:
            if name not in bucket and name != "localhost":
                bucket.append(name)
    return entries


def subdomains(ips: list[str]) -> list[dict]:
    rows = []
    seen = set()
    for ip, names in host_entries().items():
        for name in names:
            if "." not in name or name in seen:
                continue
            seen.add(name)
            rows.append({"name": name, "ip": ip})
    rows.sort(key=lambda item: item["name"])
    return rows


def probe_url(url: str) -> dict:
    started = time.time()
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "PortalHub/1.0", "Accept": "*/*"}
        )
        context = ssl._create_unverified_context() if url.startswith("https") else None
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT, context=context) as response:
            body = response.read(4096)
            status = int(response.status)
            content_type = response.headers.get("Content-Type", "")
            server = response.headers.get("Server", "")
    except urllib.error.HTTPError as error:
        body = error.read(2048) if error.fp else b""
        status = int(error.code)
        content_type = error.headers.get("Content-Type", "") if error.headers else ""
        server = error.headers.get("Server", "") if error.headers else ""
    except Exception as error:  # noqa: BLE001 - probe must never raise
        return {
            "ok": False,
            "status": 0,
            "error": type(error).__name__,
            "ms": round((time.time() - started) * 1000),
        }
    text = body.decode("utf-8", "replace")
    title = ""
    match = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    if match:
        title = html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()[:120]
    return {
        "ok": 200 <= status < 400,
        "status": status,
        "title": title,
        "content_type": content_type.split(";")[0],
        "server": server,
        "ms": round((time.time() - started) * 1000),
    }


def probe_cached(url: str) -> dict:
    key = "probe:" + url
    now = time.time()
    item = _cache.get(key)
    if item and now - float(item[0]) < PROBE_TTL:  # type: ignore[index]
        return item[1]  # type: ignore[index]
    result = probe_url(url)
    _cache[key] = (now, result)
    return result


def system_state() -> dict:
    data: dict = {}
    try:
        load = os.getloadavg()
    except OSError:
        load = (0.0, 0.0, 0.0)
    cpus = os.cpu_count() or 1
    data["load"] = {
        "load1": round(load[0], 2),
        "load5": round(load[1], 2),
        "load15": round(load[2], 2),
        "cpus": cpus,
        "per_cpu": round(load[0] / cpus, 2),
    }
    mem: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mem[parts[0].rstrip(":")] = int(parts[1])
    except OSError:
        pass
    total = mem.get("MemTotal", 0) or 1
    data["memory"] = {
        "total_gib": round(total / 1024**2, 1),
        "available_gib": round(mem.get("MemAvailable", 0) / 1024**2, 1),
        "used_percent": round(100 * (1 - mem.get("MemAvailable", 0) / total), 1),
        "swap_total_gib": round(mem.get("SwapTotal", 0) / 1024**2, 1),
        "swap_used_gib": round(
            (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1024**2, 1
        ),
        "swap_percent": round(
            100 * (1 - mem.get("SwapFree", 0) / max(1, mem.get("SwapTotal", 1))), 1
        )
        if mem.get("SwapTotal")
        else 0.0,
    }
    try:
        stat = os.statvfs("/")
        total_disk = stat.f_blocks * stat.f_frsize
        free_disk = stat.f_bavail * stat.f_frsize
        data["disk"] = {
            "total_gib": round(total_disk / 1024**3, 1),
            "free_gib": round(free_disk / 1024**3, 1),
            "used_percent": round(100 * (1 - free_disk / total_disk), 1),
        }
    except OSError:
        data["disk"] = {}
    psi = {}
    for name in ("cpu", "memory", "io"):
        try:
            for line in Path(f"/proc/pressure/{name}").read_text().splitlines():
                parts = line.split()
                if parts and parts[0] == "some":
                    values = {}
                    for part in parts[1:]:
                        if "=" in part:
                            key, value = part.split("=", 1)
                            values[key] = float(value)
                    psi[name] = values
        except OSError:
            pass
    data["psi"] = psi
    gpu = run([
        "nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
        "--format=csv,noheader,nounits",
    ], 2.0).strip()
    if gpu:
        fields = [part.strip() for part in gpu.split(",")]
        if len(fields) >= 4:
            data["gpu"] = {
                "util": fields[0], "mem_used": fields[1],
                "mem_total": fields[2], "temp": fields[3],
            }
    top = []
    for line in run(["ps", "-eo", "comm=,%cpu=,%mem=", "--sort=-%cpu"], 2.0).splitlines()[:8]:
        parts = line.split()
        if len(parts) >= 3 and parts[0] not in {"ps"}:
            top.append({"comm": parts[0], "cpu": parts[1], "mem": parts[2]})
    data["top"] = top
    failed = []
    for scope in (["--user"], []):
        for line in run(["systemctl", *scope, "--failed", "--plain", "--no-legend"], 2.0).splitlines():
            parts = line.split()
            if parts and parts[0].endswith(".service"):
                failed.append(parts[0])
    data["failed"] = sorted(set(failed))[:12]
    loops = []
    for scope, flag in (("user", ["--user"]), ("system", [])):
        out = run(["systemctl", *flag, "show", "*.service", "--no-pager",
                   "-p", "Id", "-p", "NRestarts", "-p", "ActiveState", "-p", "SubState"], 2.0)
        for block in out.split("\n\n"):
            fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            unit = fields.get("Id", "")
            try:
                restarts = int(fields.get("NRestarts", "0"))
            except ValueError:
                continue
            if unit and restarts >= 10 and (
                fields.get("SubState") == "auto-restart"
                or fields.get("ActiveState") == "activating"
            ):
                loops.append({"unit": unit, "scope": scope, "restarts": restarts})
    loops.sort(key=lambda item: -item["restarts"])
    data["restart_loops"] = loops[:8]
    timers = []
    for line in run(
        ["systemctl", "--user", "list-timers", "--all", "--no-legend"], 2.0
    ).splitlines()[:10]:
        parts = line.split()
        unit = next((part for part in parts if part.endswith(".timer")), "")
        if unit:
            timers.append({"unit": unit, "raw": line.strip()})
    data["timers"] = timers
    data["uribus"] = None
    try:
        with urllib.request.urlopen("http://127.0.0.1:18799/v1/uribus/status", timeout=1.5) as response:
            payload = json.loads(response.read(20000))
            data["uribus"] = {
                "handlers": len(payload.get("handlers", [])),
                "node": payload.get("node"),
            }
    except Exception:
        pass
    return data


THUMB_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "portalhub" / "thumbs"
THUMB_TTL = float(os.environ.get("PORTALHUB_THUMB_TTL", "600"))
THUMB_MAX = int(os.environ.get("PORTALHUB_THUMB_MAX", "4"))
THUMB_ENABLED = os.environ.get("PORTALHUB_THUMBS", "1") != "0"
#: A screenshot cache without retention grows until it fills the disk, so the
#: directory is bounded twice: by the age of a file and by its total size.
THUMB_RETENTION_DAYS = float(os.environ.get("PORTALHUB_THUMB_RETENTION_DAYS", "7"))
THUMB_CACHE_MAX_MB = float(os.environ.get("PORTALHUB_THUMB_CACHE_MAX_MB", "256"))
THUMB_PRUNE_INTERVAL = float(os.environ.get("PORTALHUB_THUMB_PRUNE_INTERVAL", "300"))
_THUMB_INFLIGHT: set[str] = set()
_THUMB_LOCK = threading.Lock()
_THUMB_PRUNE_STATE: dict = {"at": 0.0, "result": None}


def thumb_key(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def thumb_path(key: str) -> Path:
    return THUMB_DIR / f"{key}.png"


def _thumb_allowed(url: str) -> bool:
    """Only http(s) on a local prefix: a thumbnail must never become an egress probe."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and (parsed.hostname or "").startswith(LOCAL_PREFIXES)


def thumb_status(url: str) -> dict:
    key = thumb_key(url)
    path = thumb_path(key)
    age: float | None = None
    try:
        age = round(time.time() - path.stat().st_mtime, 1)
    except OSError:
        age = None
    return {
        "url": url,
        "key": key,
        "state": "disabled" if not THUMB_ENABLED else ("fresh" if age is not None and age < THUMB_TTL
                                                        else ("stale" if age is not None else "missing")),
        "ageSeconds": age,
        "ttlSeconds": THUMB_TTL,
        "capturing": key in _THUMB_INFLIGHT,
    }


def _run_chrome(command: list[str], timeout: float = 25) -> int:
    """Run Chrome and, on a timeout, stop its helper processes too.

    A helper that outlives Chrome would write into the removed profile.
    """
    process = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        return process.wait(timeout=timeout)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        raise


def _capture_thumb(url: str) -> None:
    """Screenshot one URL with headless Chrome; bounded and never fatal."""
    key = thumb_key(url)
    try:
        THUMB_DIR.mkdir(parents=True, exist_ok=True)
        target = thumb_path(key)
        # Without its own profile, headless Chrome leaves a directory in
        # ~/.cache/google-chrome-headless after every screenshot.
        with tempfile.TemporaryDirectory(
            prefix="portalhub-chrome-", ignore_cleanup_errors=True,
        ) as profile:
            returncode = _run_chrome([
                "google-chrome", "--headless=new", "--disable-gpu", "--no-sandbox",
                "--hide-scrollbars", "--window-size=900,560",
                f"--user-data-dir={profile}", f"--screenshot={target}", url,
            ])
        if returncode != 0 or not target.exists():
            target.unlink(missing_ok=True)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        with _THUMB_LOCK:
            _THUMB_INFLIGHT.discard(key)


def thumb_cache_stats() -> dict:
    """What the cache occupies right now: files, bytes and the age of the oldest file."""
    now = time.time()
    files = 0
    total = 0
    oldest: float | None = None
    try:
        entries = list(THUMB_DIR.glob("*.png"))
    except OSError:
        entries = []
    for entry in entries:
        try:
            stat = entry.stat()
        except OSError:
            continue
        files += 1
        total += stat.st_size
        age = now - stat.st_mtime
        oldest = age if oldest is None else max(oldest, age)
    return {
        "dir": str(THUMB_DIR),
        "files": files,
        "bytes": total,
        "megabytes": round(total / (1024 * 1024), 3),
        "oldestAgeSeconds": round(oldest, 1) if oldest is not None else None,
        "retentionDays": THUMB_RETENTION_DAYS,
        "limitMegabytes": THUMB_CACHE_MAX_MB,
    }


def thumb_prune(*, now: float | None = None) -> dict:
    """Bound the cache: drop files past their retention, then the oldest until it fits.

    Only ``*.png`` inside :data:`THUMB_DIR` is touched, so the function cannot delete
    anything the service did not create itself.
    """
    now = now if now is not None else time.time()
    max_age = THUMB_RETENTION_DAYS * 86400.0
    limit = THUMB_CACHE_MAX_MB * 1024 * 1024
    try:
        entries = list(THUMB_DIR.glob("*.png"))
    except OSError:
        entries = []
    kept: list[tuple[float, int, Path]] = []
    removed = 0
    freed = 0
    reasons: list[str] = []
    for entry in entries:
        try:
            stat = entry.stat()
        except OSError:
            continue
        if max_age > 0 and now - stat.st_mtime > max_age:
            try:
                entry.unlink()
            except OSError:
                kept.append((stat.st_mtime, stat.st_size, entry))
                continue
            removed += 1
            freed += stat.st_size
            reasons.append("age")
        else:
            kept.append((stat.st_mtime, stat.st_size, entry))
    total = sum(size for _, size, _ in kept)
    if limit > 0:
        for _, size, entry in sorted(kept):  # oldest first
            if total <= limit:
                break
            try:
                entry.unlink()
            except OSError:
                continue
            removed += 1
            freed += size
            total -= size
            reasons.append("size")
    return {
        "removed": removed,
        "freedBytes": freed,
        "keptFiles": len(list(THUMB_DIR.glob("*.png"))) if THUMB_DIR.exists() else 0,
        "reasons": sorted(set(reasons)),
    }


def prune_thumb_cache(*, now: float | None = None) -> dict | None:
    """Run :func:`thumb_prune` at most once per :data:`THUMB_PRUNE_INTERVAL`."""
    now = now if now is not None else time.time()
    with _THUMB_LOCK:
        last = float(_THUMB_PRUNE_STATE.get("at") or 0.0)
        if now - last < THUMB_PRUNE_INTERVAL:
            return None
        _THUMB_PRUNE_STATE["at"] = now
    result = thumb_prune(now=now)
    with _THUMB_LOCK:
        _THUMB_PRUNE_STATE["result"] = result
    return result


def thumbs_snapshot(*, urls: list[str] | None = None, capture: bool = True) -> dict:
    """Statuses for the given URLs; starts at most THUMB_MAX captures per call."""
    pruned = prune_thumb_cache()
    candidates = [u for u in (urls or []) if u and _thumb_allowed(u)]
    statuses = [thumb_status(url) for url in candidates]
    started = 0
    if capture and THUMB_ENABLED:
        for item in statuses:
            if started >= THUMB_MAX:
                break
            if item["state"] == "fresh" or item["capturing"]:
                continue
            with _THUMB_LOCK:
                if item["key"] in _THUMB_INFLIGHT:
                    continue
                _THUMB_INFLIGHT.add(item["key"])
            threading.Thread(target=_capture_thumb, args=(item["url"],), daemon=True).start()
            item["capturing"] = True
            started += 1
    return {
        "schema": "wellmanifest.portalhub/thumbs/v1",
        "enabled": THUMB_ENABLED,
        "ttlSeconds": THUMB_TTL,
        "started": started,
        "cache": thumb_cache_stats(),
        "prune": pruned,
        "items": statuses,
    }


def capture_one(url: str) -> dict:
    """Explicit request from the page (one URL); ignores fresh entries."""
    if not THUMB_ENABLED or not _thumb_allowed(url):
        return {"ok": False, "code": "PORTALHUB-THUMB-001", "error": "thumbs disabled or url not local"}
    item = thumb_status(url)
    if item["state"] == "fresh" or item["capturing"]:
        return {"ok": True, "state": item["state"]}
    with _THUMB_LOCK:
        if item["key"] in _THUMB_INFLIGHT:
            return {"ok": True, "state": "capturing"}
        _THUMB_INFLIGHT.add(item["key"])
    threading.Thread(target=_capture_thumb, args=(url,), daemon=True).start()
    return {"ok": True, "state": "capturing"}


def service_catalog() -> dict:
    """One classified row per listening port, with its systemd/docker owner."""
    rows = cached("portals", DISCOVERY_TTL, portal_rows)
    try:
        pids = {port: item.get("pid") for port, item in listeners().items()}
    except Exception:  # noqa: BLE001 - ss can fail; the catalog still works
        pids = {}
    owners = {port: catalog.owner_for_pid(pid) for port, pid in pids.items() if pid}
    usage = proc_usage()
    docker = container_usage()
    for row in rows:
        row["usage"] = usage.get(row.get("pid") or 0)
        if row["usage"] is None and row.get("container"):
            row["usage"] = docker.get(str(row["container"]))
    try:
        stopped = [item for item in docker_containers_all() if not item["running"]]
    except Exception:  # noqa: BLE001 - docker may be absent
        stopped = []
    return catalog.build(rows, owners, stopped)


SERVICE_ACTIONS = {"open", "restart", "stop", "start", "docker-restart", "docker-stop", "docker-start", "locate"}


def service_action(port: int, action: str, *, confirm: bool,
                   local_client: bool = True, loopback: bool = True) -> dict:
    """Run one action the catalog offers for a port. Nothing implicit, nothing silent.

    A browser on the LAN may restart or stop its own user-scope units and
    containers, because that is the point of the page. A **system** unit keeps
    the stricter gate (loopback or token, plus PORTALHUB_SYSTEM_CONTROL=1).
    """
    if not local_client and not loopback:
        return {"ok": False, "code": "PORTALHUB-CONTROL-001", "error": "control denied (local network or token required)"}
    if action not in SERVICE_ACTIONS:
        return {"ok": False, "code": "PORTALHUB-CATALOG-001", "error": "action %r nie jest dozwolona" % action}
    data = service_catalog()
    row = next((item for item in data["rows"] if item["port"] == int(port)), None)
    if row is None:
        return {"ok": False, "code": "PORTALHUB-CATALOG-001", "error": "nie znam portu %s" % port}
    if action not in row["actions"]:
        return {"ok": False, "code": "PORTALHUB-CATALOG-001",
                "error": "ta usługa nie oferuje %s (dostępne: %s)"
                % (action, ", ".join(row["actions"]) or "brak"), "available": row["actions"]}
    if action == "open":
        return {"ok": True, "action": action, "url": row["url"], "row": row}
    if action == "locate":
        groups = (cached("resources", 5.0, resources_snapshot).get("groups") or [])
        match = next((g for g in groups if row.get("cgroup") and row["cgroup"].rstrip("/").endswith(g["name"])) , None)
        return {"ok": bool(match), "action": action, "group": (match or {}).get("id"),
                "label": (match or {}).get("label"), "row": row}
    if not confirm:
        return {"ok": False, "code": "PORTALHUB-CATALOG-001", "error": "confirm=true jest wymagane"}
    if row.get("scope") == "system" and not loopback:
        return {"ok": False, "code": "PORTALHUB-CONTROL-001",
                "error": "jednostka systemowa wymaga hosta (loopback) lub tokenu",
                "scope": "system"}
    if action.startswith("docker-"):
        container = row.get("container")
        if not container:
            return {"ok": False, "code": "PORTALHUB-CATALOG-001", "error": "brak kontenera dla tego portu"}
        verb = action.split("-", 1)[1]
        done = subprocess.run(["docker", verb, container], capture_output=True, text=True, timeout=60, check=False)
        result = {"ok": done.returncode == 0, "returncode": done.returncode,
                  "stdout": (done.stdout or "")[-2000:], "stderr": (done.stderr or "")[-2000:]}
    else:
        unit, scope = row.get("unit"), row.get("scope")
        if not unit or scope not in {"user", "system"}:
            return {"ok": False, "code": "PORTALHUB-CATALOG-001", "error": "ten port nie ma jednostki systemd"}
        if scope == "system" and os.environ.get("PORTALHUB_SYSTEM_CONTROL", "0") != "1":
            return {"ok": False, "error": "sterowanie systemowe wyłączone (PORTALHUB_SYSTEM_CONTROL=1)"}
        result = bootcron.boot_action(scope, unit, action)
    for key in ("portals", "system", "resources"):
        _cache.pop(key, None)
    _invalidate_vms()
    return {"ok": bool(result.get("ok")), "action": action, "unit": row.get("unit"),
            "scope": row.get("scope"), "container": row.get("container"),
            "receipt": result, "row": row}


def _row_thumb(urls: list[dict]) -> dict | None:
    """Thumbnail descriptor for a portal row: cached PNG key + capture URL."""
    for item in urls:
        url = item.get("url") or ""
        if url.startswith("http://") and _thumb_allowed(url):
            return {"key": thumb_key(url), "url": url, "status": "/thumb/%s.png" % thumb_key(url)}
    return None


def portal_rows() -> list[dict]:
    ports = listeners()
    dock, containers = docker_ports()
    ips = primary_ips()
    lan_ips = [item["ip"] for item in ips if item["kind"] == "lan"][:3]
    tail_ips = [item["ip"] for item in ips if item["kind"] == "tailscale"][:1]
    rows = []
    for port, info in sorted(ports.items()):
        addrs = info["addrs"]
        wildcard = bool({"0.0.0.0", "*", "::"} & addrs)
        loopback = any(addr.startswith("127.") for addr in addrs)
        specific = [addr for addr in addrs if addr not in {"0.0.0.0", "*", "::"} and not addr.startswith("127.")]
        entry = dock.get(port, {})
        name, kind = CURATED.get(port, ("", ""))
        if not name:
            if entry:
                name = entry["container"]
                kind = "ui" if entry.get("target") in {"80", "8000", "8080"} else "api"
            elif info["process"]:
                name = info["process"]
            else:
                name = f"port {port}"
            kind = kind or "svc"
        scheme = "https" if port in TLS_PORTS else "http"
        urls = []
        if loopback or wildcard:
            urls.append({"label": "localhost", "url": f"{scheme}://127.0.0.1:{port}/"})
        for ip in (specific or (lan_ips if wildcard else [])):
            urls.append({"label": ip, "url": f"{scheme}://{ip}:{port}/"})
        if wildcard and tail_ips:
            urls.append({"label": "tailscale", "url": f"{scheme}://{tail_ips[0]}:{port}/"})
        if not urls:
            continue
        probe = {}
        rows.append({
            "id": f"{port}-{scheme}",
            "port": port,
            "name": name,
            "kind": kind,
            "scheme": scheme,
            "process": info["process"],
            "container": entry.get("container"),
            "container_status": entry.get("status"),
            "lan": wildcard or bool(specific),
            "urls": urls,
            "pid": info.get("pid"),
            "thumb": _row_thumb(urls),
            "probe": probe,
        })
    order = {"ui": 0, "api": 1, "ctl": 2, "tool": 3, "svc": 4}
    rows.sort(key=lambda row: (order.get(row["kind"], 9), row["port"]))
    targets = [
        row for row in rows
        if row["port"] in HTTP_PORTS or row["kind"] in PROBED_KINDS
    ]
    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = {
            pool.submit(probe_cached, row["urls"][0]["url"]): row for row in targets
        }
        for future, row in futures.items():
            try:
                row["probe"] = future.result(timeout=3.0)
            except Exception:
                row["probe"] = {"ok": False, "status": 0, "error": "timeout"}
    return rows


def build_state() -> dict:
    with _lock:
        rows = cached("portals", DISCOVERY_TTL, portal_rows)
        subs = cached("subs", DISCOVERY_TTL, lambda: _probe_subdomains())
        containers = cached("containers", DISCOVERY_TTL, lambda: docker_ports()[1])
        system = cached("system", STATE_TTL, system_state)
        vms = vms_snapshot()
    return {
        "generated_at": time.strftime("%H:%M:%S"),
        "host": {
            "name": socket.gethostname(),
            "ips": primary_ips(),
            "url": f"http://{primary_ips()[0]['ip']}:{PORT}/" if primary_ips() else "",
        },
        "system": system,
        "portals": rows,
        "subdomains": subs,
        "containers": [c for c in containers if c["status"] and "Up" not in c["status"] or c["mappings"]][:80],
        "vms": vms,
        "services": service_catalog(),
    }


def _probe_subdomains() -> list[dict]:
    rows = subdomains([])
    unique = []
    seen = set()
    for row in rows:
        if row["name"] in seen:
            continue
        seen.add(row["name"])
        unique.append(row)
    priority = [
        "c2004.local", "ident.local", "oqllm.local", "api.oqllm.local",
        "proxy.oqllm.local", "user.oqllm.local", "hub.codereview.local",
        "llm.codereview.local", "api.codereview.local", "webvm.codereview.local",
        "mcp.local.subactor.com", "founder.local.subactor.com",
        "openwebui.local.subactor.com", "traefik.oqlos.localhost",
        "oqlos.localhost", "mail.oqlos.localhost",
    ]
    probes = [row for row in unique if row["name"] in priority][:16]
    rest = [row for row in unique if row["name"] not in priority]
    subjects = probes + rest[:8]
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {
            pool.submit(_probe_domain, row["name"]): row for row in subjects
        }
        for future, row in futures.items():
            try:
                row["probe"] = future.result(timeout=2.5)
            except Exception:
                row["probe"] = {"ok": False, "status": 0, "error": "timeout"}
    for row in unique:
        row.setdefault("probe", {"status": 0, "skipped": True})
        row["url"] = f"http://{row['name']}/"
        row["tls"] = f"https://{row['name']}/"
    return unique


def _probe_domain(name: str) -> dict:
    result = probe_cached(f"http://{name}/")
    if not result.get("ok"):
        https = probe_cached(f"https://{name}/")
        if https.get("ok"):
            return {**https, "tls": True}
    return result


def _system_action(unit: str, action: str) -> dict:
    allowed_units = {item.strip() for item in os.environ.get("PORTALHUB_UNITS", "").split(",") if item.strip()}
    if not allowed_units:
        return {"ok": False, "error": "disabled: set PORTALHUB_UNITS to allow specific user units"}
    if action not in {"start", "stop", "restart"}:
        return {"ok": False, "error": "action must be start/stop/restart"}
    if unit not in allowed_units:
        return {"ok": False, "error": f"unit {unit} not in PORTALHUB_UNITS"}
    proc = subprocess.run(["systemctl", "--user", action, unit], capture_output=True, text=True, timeout=30)
    return {"ok": proc.returncode == 0, "returncode": proc.returncode,
            "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}


def menu_portals(rows: list[dict]) -> list[dict]:
    """Menu payload rows: every addressable entry plus the catalog group it belongs to.

    Only a plain ``svc`` socket is dropped, so a curated ``tool`` such as retire or
    content stays visible in the embeddable menu instead of disappearing with the
    raw listeners.
    """
    portals = []
    for row in rows:
        if row.get("kind") == "svc":
            continue
        probe = row.get("probe") or {}
        category = catalog.categorize(kind=str(row.get("kind") or "svc"),
                                      name=str(row.get("name") or ""),
                                      process=str(row.get("process") or ""),
                                      container=row.get("container"),
                                      probe=probe, port=row.get("port"))
        portals.append({
            "name": row.get("name"),
            "kind": row.get("kind"),
            "category": category,
            "categoryLabel": dict(catalog.CATEGORIES).get(category, category),
            "port": row.get("port"),
            "urls": row.get("urls") or [],
            "status": probe.get("status", 0),
            "title": probe.get("title", ""),
        })
    return portals


PERSONAUTH_MENU_URL = "https://personauth.com/api/v1/portal/menu"
PORTAL_HEADER = (
    '<portal-menu inline data-layout="header" data-title="Portale PersonAuth" '
    'data-menu-path="/api/portal/menu"></portal-menu>'
    '<script src="/portalmenu.js" defer></script>'
)


def personauth_menu() -> dict:
    with urllib.request.urlopen(PERSONAUTH_MENU_URL, timeout=4.0) as response:
        payload = json.loads(response.read(256 * 1024))
    if (not isinstance(payload, dict) or payload.get("schema") != "wellmanifest.portal/menu/v1"
            or not isinstance(payload.get("portals"), list)):
        raise ValueError("Invalid PersonAuth menu")
    return payload


def with_portal_header(html: str) -> str:
    return html.replace("<body>", "<body>" + PORTAL_HEADER, 1)


def menu_state() -> dict:
    """Preserve the historical local menu shape for existing clients."""
    rows = cached("portals", DISCOVERY_TTL, portal_rows)
    system = cached("system", STATE_TTL, system_state)
    vms = vms_snapshot()
    portals = menu_portals(rows)
    return {
        "schema": "wellmanifest.portal/menu/v1",
        "generated_at": time.strftime("%H:%M:%S"),
        "host": {"name": socket.gethostname(), "ips": primary_ips()},
        "health": {
            "load1": (system.get("load") or {}).get("load1"),
            "mem_percent": (system.get("memory") or {}).get("used_percent"),
            "disk_free_gib": (system.get("disk") or {}).get("free_gib"),
        },
        "portals": portals,
        "vms": {
            "count": len(vms.get("items") or []),
            "pressure": (vms.get("resources") or {}).get("pressure"),
            "error": vms.get("error"),
            "stale": vms.get("stale"),
            "ageSeconds": vms.get("age_seconds"),
        },
    }


def portal_control(payload: dict) -> dict:
    """Standard control adapter: wrap target/action in wellmanifest.portal/control/v1."""
    def deny(code: str, reason: str) -> dict:
        return {"schema": "wellmanifest.portal/control-decision/v1", "decision": "deny",
                "code": code, "reason": reason, "receipt": None}

    if payload.get("schema") != "wellmanifest.portal/control/v1":
        return deny("PORTAL-SCHEMA-001", "schema must be wellmanifest.portal/control/v1")
    target = payload.get("target") or {}
    kind, target_id = str(target.get("kind") or ""), str(target.get("id") or "")
    scope = str(target.get("scope") or "user")
    action = str(payload.get("action") or "")
    if kind not in {"vm", "unit", "cron"} or not target_id or not action:
        return deny("PORTAL-CONTROL-001", "target.kind/id and action are required")
    if payload.get("confirmation") != "explicit":
        return deny("PORTAL-CONTROL-001", "confirmation must be explicit")
    if payload.get("grant") != "capability://portal/control/v1":
        return deny("PORTAL-CONTROL-001", "capability://portal/control/v1 grant required")
    if kind in {"unit", "cron"} and scope == "system" and os.environ.get("PORTALHUB_SYSTEM_CONTROL", "0") != "1":
        return deny("PORTAL-CONTROL-001", "system control disabled (PORTALHUB_SYSTEM_CONTROL=1)")
    if kind == "vm":
        result = willmux.control_vm(target_id, action)
        _invalidate_vms()
    elif kind == "unit":
        result = bootcron.boot_action(scope, target_id, action)
    else:
        details = payload.get("details") or {}
        result = bootcron.cron_action(scope, action, index=details.get("index"), line=details.get("line"))
    decision = "allow" if result.get("ok") else "deny"
    code = None if result.get("ok") else "PORTAL-CONTROL-001"
    return {"schema": "wellmanifest.portal/control-decision/v1", "decision": decision,
            "code": code, "reason": result.get("error"), "receipt": result,
            "target": {"kind": kind, "id": target_id, "scope": scope}}


def portal_report() -> dict:
    """Pilot report projection for wellmanifest/report and the portal standard."""
    menu = menu_state()
    vms = menu.get("vms") or {}
    return {
        "schema": "wellmanifest.portal/report/v1",
        "reportId": f"portal-{int(time.time())}",
        "scope": "repository",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "observations": [{"kind": "menu", "portals": len(menu.get("portals") or []),
                          "vms": vms.get("count"), "vmsStale": vms.get("stale")}],
        "proposals": [], "grants": [], "executions": [], "receipts": [],
        "conformance": {"deviations": [
            "legacy endpoints /api/menu, /api/vms/action, /api/boot/action remain for compatibility",
            "adapter requires capability://portal/control/v1 although the schema marks grant optional",
            "control request and decision share one schema",
        ]},
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "PortalHub/1.0"

    def do_OPTIONS(self):  # noqa: N802 - CORS preflight for read-only menu
        self._send(204, "text/plain", "", cors=True)

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.startswith("/ecosystem-menu.js"):
            asset = Path(__file__).with_name("static") / "ecosystem-menu.js"
            if asset.is_file():
                self._send(200, "application/javascript; charset=utf-8", asset.read_text(encoding="utf-8"))
            else:
                self._send(404, "text/plain", "ecosystem-menu.js missing")
            return
        if self.path.startswith("/portalmenu.js"):
            asset = Path(__file__).with_name("static") / "portalmenu.js"
            if asset.is_file():
                self._send(200, "application/javascript; charset=utf-8", asset.read_text(encoding="utf-8"))
            else:
                self._send(404, "text/plain", "portalmenu.js missing")
            return
        if self.path.startswith("/integrations"):
            self._send(200, "text/html; charset=utf-8", with_portal_header(INTEGRATIONS_HTML))
            return
        if self.path.startswith("/api/portal/report"):
            self._send(200, "application/json", json.dumps(portal_report(), ensure_ascii=False))
            return
        if self.path.split("?", 1)[0] == "/api/portal/menu":
            try:
                payload = cached("personauth-menu", 300, personauth_menu)
            except (OSError, ValueError):
                self._send(503, "application/json", '{"error":"personauth_menu_unavailable"}', cors=True)
                return
            self._send(200, "application/json", json.dumps(payload, ensure_ascii=False), cors=True)
            return
        if self.path.startswith("/api/boot"):
            self._send(200, "application/json", json.dumps(bootcron.snapshot(), ensure_ascii=False))
            return
        if self.path.startswith("/boot"):
            self._send(200, "text/html; charset=utf-8", with_portal_header(BOOT_HTML))
            return
        if self.path.startswith("/api/menu"):
            self._send(200, "application/json", json.dumps(menu_state(), ensure_ascii=False), cors=True)
            return
        if self.path.startswith("/api/state"):
            try:
                payload = build_state()
            except Exception as error:  # noqa: BLE001
                self._send(500, "application/json", json.dumps({"error": str(error)}))
                return
            self._send(200, "application/json", json.dumps(payload, ensure_ascii=False))
            return
        if self.path.startswith("/api/resources"):
            try:
                payload = resources_snapshot()
            except Exception as error:  # noqa: BLE001
                self._send(500, "application/json", json.dumps({"error": str(error)}))
                return
            self._send(200, "application/json", json.dumps(payload, ensure_ascii=False))
            return
        if self.path.startswith("/api/whoami"):
            loopback = self._control_allowed()
            local = self._local_client()
            self._send(200, "application/json", json.dumps({
                "schema": "wellmanifest.portalhub/caller/v1",
                "client": self.client_address[0],
                "loopback": loopback,
                "localNetwork": local,
                "canUserActions": local,
                "canSystemActions": loopback,
                "tokenSet": bool(os.environ.get("PORTALHUB_TOKEN")),
            }, ensure_ascii=False))
            return
        if self.path.startswith("/api/uribus"):
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            try:
                limit = int((query.get("limit") or ["200"])[0])
            except ValueError:
                limit = 200
            self._send(200, "application/json",
                       json.dumps(uribus.events(limit), ensure_ascii=False))
            return
        if self.path.startswith("/api/services"):
            self._send(200, "application/json",
                       json.dumps(service_catalog(), ensure_ascii=False))
            return
        if self.path.startswith("/api/alerts"):
            body = notify.status(cached("system", STATE_TTL, system_state))
            self._send(200, "application/json", json.dumps(body, ensure_ascii=False))
            return
        if self.path.startswith("/api/metrics/history"):
            self._send(200, "application/json", json.dumps(metrics_history(), ensure_ascii=False))
            return
        if self.path.startswith("/api/thumbs"):
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            explicit = [u for u in ",".join(query.get("urls", [])).split(",") if u]
            urls = explicit or [row["thumb"]["url"] for row in portal_rows() if row.get("thumb")][:60]
            capture = query.get("capture", ["1"])[0] != "0"
            self._send(200, "application/json",
                       json.dumps(thumbs_snapshot(urls=urls, capture=capture), ensure_ascii=False))
            return
        if self.path.startswith("/thumb/"):
            key = self.path[len("/thumb/"):].split("?")[0]
            if not re.fullmatch(r"[0-9a-f]{16}\.png", key):
                self._send(404, "text/plain", "not found\n")
                return
            target = THUMB_DIR / key
            try:
                data = target.read_bytes()
            except OSError:
                self._send(404, "text/plain", "no thumbnail yet\n")
                return
            self._send_bytes(200, "image/png", data, max_age=int(THUMB_TTL))
            return
        if self.path.startswith("/api/operations"):
            self._send(200, "application/json", json.dumps(resources_operations(), ensure_ascii=False))
            return
        if self.path.startswith("/api/openapi"):
            self._send(200, "application/json", json.dumps(openapi_document(), ensure_ascii=False))
            return
        if self.path.startswith("/healthz"):
            self._send(200, "text/plain", "ok\n")
            return
        if self.path in {"/favicon.ico"}:
            self._send(204, "image/x-icon", "")
            return
        self._send(200, "text/html; charset=utf-8", with_portal_header(INDEX_HTML))

    def _control_allowed(self) -> bool:
        """Destructive control stays on loopback (or a token)."""
        token = os.environ.get("PORTALHUB_TOKEN", "")
        if token:
            return hmac.compare_digest(self.headers.get("X-Portalhub-Token", ""), token)
        if os.environ.get("PORTALHUB_CONTROL", "loopback") == "any":
            return True
        host = self.client_address[0]
        return host.startswith("127.") or host == "::1"

    def _local_client(self) -> bool:
        """Thumbnails and alerts are served to any local-network browser.

        The page is normally opened as ``http://<lan-ip>:18880/``, so a strict
        loopback gate would silently break every preview and every alert button
        there. These handlers only act on local URLs and on local notifications.
        """
        token = os.environ.get("PORTALHUB_TOKEN", "")
        if token:
            return hmac.compare_digest(self.headers.get("X-Portalhub-Token", ""), token)
        return self.client_address[0].startswith(LOCAL_PREFIXES) or self.client_address[0] == "::1"

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        if length > 65536:
            self._send(413, "application/json", json.dumps({"ok": False, "error": "payload too large"}))
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            self._send(400, "application/json", json.dumps({"ok": False, "error": "invalid json"}))
            return
        if self.path.startswith("/api/portal/control"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"schema": "wellmanifest.portal/control-decision/v1", "decision": "deny", "code": "PORTAL-CONTROL-001", "reason": "control denied (loopback or token required)"}))
                return
            result = portal_control(payload)
            self._send(200 if result.get("decision") == "allow" else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/services/action"):
            token_ok = self._control_allowed()          # loopback or a valid token
            local_ok = self._local_client()             # loopback or any local-network prefix
            try:
                port = int(payload.get("port"))
            except (TypeError, ValueError):
                self._send(400, "application/json", json.dumps({"ok": False, "error": "port required"}))
                return
            result = service_action(port, str(payload.get("action") or ""),
                                    confirm=bool(payload.get("confirm")),
                                    local_client=local_ok, loopback=token_ok)
            body = {k: v for k, v in result.items() if k != "row"}
            status = 200 if result.get("ok") else (403 if result.get("code") == "PORTALHUB-CONTROL-001" else 400)
            self._send(status, "application/json", json.dumps(body, ensure_ascii=False))
            return
        if self.path.startswith("/api/alerts/config"):
            if not self._local_client():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            try:
                cfg = notify.save_config(payload.get("patch") or payload or {})
            except ValueError as error:
                self._send(400, "application/json", json.dumps({"ok": False, "error": str(error)}))
                return
            body = notify.status(cached("system", STATE_TTL, system_state), cfg)
            body["ok"] = True
            self._send(200, "application/json", json.dumps(body, ensure_ascii=False))
            return
        if self.path.startswith("/api/alerts/test"):
            if not self._local_client():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            alert = {"code": "test", "title": "Test powiadomienia PortalHub",
                     "detail": "kanał %s" % (payload.get("channel") or "wszystkie"),
                     "severity": "bad", "speech": "Test powiadomień PortalHub. Zasoby są w porządku."}
            cfg = notify.load_config()
            results = notify.dispatch([alert], cfg=cfg, subject="PortalHub: test powiadomienia",
                                      intro="To jest test powiadomień o zasobach.")
            self._send(200, "application/json", json.dumps({"ok": True, "channels": results},
                                                           ensure_ascii=False))
            return
        if self.path.startswith("/api/alerts/check"):
            if not self._local_client():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            body = notify.check(cached("system", STATE_TTL, system_state),
                                dry_run=bool(payload.get("dryRun")))
            self._send(200, "application/json", json.dumps(body, ensure_ascii=False))
            return
        if self.path.startswith("/api/thumbs/capture"):
            if not self._local_client():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            result = capture_one(str(payload.get("url") or ""))
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/boot/action"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            if str(payload.get("scope")) == "system" and os.environ.get("PORTALHUB_SYSTEM_CONTROL", "0") != "1":
                self._send(403, "application/json", json.dumps({"ok": False, "error": "system control disabled (PORTALHUB_SYSTEM_CONTROL=1)"}))
                return
            if not payload.get("confirm"):
                self._send(400, "application/json", json.dumps({"ok": False, "error": "confirm=true required"}))
                return
            result = bootcron.boot_action(str(payload.get("scope") or ""), str(payload.get("unit") or ""), str(payload.get("action") or ""))
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/cron/action"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            if not payload.get("confirm"):
                self._send(400, "application/json", json.dumps({"ok": False, "error": "confirm=true required"}))
                return
            result = bootcron.cron_action(
                str(payload.get("scope") or ""), str(payload.get("action") or ""),
                index=int(payload["index"]) if payload.get("index") is not None else None,
                line=payload.get("line"),
            )
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/vms/action"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied (loopback or PORTALHUB_TOKEN required)"}))
                return
            result = willmux.control_vm(str(payload.get("id") or ""), str(payload.get("action") or ""))
            _invalidate_vms()
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/resources/release"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            ids = payload.get("ids")
            if not isinstance(ids, list) or not ids:
                self._send(400, "application/json", json.dumps({"ok": False, "error": "ids[] required"}))
                return
            result = resources_release([str(item) for item in ids], confirm=bool(payload.get("confirm")))
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        if self.path.startswith("/api/system/action"):
            if not self._control_allowed():
                self._send(403, "application/json", json.dumps({"ok": False, "error": "control denied"}))
                return
            result = _system_action(str(payload.get("unit") or ""), str(payload.get("action") or ""))
            _cache.pop("system", None)
            self._send(200 if result.get("ok") else 400, "application/json", json.dumps(result, ensure_ascii=False))
            return
        self._send(404, "application/json", json.dumps({"ok": False, "error": "not found"}))

    def _send(self, status: int, content_type: str, body: str, cors: bool = False) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, status: int, content_type: str, body: bytes, max_age: int = 0) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", f"max-age={max_age}" if max_age else "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # keep journal quiet
        return


INDEX_HTML = r"""<!doctype html>
<html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portal Hub</title>
<style>
:root{--bg:#0b0f14;--panel:#121923;--line:#1f2a37;--tx:#e6edf3;--dim:#8b98a5;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--acc:#58a6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 ui-sans-serif,system-ui,"Segoe UI",Roboto,Arial}
header{position:sticky;top:0;z-index:5;background:rgba(11,15,20,.94);border-bottom:1px solid var(--line);padding:14px 18px;backdrop-filter:blur(6px)}
.hrow{display:flex;gap:16px;align-items:center;justify-content:space-between;flex-wrap:wrap}
h1{margin:0;font-size:20px;letter-spacing:.3px}.sub{color:var(--dim);font-size:12px;margin-top:2px}
input:not([type=checkbox]):not([type=radio]){background:#0f1620;border:1px solid var(--line);color:var(--tx);border-radius:8px;padding:8px 12px;min-width:240px}
input[type=checkbox],input[type=radio]{width:15px;height:15px;min-width:0;padding:0;margin:0 2px 0 0;accent-color:var(--acc);vertical-align:middle;cursor:pointer}
button{background:#1b2634;border:1px solid var(--line);color:var(--tx);border-radius:8px;padding:8px 12px;cursor:pointer}
button:hover{border-color:var(--acc)}.stamp{color:var(--dim);font-size:12px}
main{padding:18px;max-width:1500px;margin:0 auto}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px}
.tile .k{color:var(--dim);font-size:11px;text-transform:uppercase;letter-spacing:.6px}
.tile .v{font-size:19px;font-weight:600;margin-top:4px}
h2{font-size:14px;text-transform:uppercase;letter-spacing:.8px;color:var(--dim);margin:26px 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:7px}
.card:hover{border-color:#2d3b4d}
.card .top{display:flex;justify-content:space-between;gap:8px;align-items:flex-start}
.card .nm{font-weight:650;overflow:hidden;text-overflow:ellipsis}
.tbar{display:flex;gap:6px;align-items:center;margin:6px 0 4px}
.tbar button{font-size:12px;padding:4px 9px}
.tbar .tkey{color:var(--dim);font-size:11px;margin-right:auto}
table.dt th{cursor:pointer;user-select:none}
table.dt th:hover{color:var(--acc)}
.chartwrap svg{display:block;width:100%;height:auto}
.chartlegend{display:flex;gap:14px;flex-wrap:wrap;margin-top:6px;font-size:12px}
.ds{border:1px solid var(--line);border-radius:10px;margin:14px 0;background:var(--panel)}
.ds-head{display:flex;gap:10px;align-items:center;padding:10px 12px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.ds-head b{font-size:15px}
.ds-actions{margin-left:auto;display:flex;gap:6px;align-items:center}
.ds-body{padding:10px 12px}
.ds-body table{margin:0}
.ds-json{margin:0;max-height:420px;overflow:auto;background:#0f1620;border:1px solid var(--line);border-radius:8px;padding:10px;font-size:12px}
img.thumb{display:block;width:128px;height:80px;object-fit:cover;object-position:top left;border:1px solid var(--line);border-radius:5px;background:#0f1620;cursor:zoom-in}
img.thumb:hover{border-color:var(--acc)}
#lb{position:fixed;inset:0;background:#05080c;display:none;z-index:60;overflow:auto;padding:14px 18px 28px}
#lb.on{display:block}
.lb-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap;position:sticky;top:0;background:#0b0f14;padding:8px 0 10px;border-bottom:1px solid var(--line);margin-bottom:14px;z-index:2}
.lb-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
@media (max-width:900px){.lb-grid{grid-template-columns:1fr}}
svg.ic{width:13px;height:13px;vertical-align:-2px;margin-right:3px;flex:0 0 auto}
svg.ic.big{width:34px;height:34px;margin:0 0 6px}
.lb-card{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.lb-card.picked{border-color:var(--warn);box-shadow:0 0 0 1px var(--warn) inset}
.lb-bar{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:6px 9px;background:#0f1620;border-bottom:1px solid var(--line);flex-wrap:nowrap;overflow:hidden}
.lb-name{display:inline-flex;align-items:center;gap:4px;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:12px}
.lb-name b{overflow:hidden;text-overflow:ellipsis}
.lb-acts{display:inline-flex;gap:4px;align-items:center;flex:0 0 auto}
.lbb{display:inline-flex;align-items:center;gap:3px;background:#161b22;color:var(--tx);border:1px solid var(--line);border-radius:6px;padding:3px 7px;font-size:11px;cursor:pointer;text-decoration:none}
.lbb:hover{border-color:var(--acc);color:var(--acc)}
.lbb.sel.on{border-color:var(--warn);color:var(--warn)}
.lbb[disabled]{opacity:.45;cursor:not-allowed}
.lb-selbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 12px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--panel)}
.lb-line{gap:6px}
.lb-card.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc)}
.lb-card.wide{grid-column:1/-1}
.lb-card img{display:block;width:100%;height:auto;max-height:46vh;object-fit:cover;object-position:top left;background:#0f1620;cursor:zoom-out}
.lb-card.wide img{max-height:72vh;cursor:zoom-in}
.toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%) translateY(24px);opacity:0;pointer-events:none;display:flex;gap:10px;align-items:center;background:#121923;border:1px solid var(--line);border-radius:10px;padding:10px 14px;font-size:13px;box-shadow:0 10px 28px #000a;transition:opacity .15s,transform .15s;z-index:70;max-width:92vw}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0);pointer-events:auto}
.toast.ok{border-color:var(--ok)}.toast.bad{border-color:var(--bad)}
.toast-text{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.toast-undo{border:1px solid var(--warn);color:var(--warn);background:#161b22;border-radius:7px;padding:3px 9px;font-size:12px;cursor:pointer;white-space:nowrap}
.toast-undo:hover{background:#241a00}
.toast-x{background:none;border:0;color:var(--dim);cursor:pointer;font-size:13px}
.um{display:inline-flex;align-items:center;gap:3px;white-space:nowrap;font-size:11px;color:var(--tx);margin-right:10px}
.um svg.ic{width:12px;height:12px;margin-right:0;color:var(--dim)}
.lb-usage{padding:5px 9px;border-top:1px solid var(--line);background:#0d141c;overflow:hidden;white-space:nowrap;display:flex;gap:0;flex-wrap:nowrap}
.lb-usage .um{margin-right:12px}
.lb-port{position:absolute;top:6px;right:8px;font-size:10px;color:var(--dim);background:#0b0f14cc;border:1px solid var(--line);border-radius:5px;padding:1px 5px;opacity:0;transition:opacity .12s}
.lb-card{position:relative}
.lb-card:hover .lb-port{opacity:1}
.lb-card:hover{border-color:var(--acc)}
.lb-card.on .lb-port{opacity:1;color:var(--acc);border-color:var(--acc)}
.lb-missing{padding:26px 12px;text-align:center;color:var(--dim);font-size:12px;background:#0f1620;min-height:150px;display:flex;flex-direction:column;gap:8px;align-items:center;justify-content:center}
.lb-line{display:flex;gap:8px;align-items:center;padding:7px 10px;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.lb-line .dot{margin-top:0}
.lb-line a{color:var(--acc);text-decoration:none;flex:0 0 auto}
.card img.thumb{width:100%;max-width:320px;height:180px;margin-top:4px}
.thumb-ask{background:#161b22;color:#8b98a5;border:1px dashed var(--line);border-radius:6px;padding:6px 10px;font-size:11px;cursor:pointer}
.thumb-ask:hover{color:#c9d1d9;border-color:#3d4653}
.badge{background:#1b2634;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:11px;color:var(--dim)}
.badge.ok{color:var(--ok);border-color:var(--ok)}
.badge.warn{color:var(--warn);border-color:var(--warn)}
.badge.bad{color:var(--bad);border-color:var(--bad)}
.mtab{font-size:12px;padding:4px 9px}
.mtab.on{border-color:var(--acc);color:var(--acc)}
.ds-head .x{padding:2px 8px;line-height:1.2}
.card .ttl{color:var(--dim);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chip{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:11px;color:var(--dim);margin-right:4px}
.chip.lan{color:#7ee787;border-color:#1d4228}.chip.tls{color:#d2a8ff;border-color:#3a2a4d}.chip.dock{color:#79c0ff;border-color:#1f3a55}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;flex:0 0 auto;margin-top:5px}
mark{background:#3d2f00;color:#f0d070;border-radius:3px;padding:0 2px}
.qcount{font-size:11px;color:var(--dim);min-width:64px}
.qcount b{color:var(--acc)}
#pause.on{color:var(--warn);border-color:var(--warn)}
.ds-head .fz{padding:2px 8px;line-height:1.2}
.ds-head .fz.on{color:var(--warn);border-color:var(--warn)}
.found-cat{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;margin:2px 0}
.found-cat b{color:var(--acc)}
.found-list{margin:2px 0 0 14px;padding:0;font-size:12px;color:var(--tx)}
.found-list li{margin:1px 0}
.dot.ok{background:var(--ok)}.dot.warn{background:var(--warn)}.dot.bad{background:var(--bad)}.dot.idle{background:#30363d}
.links{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.links a{color:var(--acc);text-decoration:none;border:1px solid var(--line);border-radius:7px;padding:3px 8px;font-size:12px}
.links label{display:inline-flex;align-items:center;gap:5px;flex:0 0 auto;white-space:nowrap}
.links input[type=checkbox]{flex:0 0 auto;margin:0}
.links a:hover{border-color:var(--acc)}
.meta{color:var(--dim);font-size:11px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
td,th{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;font-size:13px}th{color:var(--dim);font-weight:500}
details{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-top:10px}
summary{cursor:pointer;color:var(--dim)}pre{white-space:pre-wrap;font-size:12px;color:var(--dim);margin:8px 0 0}
.alert{background:#2a1717;border:1px solid #5c2424;color:#ffb3ad;border-radius:8px;padding:8px 10px;margin-top:8px}
.good{background:#10251a;border-color:#1d4228;color:#9be9a8}
.empty{color:var(--dim);padding:12px}.navbtn{color:var(--acc);text-decoration:none;border:1px solid var(--line);border-radius:8px;padding:7px 10px}.vmbtn{padding:2px 7px;font-size:11px;border-radius:6px;margin:1px 2px 1px 0;display:inline-block;white-space:nowrap}
td details{display:inline}
td summary{cursor:pointer;list-style:none;display:inline-block;border:1px solid var(--line);border-radius:6px;padding:1px 6px;margin-left:2px}
td details[open] summary{margin-bottom:2px}
td details a{margin-right:4px}footer{color:var(--dim);font-size:11px;text-align:center;padding:24px}
</style></head><body>
<header><div class="hrow">
  <div><h1>Portal Hub</h1><div class="sub" id="hostline">wykrywanie portali…</div></div>
  <div class="hrow"><a class="navbtn" href="/integrations">Integracje</a><a class="navbtn" href="/boot">Start &amp; Cron</a><button class="navbtn" id="gallery" onclick="openGallery()" title="Przeglądaj miniatury portali w siatce 2 kolumn">▣ Miniatury</button><input id="q" placeholder="Szukaj we wszystkich danych: nazwa, port, tytuł, VM, timer, proces, grupa… (/ — fokus, Esc — czyść)"><span class="qcount" id="qcount"></span>
  <button id="pause" title="Zatrzymaj automatyczne odświeżanie (stan zapamiętany)">❚❚ Pauza</button>
  <button id="refresh">Odśwież</button><span class="stamp" id="stamp"></span></div>
</div></header>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <symbol id="i-open" viewBox="0 0 16 16"><path d="M6 3H3v10h10v-3M9 3h4v4M13 3 7 9" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></symbol>
  <symbol id="i-restart" viewBox="0 0 16 16"><path d="M3.5 8a4.5 4.5 0 1 1 1.4 3.2M3.5 8V4.5M3.5 8H7" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></symbol>
  <symbol id="i-stop" viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1.2" fill="currentColor"/></symbol>
  <symbol id="i-start" viewBox="0 0 16 16"><path d="M5 3.5 12 8l-7 4.5z" fill="currentColor"/></symbol>
  <symbol id="i-docker" viewBox="0 0 16 16"><path d="M2 8h12v3a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3zM5 5h2v2H5zM8 5h2v2H8zM11 5h2v2h-2zM8 2h2v2H8z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/></symbol>
  <symbol id="i-locate" viewBox="0 0 16 16"><circle cx="8" cy="8" r="3.2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M8 1v3M8 12v3M1 8h3M12 8h3" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></symbol>
  <symbol id="i-image" viewBox="0 0 16 16"><rect x="2" y="3" width="12" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="6" cy="6.5" r="1.2" fill="currentColor"/><path d="M3 12l3.5-3.5L9 11l2-2 2 2" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></symbol>
  <symbol id="i-check" viewBox="0 0 16 16"><rect x="2.5" y="2.5" width="11" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M5 8.4 7.2 10.6 11.2 6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></symbol>
  <symbol id="i-lock" viewBox="0 0 16 16"><rect x="3.5" y="7" width="9" height="6.5" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M5.6 7V5.4a2.4 2.4 0 0 1 4.8 0V7" fill="none" stroke="currentColor" stroke-width="1.3"/></symbol>
  <symbol id="i-close" viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></symbol>
  <symbol id="i-cpu" viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/><rect x="6.5" y="6.5" width="3" height="3" fill="currentColor"/><path d="M6 1.5v2M10 1.5v2M6 12.5v2M10 12.5v2M1.5 6h2M1.5 10h2M12.5 6h2M12.5 10h2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></symbol>
  <symbol id="i-ram" viewBox="0 0 16 16"><rect x="1.5" y="5" width="13" height="6" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4 5V3.5M6.5 5V3.5M9.5 5V3.5M12 5V3.5M4 11v1.5M6.5 11v1.5M9.5 11v1.5M12 11v1.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></symbol>
  <symbol id="i-gpu" viewBox="0 0 16 16"><rect x="1.5" y="3.5" width="13" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="5.5" cy="8" r="1.8" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M9.5 6.5h3M9.5 9.5h2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></symbol>
  <symbol id="i-io" viewBox="0 0 16 16"><ellipse cx="8" cy="4" rx="5" ry="2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M3 8c0 1.1 2.2 2 5 2s5-.9 5-2" fill="none" stroke="currentColor" stroke-width="1.2"/></symbol>
  <symbol id="i-shield" viewBox="0 0 16 16"><path d="M8 2 3.5 3.8v4c0 3 2 5.2 4.5 6.2 2.5-1 4.5-3.2 4.5-6.2v-4z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></symbol>
</defs></svg>
<main id="app"><div class="empty">Ładowanie…</div></main>
<div id="lb" aria-hidden="true">
  <div class="lb-head"><b id="lb-title">Miniatury portali</b><span class="badge" id="lb-count">0</span>
    <span class="meta" id="lb-hint">klik w miniaturę = powiększ · Esc zamyka · ▸ otwiera stronę</span>
    <span class="ds-actions" style="margin-left:auto">
      <button onclick="refreshGallery()" title="Odśwież wszystkie miniatury">↻ Odśwież</button>
      <button class="x" onclick="closeGallery()" title="Zamknij (Esc)">✕</button>
    </span>
  </div>
  <div class="lb-selbar" id="lb-sel"></div>
  <div class="lb-grid" id="lb-grid"></div>
</div>
<div id="toast" class="toast"></div>
<footer>tylko odczyt · <span id="cadence">auto-odświeżanie 10 s</span> · próbki zasobów 10 s / okno 3 min · miniatury 10 min · Portal Hub 1.0<br>
<span id="trace" class="meta" title="Ostatnia akcja — trafia też do ?act=&amp;arg= w adresie">brak akcji</span></footer>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state=null; let q='';
const dot=p=>{if(!p||p.skipped)return 'idle'; if(p.ok)return 'ok'; if(p.status>=400)return 'warn'; return 'bad'};
const chip=(t,c='')=>`<span class="chip ${c}">${esc(t)}</span>`;
function card(p){const probe=p.probe||{};
  const title=probe.title&&probe.title!==p.name?`<div class="ttl" title="${esc(probe.title)}">${esc(probe.title)}</div>`:'';
  const badges=(p.lan?chip('LAN','lan'):'')+(p.scheme==='https'?chip('TLS','tls'):'')+(p.container?chip('docker:'+p.container,'dock'):'')+(p.process&&!p.container?chip(p.process):'');
  const links=p.urls.map(u=>`<a href="${esc(u.url)}" target="_blank" rel="noreferrer">${esc(u.label)}</a>`).join('');
  return `<div class="card" data-s="${esc((p.name+' '+p.port+' '+(probe.title||'')).toLowerCase())}">
    <div class="top"><div><div class="nm">${esc(p.name)} <span class="meta">:${p.port}</span></div>${title}</div><span class="dot ${dot(probe)}" title="${esc(probe.status||probe.error||'')}"></span></div>
    <div>${badges}</div><div class="links">${links}</div>
    <div class="meta">${probe.status?('HTTP '+probe.status+(probe.ms?' · '+probe.ms+' ms':'')):(probe.error?esc(probe.error):(p.kind==='svc'?'TCP':'brak odpowiedzi HTTP'))}</div></div>`}
function section(title,html){return `<h2>${esc(title)}</h2>${html}`}
const LAST={};const ALLOW={};
let PAUSED=false;try{PAUSED=localStorage.getItem('ph.paused')==='1'}catch(e){}
function setPaused(v){trace(v?'pause':'resume','');PAUSED=!!v;try{localStorage.setItem('ph.paused',PAUSED?'1':'0')}catch(e){}
  const b=document.getElementById('pause');if(b){b.classList.toggle('on',PAUSED);b.textContent=PAUSED?'▶ Wznów':'❚❚ Pauza'}
  const st=document.getElementById('stamp'),cd=document.getElementById('cadence');
  if(PAUSED){if(st)st.textContent='wstrzymane (❚❚ Pauza)';if(cd)cd.textContent='auto-odświeżanie wstrzymane'}
  else{if(st)st.textContent='wznawiam…';load()}}
function ensureEl(id,cls){let n=document.getElementById(id);
  if(!n){n=document.createElement('div');n.id=id;if(cls)n.className=cls;document.getElementById('app').appendChild(n)}
  return n}
function sectionFrozen(key){return !!(DS[key]&&DS[key].frozen)}
function resortAll(root){if(!root)return;root.querySelectorAll('table').forEach(t=>{const st=SORT[t.dataset.table];if(!st)return;
  const body=t.tBodies[0]||t;const rows=[...body.rows];
  const val=r=>{const c=r.cells[st.idx];if(!c)return {txt:'',num:null};const txt=c.innerText.replace(/\s+/g,' ').trim();
    const n=parseFloat(txt.replace(',','.').replace(/[^0-9.\-]/g,''));return {txt:txt,num:isNaN(n)?null:n}};
  rows.sort((a,b)=>{const A=val(a),B=val(b);const r=(A.num!==null&&B.num!==null)?A.num-B.num:A.txt.localeCompare(B.txt,'pl');return st.dir==='asc'?r:-r});
  rows.forEach(r=>body.appendChild(r))})}
function mount(key,html){const app=document.getElementById('app');if(!app)return;
  const id='sm-'+key;let el=document.getElementById(id);
  if(!html){if(el)el.remove();delete LAST[key];return}
  if(el&&!ALLOW[key]&&(LAST[key]===html||sectionFrozen(key))){app.appendChild(el);return}
  delete ALLOW[key];
  if(!el){el=document.createElement('div');el.id=id;el.className='sm'}
  el.innerHTML=html;LAST[key]=html;app.appendChild(el);
  resortAll(el);enhanceTables(el,key)}
function renderInto(id,html){const el=document.getElementById(id);if(!el)return;
  if(!ALLOW[id]&&sectionFrozen(id==='resources'?'res':id))return;
  delete ALLOW[id];
  if(LAST['#'+id]===html)return;LAST['#'+id]=html;el.innerHTML=html;resortAll(el);enhanceTables(el,id)}
const plu=(n,a,b,c)=>n===1?a:(n%10>=2&&n%10<=4&&(n%100<10||n%100>=20)?b:c);
function hit(){for(const f of arguments){if(String(f??'').toLowerCase().includes(q))return true}return false}
function hl(text){const s=esc(String(text??''));if(!q)return s;
  const safe=esc(q).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  try{return s.replace(new RegExp('('+safe+')','ig'),'<mark>$1</mark>')}catch(e){return s}}

function render(){
  if(!state)return; const s=state.system||{};
  const ph=document.querySelector('#app .empty');if(ph)ph.remove();
  const cd=document.getElementById('cadence');if(cd)cd.textContent=PAUSED?'auto-odświeżanie wstrzymane':'auto-odświeżanie 10 s';
  document.getElementById('hostline').textContent=[state.host.name,...state.host.ips.map(i=>i.ip+(i.kind==='tailscale'?' (ts)':''))].join(' · ')+' · '+state.host.url;
  const mem=s.memory||{},disk=s.disk||{},load=s.load||{},psi=s.psi||{};
  const tiles=[
    ['Load / CPU',`${load.load1??'?'} / ${load.cpus??'?'} <span class="meta">(${load.per_cpu??'?'}/CPU)</span>`],
    ['RAM',`${mem.used_percent??'?'}% <span class="meta">${mem.available_gib??'?'} GiB wolne</span>`],
    ['Swap',`${mem.swap_used_gib??'?'} / ${mem.swap_total_gib??'?'} GiB <span class="meta">${mem.swap_percent??'?'}%</span>`],
    ['Dysk',`${disk.free_gib??'?'} GiB wolne <span class="meta">${disk.used_percent??'?'}%</span>`],
    ['PSI CPU / IO',`${psi.cpu?.avg10??'?'}% / ${psi.io?.avg10??'?'}% <span class="meta">some avg10</span>`],
  ];
  if(s.gpu)tiles.push(['GPU',`${s.gpu.util}% · ${s.gpu.mem_used}/${s.gpu.mem_total} MiB <span class="meta">${s.gpu.temp}°C</span>`]);
  const alerts=[];
  if((mem.available_gib??99)<2)alerts.push('Mało wolnej pamięci (<2 GiB)');
  if((mem.swap_percent??0)>90)alerts.push('Swap > 90%');
  if((disk.free_gib??99)<10)alerts.push('Dysk: < 10 GiB wolnego');
  if((load.per_cpu??0)>2)alerts.push('Load > 2/CPU');
  if((psi.memory?.avg10??0)>10)alerts.push('PSI memory avg10 > 10%');
  const alertHtml=alerts.length?alerts.map(a=>`<div class="alert">${esc(a)}</div>`).join(''):'<div class="alert good">Brak alarmów hosta</div>';
  const problems=[...(s.failed||[]).map(u=>({problem:'failed: '+u})),
    ...(s.restart_loops||[]).map(l=>({problem:`restart loop: ${l.unit} (${l.restarts}×, ${l.scope})`}))]
    .filter(p=>hit(p.problem));
  const stateCell=r=>`<span class="dot ${r.dot}"></span> ${esc(r.state)}`;
  const CATDOT={gui:'ok',tui:'warn',api:'',ctl:'ok',service:'',raw:'idle'};
  const catCell=r=>`<span class="dot ${CATDOT[r.category]||''}" title="${esc(r.categoryLabel)}"></span> ${esc(r.categoryLabel)}`;
  const svcIsWeb=r=>r.web!==false;
  const svcButton=(r,a)=>{const label={restart:'↻ restart',stop:'■ stop',start:'▷ start','docker-restart':'↻ docker','docker-stop':'■ docker','docker-start':'▷ docker',locate:'⛶ grupa'}[a]||a;
    if(!canAct(r,a))return `<button class="vmbtn" disabled title="jednostka systemowa: uruchom z hosta 127.0.0.1:18880 lub ustaw PORTALHUB_TOKEN">⛨ ${label}</button>`;
    return `<button class="vmbtn" title="${esc(a)}${r.unit?' ('+r.unit+')':''}" onclick="svcAction(${r.port},'${a}')">${label}</button>`};
  const svcAcciones=r=>(r.actions||[]).filter(a=>a!=='open').map(a=>svcButton(r,a)).join(' ')||'<span class="meta">brak</span>';
  const svcCols=[
    {key:'category',label:'Kategoria',html:catCell},
    {key:'name',label:'Usługa',html:r=>`<b>${esc(r.name)}</b><div class="meta">rodzina: ${esc(r.family)}${r.unit?' · '+esc(r.unit):''}${r.cgroup&&!r.unit?' · '+esc(r.cgroup.split('/').pop()):''}</div>`},
    {key:'port',label:'Port'},
    {key:'state',label:'Status',html:r=>{const pr=r.probe||{};
      if(r.stopped)return `<span class="dot bad" title="kontener zatrzymany — port nie nasłuchuje"></span> zatrzymany<div class="meta">${esc(r.process||'')}</div>`;
      if(!svcIsWeb(r))return `<span class="dot idle" title="port TCP nasłuchuje — HTTP nie jest tu oczekiwany"></span> TCP<div class="meta">${esc(r.process||r.container||'')}</div>`;
      return `${stateCell({dot:dot(pr),state:pr.status?('HTTP '+pr.status):(pr.error||'brak HTTP')})}<div class="meta">${esc(pr.title||'')}</div>`}},
    {key:'proc',label:'Proces / kontener',html:r=>esc(r.container||r.process||'—')},
    {key:'usage',label:'Zużycie CPU / RAM / IO / GPU',html:r=>usageLine(r)},
    {key:'actions',label:'Akcje',html:r=>svcAcciones(r)},
    {key:'links',label:'Otwórz',html:r=>{const us=r.urls||[];if(!us.length)return '—';const rest=us.slice(1);
      return `<a href="${esc(us[0].url)}" target="_blank" rel="noreferrer">${esc(us[0].label)}</a>`+(rest.length?` <details><summary class="meta">+${rest.length}</summary>${rest.map(u=>`<a href="${esc(u.url)}" target="_blank" rel="noreferrer">${esc(u.label)}</a>`).join('')}</details>`:'')}},
    {key:'thumb',label:'Podgląd',html:r=>!r.thumb||!r.thumb.key?'—':(thumbKnown(r)?`<img class="thumb" loading="lazy" alt="podgląd ${esc(r.name)}" title="Kliknij, aby powiększyć (siatka 2 kolumn)" src="/thumb/${esc(r.thumb.key)}.png" data-url="${esc(r.thumb.url)}" onclick="openGallery(${r.port})" onerror="thumbAsk(this)">`:`<button class="thumb-ask" data-url="${esc(r.thumb.url)}" onclick="thumbAsk(this)" title="Pobierz podgląd (cache 10 min)">▣ podgląd</button>`)}];
  const svcAll=(state.services&&state.services.rows)||[];
  const svcCats=(state.services&&state.services.categories)||[];
  const svcSel=(DS.svc&&DS.svc.cat)||'';
  const svcProblem=r=>['warn','bad'].includes(dot(r.probe||{}));
  const svcGroup=(DS.svc&&DS.svc.group)||'category';
  const svcCatOrder={};svcCats.forEach((c,i)=>svcCatOrder[c.id]=i);
  const STATUS_RANK={bad:0,warn:1,idle:2,ok:3};
  const svcRank=r=>svcGroup==='family'?(r.family||'?')
    :(svcGroup==='status'?String(STATUS_RANK[dot(r.probe||{})]??9):String(svcCatOrder[r.category]??9));
  const svcRows=svcAll.filter(r=>(!svcSel||(svcSel==='problems'?svcProblem(r):r.category===svcSel))&&hit(r.name,r.family,r.port,r.process||'',r.container||'',r.categoryLabel,r.unit||''))
    .slice().sort((a,b)=>String(svcRank(a)).localeCompare(String(svcRank(b)),'pl')||a.port-b.port);
  const svcWeb=svcRows.filter(svcIsWeb);
  const svcBad=svcWeb.filter(r=>dot(r.probe||{})==='bad').length;
  const svcWarn=svcWeb.filter(r=>dot(r.probe||{})==='warn').length;
  const svcChips=[{id:'',label:'Wszystkie',count:svcAll.length},
    {id:'problems',label:'tylko problemy',count:svcAll.filter(svcProblem).length}].concat(svcCats)
    .map(c=>`<button class="mtab${svcSel===c.id?' on':''}" onclick="dsCat('svc','${esc(c.id)}')">${esc(c.label)} ${c.count}</button>`).join('');
  const svcHtml=(q&&!svcRows.length)?'':dsRender('svc','Katalog usług — jedna tabela, bez duplikatów',svcRows,svcCols,
    {toolbar:`<div class="links" style="margin:0 0 8px">${svcChips}`+
      hostUsage()+      `<span class="meta" style="margin-left:10px">grupuj:</span>`+
      `<select onchange="dsGroup('svc',this.value)">`+
      [['category','kategoria'],['family','rodzina produktu'],['status','status']]
        .map(([v,l])=>`<option value="${v}"${svcGroup===v?' selected':''}>${l}</option>`).join('')+`</select></div>`,
     status:{cls:(svcBad+svcWarn)?'warn':'ok',
       text:`${svcRows.length} usług · ${svcWeb.length} web · ${svcBad+svcWarn?`${svcBad+svcWarn} problemów (${svcWarn} 4xx/5xx, ${svcBad} brak odpowiedzi)`:'każda usługa web odpowiada'}`}});

  const subs=(state.subdomains||[]).filter(r=>!r.name.includes('*')&&hit(r.name,r.ip)).slice(0,120)
    .map(r=>({name:r.name,ip:r.ip,dot:dot(r.probe),state:r.probe&&r.probe.status?('HTTP '+r.probe.status):'—',
      links:`<a href="http://${esc(r.name)}/" target="_blank">http</a> · <a href="https://${esc(r.name)}/" target="_blank">https</a>`}));
  const subHtml=(q&&!subs.length)?'':dsRender('sub','Subdomeny i nazwy lokalne',subs,
    [{key:'name',label:'Nazwa'},{key:'ip',label:'IP'},{key:'state',label:'Status',html:stateCell},{key:'links',label:'Otwórz',html:r=>r.links}]);
  const vms=((state.vms&&state.vms.items)||[]).filter(v=>hit(v.name,v.id,v.state||'',v.status_detail||''));
  const vmErr=state.vms&&state.vms.error?`<div class="alert">willmux: ${esc(state.vms.error)}</div>`:'';
  const vmActions=r=>(r.actions||[]).map(a=>`<button class="vmbtn" onclick="vmAction('${esc(r.id)}','${esc(a)}')">${esc(a)}</button>`).join(' ');
  const vmHtml=(q&&!vms.length&&!vmErr)?'':vmErr+dsRender('vms','VMs (willmux)',vms,
    [{key:'name',label:'VM',html:r=>`<b>${esc(r.name)}</b><div class="meta">${esc(r.id)}</div>`},
     {key:'kind',label:'Typ'},
     {key:'state',label:'Stan',html:r=>`<span class="dot ${r.state==='running'?'ok':'idle'}"></span> ${esc(r.state||'?')}<div class="meta">${esc(r.status_detail||'')}</div>`},
     {key:'cpu',label:'CPU / RAM',html:r=>esc((r.cpu_pct||'—')+' · '+(r.mem_usage||'—'))},
     {key:'vnc',label:'Podgląd',html:r=>(r.novnc_url?`<a href="${esc(r.novnc_url)}" target="_blank" rel="noreferrer">VNC</a>`:'')}],
    {actions:vmActions,status:vms.length?{cls:'ok',text:vms.filter(v=>v.state==='running').length+' running'}:{text:'brak danych'}});
  const probHtml=(q&&!problems.length)?'':dsRender('prob','Problemy',problems,[{key:'problem',label:'Problem'}],
    problems.length?{status:{cls:'bad',text:problems.length+' problemów'}}:{status:{cls:'ok',text:'brak'}});
  const timerRows=(s.timers||[]).filter(t=>hit(t.raw)).map(t=>({timer:t.raw}));
  const timerHtml=(q&&!timerRows.length)?'':dsRender('timers','Timery user (najbliższe)',timerRows,[{key:'timer',label:'Timer'}],{mode:'json'});
  const topRows=(s.top||[]).filter(t=>hit(t.comm)).map(t=>({comm:t.comm,cpu:t.cpu,mem:t.mem}));
  const topHtml=(q&&!topRows.length)?'':dsRender('top','Top procesy (CPU)',topRows,
    [{key:'comm',label:'Proces'},{key:'cpu',label:'CPU %'},{key:'mem',label:'RAM %'}],{mode:'panels'});
  const ur=s.uribus?`<span class="meta">uribus: ${s.uribus.handlers} handlerów</span>`:'';
  const closedCount=Object.keys(DS).filter(k=>DS[k]&&DS[k].closed).length;
  const groups=(RES&&RES.groups)||[];
  const foundCats=!q?[]:[
    ['Usługi',svcAll.filter(p=>hit(p.name,p.family,p.port,p.process||'',p.container||'',p.categoryLabel)).map(p=>`<a href="${esc(p.url||'#')}" target="_blank" rel="noreferrer">${hl(p.name)}</a> <span class="meta">:${esc(p.port)} ${esc(p.categoryLabel)}</span>`)],
    ['VMs',vms.map(v=>`${hl(v.name)} <span class="meta">${esc(v.id)} · ${esc(v.state||'?')}</span>`)],
    ['Problemy',problems.map(p=>hl(p.problem))],
    ['Urubus (zdarzenia)',((UB&&UB.events)||[]).filter(e2=>hit(e2.actor,e2.action,e2.summary,e2.kind,e2.status,e2.repository)).slice(0,40)
      .map(e2=>`${hl(e2.actor)} <span class="meta">${esc(e2.status)} · ${esc(e2.action)}</span>`)],
    ['Subdomeny',(state.subdomains||[]).filter(r=>hit(r.name,r.ip)).map(r=>hl(r.name))],
    ['Timery',timerRows.map(t=>`<span class="meta">${hl(t.timer)}</span>`)],
    ['Top procesy',topRows.map(t=>`${hl(t.comm)} <span class="meta">${esc(t.cpu)}% CPU</span>`)],
    ['Grupy zasobów',groups.filter(g=>hit(g.label||g.name,g.name,g.guidance||'',g.importance))
      .map(g=>`${hl(g.label||g.name)} <span class="meta">${esc(g.importance||'?')} · ${(g.swapMiB||0).toFixed(1)} MiB</span>`)],
  ].filter(([,hits])=>hits.length);
  const foundTotal=foundCats.reduce((a,[,h])=>a+h.length,0);
  const foundHtml=q?dsRender('found',`Wyniki „${q}” — ${foundTotal} ${plu(foundTotal,'trafienie','trafienia','trafień')} w ${foundCats.length} ${foundCats.length===1?'kategorii':'kategoriach'}`,
    foundCats.map(([cat,hits])=>({category:cat,n:hits.length,hits:`<ul class="found-list">${hits.map(h=>`<li>${h}</li>`).join('')}</ul>`})),
    [{key:'category',label:'Kategoria',html:r=>`<b>${esc(r.category)}</b>`},{key:'n',label:'Trafień'},{key:'hits',label:'Elementy',html:r=>r.hits}],
    {mode:'panels',status:{cls:foundTotal?'ok':'bad',text:foundTotal+' '+plu(foundTotal,'trafienie','trafienia','trafień')}}):'';
  const qc=document.getElementById('qcount');
  if(qc)qc.innerHTML=q?`<b>${foundTotal}</b> ${plu(foundTotal,'trafienie','trafienia','trafień')}`:'';
  mount('tiles',`<div class="tiles">${tiles.map(([k,v])=>`<div class="tile"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`).join('')}</div>`);
  mount('alerts',alertHtml);
  mount('notify',notifyHtml());
  document.getElementById('app').appendChild(ensureEl('chart'));
  document.getElementById('app').appendChild(ensureEl('resources'));
  mount('closed',closedCount?`<div class="links" style="margin:10px 0"><button onclick="dsRestore()">Pokaż zamknięte sekcje (${closedCount})</button><span class="meta">sekcje odświeżają się niezależnie; ⏸ zamraża jedną sekcję</span></div>`:'');
  mount('found',foundHtml);
  mount('vms',vmHtml);mount('prob',probHtml);mount('svc',svcHtml);mount('uribus',ubHtml());mount('sub',subHtml);
  mount('timers',timerHtml);mount('top',topHtml);
  mount('meta',`<div class="meta" style="margin-top:10px">${ur}${q?` · filtr aktywny: sekcje bez trafień są ukryte`:''}</div>`);
  const stEl=document.getElementById('stamp');
  if(stEl)stEl.textContent=PAUSED?'wstrzymane (❚❚ Pauza)':'akt. '+state.generated_at;
}
let CAPS={loopback:true,localNetwork:true,canUserActions:true,canSystemActions:true};
async function loadCaps(){try{const r=await fetch('/api/whoami',{cache:'no-store'});if(r.ok)CAPS=await r.json()}catch(e){}}
const canAct=(r,a)=>!(r&&r.scope==='system'&&!CAPS.canSystemActions&&a!=='docker-restart'&&a!=='docker-stop'&&a!=='locate');
let ALERTS=null;
async function loadAlerts(){try{const r=await fetch('/api/alerts',{cache:'no-store'});ALERTS=await r.json()}catch(e){ALERTS=null}checkVoice()}
const VOICESET=new Set();
function voiceOn(){try{return localStorage.getItem('ph.voice')==='1'}catch(e){return false}}
function toggleVoice(){const on=!voiceOn();trace('voice',on?'on':'off');try{localStorage.setItem('ph.voice',on?'1':'0')}catch(e){}
  if(on){beep();say('Powiadomienia głosowe włączone.')}render()}
function say(text){if(!voiceOn())return;try{const u=new SpeechSynthesisUtterance(text);u.lang='pl-PL';u.rate=0.97;
  const v=(speechSynthesis.getVoices()||[]).find(x=>String(x.lang||'').toLowerCase().startsWith('pl'));if(v)u.voice=v;
  speechSynthesis.cancel();speechSynthesis.speak(u)}catch(e){}}
function beep(){try{const C=window.AudioContext||window.webkitAudioContext;if(!C)return;
  const ctx=window.__phac||(window.__phac=new C());if(ctx.state==='suspended')ctx.resume();
  const o=ctx.createOscillator(),g=ctx.createGain();o.type='sine';o.frequency.value=880;
  g.gain.value=0.07;o.connect(g);g.connect(ctx.destination);o.start();
  setTimeout(()=>{try{o.stop()}catch(e){}},260)}catch(e){}}
function checkVoice(){const codes=((ALERTS&&ALERTS.alerts)||[]).map(a=>a.code);
  const fresh=codes.filter(c=>!VOICESET.has(c));
  codes.forEach(c=>VOICESET.add(c));
  if(!voiceOn()||!fresh.length)return;
  beep();
  const said=((ALERTS&&ALERTS.alerts)||[]).filter(a=>fresh.includes(a.code)).slice(0,3).map(a=>a.speech||a.title);
  say(said.join(' '))}
async function alertAction(path,body){trace('alert',path.replace('/api/alerts/','')+((body&&body.dryRun)?':dry':''));try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
  const j=await r.json();
  if(path.includes('test'))alert('Kanały:\n'+((j.channels||[]).map(c=>c.channel+' = '+c.state+(c.reason?' ('+c.reason+')':'')).join('\n')||j.error||'brak'));
  else if(path.includes('check'))alert('Aktywne: '+((j.active||[]).join(', ')||'brak')+'\nWysłano: '+((j.notifications||[]).length));
  await loadAlerts();render()}catch(e){alert('błąd: '+e)}}
function usageLine(r){const u=r.usage||{};
  const num=v=>v==null?'—':(Math.round(v*10)/10);
  const bits=[
    `<span class="um" title="CPU tego procesu (10 s) · host: ${esc((((state&&state.system)||{}).load||{}).per_cpu||'?')}/CPU">${icon('cpu')}${num(u.cpu)}%</span>`,
    `<span class="um" title="RAM procesu (RSS) · host: ${esc((((state&&state.system)||{}).memory||{}).used_percent||'?')}%">${icon('ram')}${u.rssMiB==null?'—':Math.round(u.rssMiB)+' MiB'}</span>`,
    `<span class="um" title="dysk: odczyt / zapis w ciągu ostatnich 10 s">${icon('io')}${u.readMBs==null?'—':num(u.readMBs)+'/'+num(u.writeMBs)+' MB/s'}</span>`,
    `<span class="um" title="${r.container?'GPU: docker stats nie podaje pamieci GPU kontenera':'pamiec GPU procesu (nvidia-smi)'} · karta: ${esc((((state&&state.system)||{}).gpu||{}).util??'?')}%">${icon('gpu')}${u.gpuMiB==null?'—':Math.round(u.gpuMiB)+' MiB'}</span>`];
  if(!r.usage)return '<span class="meta">brak pomiaru — proces innego użytkownika (właściciel portu nie jest widoczny)</span>';
  return bits.join(' ')}
function hostUsage(){const sys=(state&&state.system)||{};const m=sys.memory||{},l=sys.load||{},g=sys.gpu||{};
  const last=(HIST&&HIST.samples&&HIST.samples.length)?HIST.samples[HIST.samples.length-1]:{};
  const io=((state&&state.system)||{}).psi&&sys.psi.io?sys.psi.io.avg10:null;
  return `<span class="meta" style="margin-left:10px" title="cała maszyna — kontekst dla wartości przy usługach">host:</span>`+
    ` <span class="um" title="CPU hosta (ostatnia próbka)">${icon('cpu')}${last.cpu==null?'—':last.cpu+'%'}</span>`+
    ` <span class="um" title="RAM hosta">${icon('ram')}${m.used_percent==null?'—':m.used_percent+'%'}</span>`+
    ` <span class="um" title="swap hosta">${icon('ram')}swap ${m.swap_percent==null?'—':m.swap_percent+'%'}</span>`+
    ` <span class="um" title="GPU hosta">${icon('gpu')}${g.util==null?'—':g.util+'%'}</span>`+
    ` <span class="um" title="PSI io avg10 — czy procesy czekają na dysk">${icon('io')}${io==null?'—':io+'%'}</span> `}
function notifyHtml(){if(!ALERTS)return '';
  const al=ALERTS.alerts||[],ch=ALERTS.channels||{},hist=(ALERTS.history||[]).slice(-5);
  const BAND_FIELDS=[['swap_percent','swap'],['available_gib','wolna RAM'],['disk_free_gib','dysk'],['load_per_cpu','load/CPU'],['psi_memory_avg10','PSI']];
  const bandFields=()=>{const hy=ALERTS.hysteresis||{};
    return BAND_FIELDS.map(([key,label])=>`<label class="meta" style="display:inline-flex;gap:4px;align-items:center">${esc(label)} `+
      `<input type="number" min="0" max="100" step="1" id="hyst-${esc(key)}" value="${esc(String(hy[key]!=null?hy[key]:ALERTS.hysteresisPercent))}" style="width:64px">%</label>`).join(' ')};
  window.bandFields=bandFields;
  const cols=[{key:'title',label:'Warunek',html:r=>`<b>${esc(r.title)}</b><div class="meta">${esc(r.code)}</div>`},
    {key:'detail',label:'Szczegóły'},{key:'value',label:'Wartość',html:r=>`<b>${esc(String(r.value))}${esc(r.unit)}</b>`},
    {key:'threshold',label:'Próg',html:r=>esc(String(r.threshold)+r.unit)},
    {key:'band',label:'Pasmo histerezy',html:r=>`${esc(String(r.hysteresisPercent!=null?r.hysteresisPercent:'—'))}%<div class="meta">±${esc(String(r.band!=null?r.band:'—'))}${esc(r.unit||'')}</div>`},
    {key:'severity',label:'Waga',html:r=>`<span class="badge ${r.severity==='bad'?'bad':'warn'}">${esc(r.severity)}</span>`}];
  const sec=dsRender('notify',`Alerty zasobów — ${al.length?al.length+' aktywnych':'wszystko w normie'}`,al,cols,
    al.length?{status:{cls:'bad',text:al.length+' alertów'}}:{status:{cls:'ok',text:'brak alertów'}});
  const badge=(x,label)=>`<span class="badge ${x.ready&&x.enabled?'ok':(x.enabled?'warn':'')}">${esc(label)}: ${x.enabled?(x.ready?'gotowy':'niegotowy'):'wyłączony'}</span>`;
  const cfg=`<section class="ds" id="ds-notifycfg"><div class="ds-head"><b>Kanały powiadomień</b>
    <span class="badge ${voiceOn()?'ok':''}">dźwięk w karcie: ${voiceOn()?'wł.':'wył.'}</span></div><div class="ds-body">
    <div class="links" style="margin:8px 0">
      <button onclick="toggleVoice()">${voiceOn()?'Wyłącz dźwięk w tej karcie':'Włącz dźwięk w tej karcie'}</button>
      <button onclick="alertAction('/api/alerts/test')">Test powiadomień</button>
      <button onclick="alertAction('/api/alerts/check',{dryRun:false})">Sprawdź teraz</button>
      <span class="meta">próg głosu: ${esc((ch.voice||{}).minSeverity||'warn')} · powtórka co ${esc(ALERTS.renotifySeconds)}s</span>
    </div>
    <div class="links" style="margin:8px 0">
      ${badge(ch.voice||{},'głos (serwer)')}${badge(ch.desktop||{},'pulpit')}${badge(ch.email||{},'e-mail')}
      <span class="meta">${esc((ch.voice||{}).via||'brak spd-say/espeak-ng')}</span>
    </div>
    <div class="links" style="margin:8px 0">
      <input id="alert-email" type="email" placeholder="adres e-mail do alertów" value="${esc((ch.email||{}).to||'')}" style="min-width:280px">
      <button onclick="saveAlertEmail()">Zapisz adres e-mail</button>
      <span class="meta">${(ch.email&&ch.email.ready)?('wyśle na '+esc(ch.email.to||'')):esc((ch.email||{}).reason||'SMTP nie skonfigurowany')}</span>
    </div>
    <div class="meta">progi: swap ${esc(ALERTS.thresholds.swap_percent)}% · wolna RAM ${esc(ALERTS.thresholds.available_gib)} GiB · dysk ${esc(ALERTS.thresholds.disk_free_gib)} GiB · load ${esc(ALERTS.thresholds.load_per_cpu)}/CPU · PSI ${esc(ALERTS.thresholds.psi_memory_avg10)}%</div>
    <div class="links" style="margin:8px 0">${bandFields()}<button onclick="saveBands()">Zapisz pasma</button>
      <span class="meta">pasmo = o ile wartość musi wrócić za próg, żeby alert wygasł (domyślnie ${esc(ALERTS.hysteresisPercent)}%)</span></div>
    ${hist.length?`<div class="meta" style="margin-top:6px">ostatnie wysyłki: ${hist.map(h=>esc(h.at||'')+' ('+((h.channels||[]).map(c=>c.channel).join(','))+')').join(' · ')}</div>`:''}
    </div></section>`;
  return sec+cfg;}
async function saveAlertEmail(){trace('alert-email',(document.getElementById('alert-email')||{}).value||'');const el=document.getElementById('alert-email');const to=((el&&el.value)||'').trim();
  try{const r=await fetch('/api/alerts/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({patch:{email:{enabled:!!to,to:to}}})});
    const j=await r.json();if(!j.ok)alert(j.error||'nie zapisano');await loadAlerts();render()}catch(e){alert('błąd: '+e)}}
async function saveBands(){const keys=['swap_percent','available_gib','disk_free_gib','load_per_cpu','psi_memory_avg10'];
  const bands={};keys.forEach(k=>{const el=document.getElementById('hyst-'+k);if(el&&el.value!=='')bands[k]=Number(el.value)});
  trace('alert-bands',JSON.stringify(bands));
  try{const r=await fetch('/api/alerts/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({patch:{hysteresis:bands}})});
    const j=await r.json();
    if(!j.ok){alert(j.error||'nie zapisano');return}
    await loadAlerts();render()}catch(e){alert('błąd: '+e)}}

let VISIBLE=true;
document.addEventListener('visibilitychange',()=>{VISIBLE=!document.hidden;
  if(VISIBLE){load();thumbRefresh()}});
async function load(force){if((PAUSED||!VISIBLE)&&!force){
  const st=document.getElementById('stamp');
  if(st)st.textContent=PAUSED?'wstrzymane (❚❚ Pauza)':'karta w tle — odświeżanie wstrzymane';
  return}
  try{const r=await fetch('/api/state',{cache:'no-store'});state=await r.json();render();loadResources();loadChart();loadAlerts();loadCaps();loadUribus()}
  catch(e){document.getElementById('stamp').textContent='błąd: '+e}}
const qEl=document.getElementById('q');let qTimer=null;
qEl.addEventListener('input',e=>{q=e.target.value.trim().toLowerCase();trace('search',q||'(puste)');
  clearTimeout(qTimer);qTimer=setTimeout(()=>{syncUrl();render();loadResources()},120)});
qEl.addEventListener('keydown',e=>{if(e.key==='Escape'){e.target.value='';q='';syncUrl();render();loadResources();e.target.blur()}});
document.addEventListener('keydown',e=>{if(e.key==='/'&&document.activeElement!==qEl&&!/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)){e.preventDefault();qEl.focus();qEl.select()}});
const pzBtn=document.getElementById('pause');
pzBtn.classList.toggle('on',PAUSED);pzBtn.textContent=PAUSED?'▶ Wznów':'❚❚ Pauza';
pzBtn.addEventListener('click',()=>setPaused(!PAUSED));
document.getElementById('refresh').addEventListener('click',()=>{trace('refresh','');load(true)});
async function vmAction(id,action){trace('vm:'+action,id);
  try{const r=await fetch('/api/vms/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,action})});
    const j=await r.json();toast('vm '+action+' '+id+(j.ok?'':' — '+(j.error||'blad')),{cls:j.ok?'ok':'bad'});load()}
  catch(e){toast('blad: '+e,{cls:'bad'})}}
let RES=null;
const DS={};
try{Object.assign(DS,JSON.parse(localStorage.getItem('ph.ds')||'{}'))}catch(e){}
function dsSave(){try{localStorage.setItem('ph.ds',JSON.stringify(DS))}catch(e){}}
function dsMode(key,m){trace('mode',key+':'+m);DS[key]=Object.assign(DS[key]||{},{mode:m});dsSave();render();if(key==='res')loadResources()}
function dsClose(key){trace('close',key);DS[key]=Object.assign(DS[key]||{},{closed:true});dsSave();render();if(key==='res')loadResources()}
function dsRestore(){trace('restore','wszystkie');Object.keys(DS).forEach(k=>{if(DS[k]&&DS[k].closed)DS[k].closed=false});dsSave();render();loadResources()}
function syncUrl(){try{const u=new URL(location.href);const put=(k,v)=>{if(v)u.searchParams.set(k,v);else u.searchParams.delete(k)};
  put('q',q);put('cat',(DS.svc&&DS.svc.cat)||'');put('group',(DS.svc&&DS.svc.group)||'');
  put('act',TRACE.act);put('arg',TRACE.arg);
  put('view',GRID.open?'grid':'');put('grid',GRID.focus?String(GRID.focus):'');
  history.replaceState(null,'',u)}catch(e){}}
const TRACE={act:'',arg:'',at:'',n:0};
const GRID={open:false,focus:null};
const gridLabel=()=>{const cat=(DS.svc&&DS.svc.cat)||'';
  const cats=(state&&state.services&&state.services.categories)||[];
  const hit=cats.find(c=>c.id===cat);
  const name=cat?(cat==='problems'?'tylko problemy':(hit?hit.label:cat)):'wszystkie usługi';
  return 'siatka: '+name+' · 2 kolumny'}
window.__phTrace=()=>Object.assign({},TRACE);
function trace(act,arg){TRACE.act=String(act||'');TRACE.arg=arg==null?'':String(arg);
  TRACE.at=new Date().toLocaleTimeString('pl-PL');TRACE.n++;syncUrl();paintTrace()}
function paintTrace(){const el=document.getElementById('trace');if(!el)return;
  el.textContent=TRACE.act?`akcja: ${TRACE.act}${TRACE.arg?' '+TRACE.arg:''} · ${TRACE.at} · #${TRACE.n}`:'brak akcji'}
function readUrl(){try{const prm=new URLSearchParams(location.search);
  q=(prm.get('q')||'').trim().toLowerCase();
  const cat=prm.get('cat')||'',group=prm.get('group')||'';
  if(cat||group)DS.svc=Object.assign(DS.svc||{},{cat:cat,group:group||'category'});
  if(q){const el=document.getElementById('q');if(el)el.value=q}
  TRACE.act=prm.get('act')||'';TRACE.arg=prm.get('arg')||'';
  const view=prm.get('view')||'',grid=prm.get('grid')||'';
  if(view==='grid'||TRACE.act==='gallery'){GRID.open=true}
  if(grid)GRID.focus=grid;
  paintTrace()}catch(e){}}
readUrl();
const UNDO={inverse:{stop:'start',start:'stop','docker-stop':'docker-start','docker-start':'docker-stop',restart:'restart','docker-restart':'docker-restart'},timer:null,pending:null};
function toast(text,opts){opts=opts||{};const el=document.getElementById('toast');if(!el)return;
  clearTimeout(UNDO.timer);
  const undo=(opts.undo&&UNDO.inverse[opts.undo.action])
    ?`<button class="toast-undo" onclick="toastUndo()">cofnij ${esc(opts.undo.action)} (5)</button>`:'';
  el.className='toast on '+(opts.cls||'');
  el.innerHTML=`<span class="toast-text">${esc(text)}</span>${undo}<button class="toast-x" title="Zamknij" onclick="toastHide()">✕</button>`;
  UNDO.pending=opts.undo||null;UNDO.deadline=Date.now()+5000;
  const tick=()=>{const left=Math.ceil((UNDO.deadline-Date.now())/1000);const b=el.querySelector('.toast-undo');
    if(left>0){if(b)b.textContent=`cofnij ${opts.undo.action} (${left})`;UNDO.timer=setTimeout(tick,250)}
    else toastHide()};
  UNDO.timer=opts.undo?setTimeout(tick,250):setTimeout(()=>toastHide(),5000)}
function toastHide(){clearTimeout(UNDO.timer);const el=document.getElementById('toast');
  if(el){el.className='toast';el.innerHTML=''}UNDO.pending=null}
async function toastUndo(){const p=UNDO.pending;if(!p)return;toastHide();
  const inverse=UNDO.inverse[p.action];if(!inverse)return;
  trace('undo',p.port+':'+inverse);
  try{const r=await fetch('/api/services/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({port:p.port,action:inverse,confirm:true})});
    const j=await r.json();
    toast(j.ok?`przywrocono: ${inverse} #${p.port} ${p.name||''}`:`nie udalo sie cofnac: ${j.code||''} ${j.error||''}`,{cls:j.ok?'ok':'bad'});
    await load();if(document.getElementById('lb').classList.contains('on'))drawGallery()
  }catch(e){toast('blad cofania: '+e,{cls:'bad'})}}
function dsCat(key,cat){trace('filter',key+':'+(cat||'all'));DS[key]=Object.assign(DS[key]||{},{cat:cat});dsSave();LAST[key]=null;syncUrl();render()}
function dsGroup(key,group){trace('group',group);DS[key]=Object.assign(DS[key]||{},{group:group});dsSave();LAST[key]=null;syncUrl();render()}
async function svcAction(port,action){trace('svc:'+action,String(port));
  // the click IS the confirmation; the five second undo is the safety net
  try{const r=await fetch('/api/services/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({port:port,action:action,confirm:true})});
    const j=await r.json();
    if(action==='open'){if(j.url)window.open(j.url,'_blank','noreferrer');return}
    if(action==='locate'){if(j.ok)openResourcesGroup(j.group);else toast(j.code?j.code+': '+(j.error||'brak grupy'):'brak grupy',{cls:'bad'});return}
    if(!j.ok){
      const hint=(j.code==='PORTALHUB-CONTROL-001')
        ?' — ta akcja wymaga hosta (127.0.0.1:18880) albo naglowka X-Portalhub-Token':'';
      toast((j.code?j.code+': ':'blad: ')+(j.error||'odmowa')+hint,{cls:'bad'});return}
    toast(`wykonano: ${action} #${port} ${j.unit||j.container||''}`,{cls:'ok',undo:{port:port,action:action,name:j.unit||j.container||''}});
    await load();if(document.getElementById('lb').classList.contains('on'))drawGallery()
  }catch(e){toast('blad: '+e,{cls:'bad'})}}
function openResourcesGroup(id){if(!id)return;const el=document.getElementById('ds-res');if(!el)return;
  el.scrollIntoView({block:'start'});el.querySelectorAll('.rsel').forEach(c=>{c.checked=c.value===id});
  if(!document.getElementById('ds-res'))return}
function dsFreeze(key){trace(sectionFrozen(key)?'unfreeze':'freeze',key);DS[key]=Object.assign(DS[key]||{},{frozen:!sectionFrozen(key)});dsSave();LAST[key]=null;LAST['#'+key]=null;ALLOW[key]=true;ALLOW[key==='res'?'resources':key]=true;render();if(key==='res')loadResources()}
const MODES=[['table','Tabela'],['panels','Panele'],['json','JSON']];
function dsRender(key,title,rows,cols,opts){opts=opts||{};const st=DS[key]||{};if(st.closed)return '';
  const mode=st.mode||opts.mode||'table';
  const status=opts.status?`<span class="badge ${opts.status.cls||''}" title="${esc(opts.status.title||'')}">${esc(opts.status.text)}</span>`:'';
  const switcher=MODES.map(([m,label])=>`<button class="mtab${m===mode?' on':''}" onclick="dsMode('${key}','${m}')">${label}</button>`).join('');
  const frozen=!!(DS[key]&&DS[key].frozen);
  const toolbar=opts.toolbar||'';
  let body;
  if(mode==='json'){body=`<pre class="ds-json">${esc(JSON.stringify(rows,null,2))}</pre>`}
  else if(mode==='panels'){body=`<div class="grid">${rows.map(r=>`<div class="card"><div class="nm">${esc(String(r[cols[0].key]??''))}</div>${cols.slice(1).map(c=>`<div class="meta">${esc(c.label)}: ${c.html?c.html(r):esc(String(r[c.key]??'—'))}</div>`).join('')}${opts.actions?`<div class="links">${opts.actions(r)}</div>`:''}</div>`).join('')||'<div class="empty">brak rekordów</div>'}</div>`}
  else{body=`<table class="dt"><thead><tr>${cols.map(c=>`<th>${esc(c.label)}</th>`).join('')}${opts.actions?'<th>Akcje</th>':''}</tr></thead><tbody>${rows.map(r=>`<tr${opts.rowAttr?' '+opts.rowAttr(r):''}>${cols.map(c=>`<td>${c.html?c.html(r):esc(String(r[c.key]??'—'))}</td>`).join('')}${opts.actions?`<td>${opts.actions(r)}</td>`:''}</tr>`).join('')||`<tr><td colspan="${cols.length+1}" class="empty">brak rekordów</td></tr>`}</tbody></table>`}
  return `<section class="ds" id="ds-${key}"><div class="ds-head"><b>${esc(title)}</b><span class="badge" title="rekordy">${rows.length}</span>${status}${frozen?'<span class="badge warn" title="sekcja zamrożona — dane nie odświeżają się">zamrożona</span>':''}<span class="ds-actions">${switcher}<button class="fz${frozen?' on':''}" title="${frozen?'Wznów odświeżanie tej sekcji':'Zamróź tę sekcję (bez odświeżania)'}" onclick="dsFreeze('${key}')">${frozen?'▶':'❚❚'}</button><button class="x" title="Zamknij tę sekcję" onclick="dsClose('${key}')">✕</button></span></div><div class="ds-body">${toolbar}${body}</div></section>`;}
const THUMB_ASKED={};
let THUMBS={};
const thumbKnown=r=>{const t=THUMBS[r.thumb.url]||{};return t.state==='fresh'||t.state==='stale'};
let LBKEY='';
function fmtAge(s){if(s==null)return '';const m=Math.round(s/60);if(s<90)return 'teraz';if(m<60)return m+' min temu';const h=Math.round(m/60);return h+' godz temu'}
const icon=(name,cls)=>`<svg class="ic ${cls||''}" viewBox="0 0 16 16" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const SVC_ICON={open:'open',restart:'restart',stop:'stop',start:'start','docker-restart':'docker','docker-stop':'docker','docker-start':'start',locate:'locate'};
const SVC_LABEL={open:'otwórz stronę',restart:'restart jednostki',stop:'zatrzymaj jednostkę',start:'uruchom jednostkę','docker-restart':'restart kontenera','docker-stop':'zatrzymaj kontener','docker-start':'uruchom kontener',locate:'pokaż grupę zasobów'};
function lbRank(p){if(!p.thumb||!p.thumb.key)return 3;const t=THUMBS[p.thumb.url]||{};const st=t.state||'missing';return st==='fresh'?0:(st==='stale'?1:2)}
let UB=null;
async function loadUribus(){try{const r=await fetch('/api/uribus?limit=200',{cache:'no-store'});UB=await r.json()}
  catch(e){UB={available:false,error:String(e),events:[]}}}
function dsStatus(key,st){DS[key]=Object.assign(DS[key]||{},{st:st});dsSave();LAST[key]=null;render()}
function ubRows(){const st=(DS.uribus&&DS.uribus.st)||'';
  return ((UB&&UB.events)||[]).filter(e=>(!st||e.status===st)&&
    hit(e.actor,e.action,e.summary,e.kind,e.logType,e.status,e.repository,e.at,e.runId))}
function ubHtml(){if(!UB)return '';
  const all=(UB.events||[]),rows=ubRows(),sts=(UB.statuses||{});
  if(!UB.available)return `<section class="ds"><div class="ds-head"><b>Urubus — zdarzenia</b>`+
    `<span class="badge bad">offline</span><span class="meta">${esc(UB.uri||'')}</span></div><div class="ds-body">`+
    `<div class="empty">brak połączenia z uribus: ${esc(UB.error||'')} — sprawdź heyasa-uribus-dispatcher i port 18799</div></div></section>`;
  const chips=[{id:'',label:'Wszystkie',count:all.length}]
    .concat(Object.keys(sts).sort().map(s=>({id:s,label:s,count:sts[s]})))
    .map(c=>`<button class="mtab${((DS.uribus&&DS.uribus.st)||'')===c.id?' on':''}" onclick="dsStatus('uribus','${esc(c.id)}')">${esc(c.label)} ${c.count}</button>`).join('');
  const cols=[
    {key:'at',label:'Czas',html:r=>esc(String(r.at||'').replace('T',' ').slice(0,19))},
    {key:'actor',label:'Aktor',html:r=>`${icon('shield')} ${esc(r.actor||'—')}`},
    {key:'kind',label:'Typ',html:r=>`${esc(r.kind||'—')}${r.logType?' / '+esc(r.logType):''}<div class="meta">${esc(r.eventSchema||'')}</div>`},
    {key:'status',label:'Status',html:r=>`<span class="dot ${r.status==='failed'?'bad':(r.status==='succeeded'?'ok':'warn')}"></span> ${esc(r.status||'?')}`},
    {key:'action',label:'Cel',html:r=>esc(r.action||'—')},
    {key:'repository',label:'Repozytorium',html:r=>r.repository?esc(r.repository):'<span class="meta">—</span>'},
    {key:'summary',label:'Podsumowanie',html:r=>`<span class="meta">${esc(String(r.summary||'').slice(0,140))}</span>`}];
  return dsRender('uribus',`Urubus — ${rows.length} z ${all.length} ostatnich zdarzeń`,rows,cols,
    {toolbar:`<div class="links" style="margin:0 0 8px">${chips}<span class="meta" style="margin-left:10px">${esc(UB.uri||'')} · limit ${esc(String(UB.limit))} · najnowsze pierwsze</span></div>`,
     status:{cls:(sts.failed?'bad':'ok'),text:`${all.length} zdarzeń${sts.failed?' · '+sts.failed+' failed':''}`}}) }
function galleryItems(){const cat=(DS.svc&&DS.svc.cat)||'';
  const rows=((state&&state.services&&state.services.rows)||[]).filter(r=>!cat||(cat==='problems'?['warn','bad'].includes(dot(r.probe||{})):r.category===cat));
  const items=rows.filter(r=>!q||hit(r.name,r.family,r.port,r.process||'',r.container||'',r.categoryLabel));
  items.sort((a,b)=>lbRank(a)-lbRank(b)||a.port-b.port);
  const focus=GRID.focus!=null?String(GRID.focus):'';
  if(focus){const i=items.findIndex(p=>String(p.port)===focus);if(i>0)items.unshift(items.splice(i,1)[0])}
  return items}
function lbThumbSrc(key,url){const t=THUMBS[url]||{};const v=t.ageSeconds!=null?Math.floor(t.ageSeconds):0;return `/thumb/${key}.png?v=${v}`}
function lbSelectable(p){return (p.actions||[]).some(a=>a==='stop'||a==='docker-stop')}
function lbSelected(port){return (DS.sel||[]).includes(port)}
function lbToggle(port){const sel=(DS.sel||[]).slice();const i=sel.indexOf(port);
  if(i<0)sel.push(port);else sel.splice(i,1);DS.sel=sel;dsSave();trace('select',port+(lbSelected(port)?':on':':off'));drawGallery()}
function lbLine(p){const pr=p.probe||{};
  const bits=[`<span class="dot ${dot(pr)}" title="${esc(pr.status?('HTTP '+pr.status):(pr.error||'brak odpowiedzi'))}"></span>`,
    `:${esc(p.port)}`,
    (p.container?`${icon('docker')} ${esc(p.container)}`:(p.process?`${icon('shield')} ${esc(p.process)}`:'')),
    `<span class="meta">${esc(p.categoryLabel||'')}</span>`,
    (p.unit?`<span class="meta">${esc(p.unit)}</span>`:''),
    (pr.title?`<span class="meta">${esc(pr.title)}</span>`:''),
    (()=>{const t=THUMBS[(p.thumb||{}).url]||{};return t.ageSeconds!=null?`<span class="meta">${esc(fmtAge(t.ageSeconds))}</span>`:''})()];
  return bits.filter(Boolean).join(' ');}
function lbBar(p){const acts=(p.actions||[]).filter(a=>a!=='open');
  const can=lbSelectable(p);const sel=lbSelected(p.port);
  const buttons=acts.map(a=>canAct(p,a)
    ?`<button class="lbb" aria-label="${esc(SVC_LABEL[a]||a)}" title="${esc(SVC_LABEL[a]||a)}" onclick="svcAction(${p.port},'${a}')">${icon(SVC_ICON[a]||'shield')}<span>${esc(a.replace('docker-',''))}</span></button>`
    :`<button class="lbb" disabled title="jednostka systemowa: tylko z hosta (127.0.0.1:18880) lub z tokenem">${icon('lock')}<span>${esc(a)}</span></button>`).join('');
  const open=p.url?`<a class="lbb" aria-label="otwórz stronę" title="otwórz stronę" href="${esc(p.url)}" target="_blank" rel="noreferrer">${icon('open')}</a>`:'';
  return `<div class="lb-bar"><span class="lb-name" title="${esc(p.name)}${p.family?' · rodzina: '+esc(p.family):''}">${icon('shield')}<b>${esc(p.name)}</b></span>
    <span class="lb-acts">${open}${buttons}
      <button class="lbb sel${sel?' on':''}" aria-label="zaznacz usługę" ${can?'':'disabled'} title="${can?'zaznacz do akcji zbiorczej':'nie można zaznaczyć — brak jednostki systemd i kontenera'}" onclick="lbToggle(${p.port})">${icon(can?'check':'lock')}</button>
    </span></div>`;}
function drawGallery(){const grid=document.getElementById('lb-grid');if(!grid)return;
  const items=galleryItems();
  const title=document.getElementById('lb-title'),cnt=document.getElementById('lb-count');
  if(cnt)cnt.textContent=String(items.length);
  if(title)title.textContent=(q?`„${q}” · `:'')+gridLabel();
  const focus=GRID.focus!=null?String(GRID.focus):'';
  grid.innerHTML=items.map(p=>`<div class="lb-card${String(p.port)===focus?' on':''}${lbSelected(p.port)?' picked':''}${(DS.lb&&DS.lb.wide===String(p.port))?' wide':''}" data-key="${esc((p.thumb||{}).key||'')}" data-port="${p.port}" title="${esc(gridLabel())} · karta #${p.port} ${esc(p.name)} — klik w miniaturę powiększa">
      ${lbBar(p)}
      <span class="lb-port">#${p.port}</span>
      ${(p.thumb&&thumbKnown(p))?`<img alt="podgląd ${esc(p.name)}" src="${lbThumbSrc(esc(p.thumb.key),p.thumb.url)}" data-url="${esc(p.thumb.url)}" onclick="lbZoom('${esc(p.thumb.key)}')" onerror="lbFail(this)">`
        :(p.thumb&&p.thumb.key
          ?`<div class="lb-missing">${icon('image','big')}<div>brak miniatury</div><div class="meta">${esc(p.thumb.url)}</div><button class="thumb-ask" onclick="lbAsk('${esc(p.thumb.url)}')">pobierz podgląd</button></div>`
          :`<div class="lb-missing">${icon('image','big')}<div>${p.stopped?'kontener zatrzymany':'usługa bez podglądu WWW'}</div><div class="meta">${esc(p.process||'')}</div></div>`)}
      <div class="lb-line">${lbLine(p)}</div>
      <div class="lb-usage">${usageLine(p)}</div>
    </div>`).join('')||'<div class="empty">brak miniatur — uruchom podgląd w katalogu usług</div>';
  const focusNow=GRID.focus!=null?String(GRID.focus):'';
  GRID.missing=focusNow&&!items.some(p=>String(p.port)===focusNow)?focusNow:null;
  paintSelBar();
  const target=grid.querySelector('.lb-card.on');if(target&&focusNow)target.scrollIntoView({block:'center'});}
function paintSelBar(){const bar=document.getElementById('lb-sel');if(!bar)return;
  const sel=DS.sel||[];
  if(GRID.missing)bar.innerHTML=`<span class="badge warn">karta #${esc(GRID.missing)} nie występuje w tej siatce</span> <span class="meta">— może być zatrzymana bez opublikowanego portu albo odfiltrowana; <a href="#" onclick="dsCat('svc','');GRID.missing=null;drawGallery();return false">pokaż wszystkie usługi</a></span>`;
  else bar.innerHTML=sel.length?`<b>zaznaczono ${sel.length}</b>
    <button class="lbb" onclick="lbStopSelected()">${icon('stop')}<span>zatrzymaj zaznaczone</span></button>
    <button class="lbb" onclick="lbClearSel()">${icon('close')}<span>wyczyść</span></button>`:'<span class="meta">nic nie zaznaczono — kwadrat z prawej strony karty zaznacza usługę do akcji zbiorczej</span>';}
function lbClearSel(){DS.sel=[];dsSave();trace('select-clear','');drawGallery()}
async function lbStopSelected(){const sel=(DS.sel||[]).slice();if(!sel.length)return;
  trace('stop-selected',sel.join(','));
  const done=[];
  for(const port of sel){try{const r=await fetch('/api/services/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({port:port,action:'stop',confirm:true})});const j=await r.json();
    if(j.ok)done.push({port:port,action:'stop'})}catch(e){}}
  DS.sel=[];dsSave();await load();drawGallery();
  toast(`zatrzymano ${done.length} z ${sel.length}`,{cls:done.length===sel.length?'ok':'bad',
    undo:done.length?{list:done,action:'stop'}:null})}
function lbFail(img){img.removeAttribute('onerror');const url=img.getAttribute('data-url')||'';
  img.outerHTML=`<div class="empty" style="padding:18px 10px">brak miniatury dla ${esc(url)}<br><button class="thumb-ask" onclick="lbAsk('${esc(url)}')">▣ pobierz podgląd</button></div>`;}
function lbAsk(url){trace('thumb',url);THUMB_ASKED[url]=0;thumbCapture(url);setTimeout(()=>{thumbRefresh().then(()=>drawGallery())},7000)}
function lbZoom(key){trace('zoom',key);const cell=document.querySelector(`.lb-card[data-key="${key}"]`);
  if(cell)GRID.focus=cell.getAttribute('data-port');syncUrl();
  DS.lb=Object.assign(DS.lb||{},{wide:DS.lb&&DS.lb.wide===key?null:key});dsSave();drawGallery();
  if(cell)cell.scrollIntoView({block:'center'})}
function openGallery(port){trace('gallery',port?String(port):'');if(!state){load().then(()=>openGallery(port));return}GRID.focus=port?String(port):GRID.focus;GRID.open=true;syncUrl();drawGallery();const lb=document.getElementById('lb');
  lb.classList.add('on');lb.setAttribute('aria-hidden','false');document.body.style.overflow='hidden';
  const card=GRID.focus?document.querySelector(`.lb-card[data-port="${GRID.focus}"]`):null;if(card)card.scrollIntoView({block:'center'})}
function closeGallery(){trace('gallery-close','');GRID.open=false;GRID.focus=null;syncUrl();const lb=document.getElementById('lb');lb.classList.remove('on');lb.setAttribute('aria-hidden','true');
  document.body.style.overflow='';LBKEY=''}
function refreshGallery(){trace('thumbs-refresh','wszystkie');fetch('/api/thumbs?capture=1').then(r=>r.json()).then(()=>{
  setTimeout(()=>{thumbRefresh().then(()=>drawGallery())},8000)}).catch(()=>{})}
document.addEventListener('keydown',e=>{if(e.key!=='Escape')return;
  const lb=document.getElementById('lb');
  if(lb&&lb.classList.contains('on')){closeGallery();return}
  // Esc clears the global filter too, not only while the search box has focus
  if(q&&!/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)){
    q='';qEl.value='';qEl.dispatchEvent(new Event('input'));syncUrl();render();loadResources()}});
function thumbAsk(el){const url=el.getAttribute('data-url')||'';if(url)thumbCapture(url);
  if(el.tagName!=='IMG'){setTimeout(()=>thumbRefresh().then(()=>render()),7000);return}
  el.removeAttribute('onerror');
  el.outerHTML=`<button class="thumb-ask" data-url="${esc(url)}" onclick="thumbAsk(this)" title="Pobierz podgląd (cache 10 min)">▣ podgląd</button>`;}
async function thumbCapture(url){if(!url)return;const now=Date.now();
  if(THUMB_ASKED[url]&&now-THUMB_ASKED[url]<60000)return;THUMB_ASKED[url]=now;
  try{await fetch('/api/thumbs/capture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})})}catch(e){}}
async function thumbRefresh(){let n=0;
  try{const r=await fetch('/api/thumbs',{cache:'no-store'});const j=await r.json();
    THUMBS={};(j.items||[]).forEach(i=>{THUMBS[i.url]=i});
    const fresh=new Map((j.items||[]).filter(i=>i.state==='fresh').map(i=>[i.url,String(Math.floor(i.ageSeconds||0))]));
    document.querySelectorAll('img.thumb').forEach(img=>{const u=img.getAttribute('data-url');if(!fresh.has(u))return;
      const v=fresh.get(u);if(img.getAttribute('data-v')===v)return;img.setAttribute('data-v',v);
      img.src=img.src.split('?')[0]+'?v='+v});
    n=(j.items||[]).filter(i=>i.capturing).length}catch(e){}
  return n}
const SAMPLE_MS=10000;
const SERIES={cpu:'#58a6ff',ram:'#3fb950',swap:'#d29922',gpu:'#bc8cff'};
let HIST=null;
async function loadChart(){try{const r=await fetch('/api/metrics/history',{cache:'no-store'});HIST=await r.json()}catch(e){HIST=null}drawChart()}
function drawChart(){const el=document.getElementById('chart');if(!el)return;if(sectionFrozen('chart'))return;
  const iv=(HIST&&HIST.intervalSeconds)||10,win=(HIST&&HIST.windowSeconds)||180,min=Math.round(win/60);
  if(!HIST||!HIST.samples||HIST.samples.length<2){el.innerHTML=`<h2>Zasoby — ostatnie ${min} min (SVG)</h2><div class="empty">zbieram próbki (co ${iv} s, okno ${win} s)…</div>`;return}
  const s=HIST.samples,W=900,H=200,P=34,B=22,t0=s[0].t,t1=s[s.length-1].t||t0+1,span=Math.max(1,t1-t0);
  const x=t=>P+(W-2*P)*(t-t0)/span, y=v=>H-B-(H-B-P)*Math.min(100,Math.max(0,(v==null?0:v)))/100;
  const seg=k=>{const pts=s.filter(d=>d[k]!=null).map(d=>[x(d.t),y(d[k])]);return pts.length<2?'':pts.map((p,i)=>`${i?'L':'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join('')};
  const area=k=>{const pts=s.filter(d=>d[k]!=null).map(d=>[x(d.t),y(d[k])]);if(pts.length<2)return '';
    return pts.map((p,i)=>`${i?'L':'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join('')+`L${pts[pts.length-1][0].toFixed(1)},${y(0)}L${pts[0][0].toFixed(1)},${y(0)}Z`};
  const stat={};['cpu','ram','swap','gpu'].forEach(k=>{const vals=s.map(d=>d[k]).filter(v=>v!=null);
    stat[k]={last:vals.length?vals[vals.length-1]:null,max:vals.length?Math.max(...vals):null,avg:vals.length?Math.round(vals.reduce((a,b)=>a+b,0)/vals.length):null}});
  const grid=[0,25,50,75,100].map(v=>`<line x1="${P}" x2="${W-P}" y1="${y(v)}" y2="${y(v)}" stroke="${v%50?'#141b23':'#1f2a37'}"/><text x="6" y="${y(v)+4}" fill="#8b98a5" font-size="10">${v}%</text>`).join('');
  const ticks=[];for(let back=win;back>=0;back-=60){const tx=t1-back,label=back?(back%60?'':'−'+(back/60)+' min'):'teraz';
    ticks.push(`<line x1="${x(tx)}" x2="${x(tx)}" y1="${P}" y2="${H-B}" stroke="#141b23"/><text x="${x(tx)-12}" y="${H-6}" fill="#8b98a5" font-size="10">${label}</text>`)}
  const sig=JSON.stringify([s.length,s[s.length-1],win,iv,q]);if(LAST['#chart']===sig)return;LAST['#chart']=sig;
  el.innerHTML=`<h2>Zasoby — ostatnie ${min} min (SVG, ${s.length} próbek co ${iv} s)</h2>

   <div class="chartwrap"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="CPU, RAM, swap i GPU w procentach w czasie">
    ${grid}${ticks.join('')}
    ${['swap','ram','cpu','gpu'].map(k=>`<path d="${area(k)}" fill="${SERIES[k]}" fill-opacity="0.10" stroke="none"/>`).join('')}
    ${['swap','ram','cpu','gpu'].map(k=>`<path d="${seg(k)}" fill="none" stroke="${SERIES[k]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`).join('')}
    ${['cpu','ram','swap','gpu'].map(k=>stat[k].last==null?'':`<circle cx="${x(t1)}" cy="${y(stat[k].last)}" r="3" fill="${SERIES[k]}"/>`).join('')}
   </svg></div>
   <div class="chartlegend">${['cpu','ram','swap','gpu'].map(k=>`<span style="color:${SERIES[k]}">■ ${k.toUpperCase()} ${stat[k].last==null?'—':stat[k].last+'%'} <span class="meta">śr. ${stat[k].avg==null?'—':stat[k].avg+'%'} · max ${stat[k].max==null?'—':stat[k].max+'%'}</span></span>`).join('')}</div>`;
}
const SORT={};
function tsvOf(t){return [...t.rows].map(r=>[...r.cells].map(c=>c.innerText.replace(/\s+/g,' ').trim()).join('\t')).join('\n')+`\n`}
function rowsOf(t){const head=[...t.rows[0].cells].map(c=>c.innerText.trim());return [...t.rows].slice(1).map(r=>{const o={};[...r.cells].forEach((c,i)=>o[head[i]||('col'+i)]=c.innerText.replace(/\s+/g,' ').trim());return o})}
function jsonOf(t){return JSON.stringify({table:t.dataset.table,exportedAt:new Date().toISOString(),rows:rowsOf(t)},null,2)}
function download(name,text,type){const b=new Blob([text],{type:type+';charset=utf-8'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=name;document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},0)}
async function copyText(text){try{await navigator.clipboard.writeText(text);return true}catch(e){const ta=document.createElement('textarea');ta.value=text;ta.style.position='fixed';ta.style.opacity='0';document.body.appendChild(ta);ta.select();let ok=false;try{ok=document.execCommand('copy')}catch(_){ok=false}ta.remove();return ok}}
function sortBy(t,idx,key){const prev=SORT[key];const dir=(prev&&prev.idx===idx&&prev.dir==='asc')?'desc':'asc';SORT[key]={idx:idx,dir:dir};
  const body=t.tBodies[0]||t;const rows=[...body.rows];
  const val=r=>{const c=r.cells[idx];if(!c)return '';const txt=c.innerText.replace(/\s+/g,' ').trim();const n=parseFloat(txt.replace(',','.').replace(/[^0-9.\-]/g,''));return {txt:txt,num:isNaN(n)?null:n}};
  rows.sort((a,b)=>{const A=val(a),B=val(b);let r;if(A.num!==null&&B.num!==null)r=A.num-B.num;else r=A.txt.localeCompare(B.txt,'pl');return dir==='asc'?r:-r});
  rows.forEach(r=>body.appendChild(r));}
function enhanceTables(root,prefix){if(!root)return;root.querySelectorAll('table').forEach((t,i)=>{
  if(t.dataset.enhanced==='1')return;t.dataset.enhanced='1';t.classList.add('dt');
  const key=(prefix||'tab')+'-'+i;t.dataset.table=key;
  [...t.rows[0].cells].forEach((th,idx)=>{th.title='Kliknij, aby sortować';th.addEventListener('click',()=>sortBy(t,idx,key))});
  const bar=document.createElement('div');bar.className='tbar';
  bar.innerHTML='<span class="tkey">'+key+'</span>'+
    '<button data-a="copy" title="Kopiuj jako TSV">Kopiuj</button>'+
    '<button data-a="json" title="Pobierz JSON">JSON</button>'+
    '<button data-a="tsv" title="Pobierz TSV">TSV</button>';
  bar.querySelector('[data-a=copy]').addEventListener('click',async ev=>{const b=ev.target;const ok=await copyText(tsvOf(t));b.textContent=ok?'Skopiowano':'Błąd';setTimeout(()=>{b.textContent='Kopiuj'},1500)});
  bar.querySelector('[data-a=json]').addEventListener('click',()=>download(key+'.json',jsonOf(t),'application/json'));
  bar.querySelector('[data-a=tsv]').addEventListener('click',()=>download(key+'.tsv',tsvOf(t),'text/tab-separated-values'));
  t.parentNode.insertBefore(bar,t);
});}
async function loadResources(){try{const r=await fetch('/api/resources',{cache:'no-store'});RES=await r.json()}catch(e){RES={error:String(e)}}renderResources()}
function renderResources(){if(!RES){renderInto('resources','');return}
  if(RES.error){renderInto('resources','<h2>Zwalnianie zasobów</h2><div class="alert">'+esc(RES.error)+'</div>');return}
  const gs=RES.groups||[],sw=RES.swap||{},pl=RES.plan||{};
  const IMP={keep:['nie ruszać','bad'],'release-first':['do zwolnienia','ok'],optional:['opcjonalna','warn'],unknown:['brak pomiaru','']};
  const shown=gs.filter(g=>hit(g.label||g.name,g.name,g.guidance||'',g.importance));
  const rows=shown.map(g=>({id:g.id,label:g.label||g.name,guidance:g.guidance||'',name:g.name,priority:g.priority,
    swap:g.swapMiB||0,imp:g.importance,current:!!g.current,protected:!!g.protected}));
  const cols=[
    {key:'pick',label:'',html:r=>`<input type="checkbox" class="rsel" value="${esc(r.id)}" ${r.protected?'disabled':''}>`},
    {key:'label',label:'Grupa i uzasadnienie',html:r=>`${esc(r.label)}${r.current?' <b title="to ta karta">(ta karta)</b>':''}<div class="meta" title="${esc(r.name)}">${esc(r.guidance)}</div>`},
    {key:'priority',label:'Priorytet'},
    {key:'swap',label:'Swap MiB',html:r=>r.swap?r.swap.toFixed(1):'—'},
    {key:'imp',label:'Istotność',html:r=>{const i=IMP[r.imp]||['—',''];return `<span class="dot ${i[1]}" title="${esc(r.guidance)}"></span> ${esc(i[0])}`}}];
  const shell=dsRender('res',`Zwalnianie zasobów — swap ${sw.swapPercent??'?'}%, cel ${pl.targetSwapPercent??'?'}%`+(q?` — filtr „${q}”`:''),rows,cols,
    {rowAttr:r=>`data-recommended="${r.imp==='release-first'?1:0}"`,
     status:{cls:(sw.swapPercent??0)>=90?'bad':'ok',
       text:`plan ${(pl.plannedSwapMiB??0).toFixed(0)} MiB / ${(pl.steps||[]).length} grup`}});
  const buttons='<div class="links" style="margin-bottom:8px">'
    +`<button onclick="selectRecommended()">Zaznacz zalecane (${gs.filter(g=>g.importance==='release-first').length})</button> `
    +'<button onclick="releaseSelected()">Zwolnij zaznaczone</button> '
    +'<button onclick="loadResources()">Odśwież</button> '
    +'<label class="meta" style="margin-left:8px"><input type="checkbox" id="rall"> zaznacz wszystkie</label></div>';
  if(q&&!shown.length){renderInto('resources','');return}
  renderInto('resources',shell.replace('<div class="ds-body">','<div class="ds-body">'+buttons));
  const all=document.getElementById('rall');if(all)all.onchange=()=>document.querySelectorAll('.rsel').forEach(c=>{if(!c.disabled)c.checked=all.checked});}
function selectRecommended(){trace('select-recommended','');document.querySelectorAll('.rsel').forEach(c=>{const row=c.closest('tr');c.checked=!!(row&&row.dataset.recommended==='1')})}
async function releaseSelected(){trace('release','zaznaczone');const ids=[...document.querySelectorAll('.rsel:checked')].map(c=>c.value);
  if(!ids.length){alert('Zaznacz grupy do zwolnienia');return}
  if(!confirm('Zatrzymać '+ids.length+' grup?\n'+ids.join('\n')))return;
  try{const r=await fetch('/api/resources/release',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids,confirm:true})});const j=await r.json();
    alert((j.released||[]).map(x=>x.id+' → '+(x.ok?'ok':x.error)).join('\n')||j.error||'brak zmian');load()}catch(e){alert('błąd: '+e)}}
load().then(()=>{if(GRID.open)openGallery('')});
setInterval(load,10000);setInterval(thumbRefresh,10000);setTimeout(thumbRefresh,1500);
</script></body></html>
"""


def _gpu_percent() -> float | None:
    """GPU utilisation 0..100, or None when there is no NVIDIA device."""
    out = run([
        "nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits",
    ], 2.0).strip()
    try:
        return float(out.splitlines()[0].strip())
    except (IndexError, ValueError):
        return None


def _cpu_percent() -> float:
    """Load per CPU as a percentage; the same number the tiles show."""
    try:
        load = os.getloadavg()[0]
    except (OSError, AttributeError):
        return 0.0
    return round(min(100.0, 100.0 * load / (os.cpu_count() or 1)), 1)


def _memory_percent() -> tuple[float, float]:
    values: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                values[parts[0][:-1]] = int(parts[1])
    except (OSError, ValueError):
        return 0.0, 0.0
    total = values.get("MemTotal", 0) or 1
    swap_total = values.get("SwapTotal", 0)
    ram = round(100 * (1 - values.get("MemAvailable", 0) / total), 1)
    swap = round(100 * (1 - values.get("SwapFree", 0) / swap_total), 1) if swap_total else 0.0
    return ram, swap


METRICS_WINDOW_SECONDS = 180
METRICS_INTERVAL_SECONDS = 10


def sample_metrics(now: float | None = None) -> dict:
    """One host sample for the 1-minute chart."""
    ram, swap = _memory_percent()
    return {
        "t": round(now if now is not None else time.time(), 1),
        "cpu": _cpu_percent(),
        "ram": ram,
        "swap": swap,
        "gpu": _gpu_percent(),
    }


_NOTIFY_BUSY = False


_PROC: dict[int, dict] = {}
_DOCKER: dict[str, dict] = {}


def proc_usage() -> dict[int, dict]:
    """Latest per-pid CPU/RAM/IO/GPU usage (refreshed by the sampler)."""
    return _PROC


def container_usage() -> dict[str, dict]:
    """Latest per-container usage from ``docker stats`` (containers run as root,
    so their pids are invisible to ``ss`` and ``/proc`` gives us nothing)."""
    return _DOCKER


def _sample_processes() -> None:
    global _PROC, _DOCKER
    try:
        pids = [item.get("pid") for item in listeners().values() if item.get("pid")]
        _PROC = metrics.sample(pids)
    except Exception:  # noqa: BLE001 - sampling must never kill the sampler
        pass
    try:
        _DOCKER = metrics.sample_containers()
    except Exception:  # noqa: BLE001
        pass


def _notify_tick() -> None:
    """Evaluate triggers off the request path; one check at a time."""
    global _NOTIFY_BUSY
    if _NOTIFY_BUSY:
        return
    _NOTIFY_BUSY = True
    try:
        notify.check(cached("system", STATE_TTL, system_state))
    except Exception:  # noqa: BLE001 - notification must never kill the sampler
        pass
    finally:
        _NOTIFY_BUSY = False


def _sampler_loop() -> None:
    """Keep the last three minutes of samples; also runs the alert triggers."""
    while True:
        try:
            _METRICS.append(sample_metrics())
        except Exception:  # noqa: BLE001 - a sampler must never kill the process
            pass
        _sample_processes()
        threading.Thread(target=_notify_tick, daemon=True).start()
        time.sleep(METRICS_INTERVAL_SECONDS)


def metrics_history() -> dict:
    cutoff = time.time() - METRICS_WINDOW_SECONDS - METRICS_INTERVAL_SECONDS
    samples = [item for item in list(_METRICS) if item["t"] >= cutoff]
    return {
        "schema": "wellmanifest.portalhub/metrics-history/v1",
        "windowSeconds": METRICS_WINDOW_SECONDS,
        "intervalSeconds": METRICS_INTERVAL_SECONDS,
        "series": ["cpu", "ram", "swap", "gpu"],
        "samples": samples,
    }


def serve(host: str | None = None, port: int | None = None) -> None:
    host = host or BIND
    port = port or PORT
    vms_snapshot()  # warm VMs in the background
    threading.Thread(target=_sampler_loop, name="metrics-sampler", daemon=True).start()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Portalhub on http://{host}:{port}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    serve()
