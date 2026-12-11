"""Willmux VMs client: observation and control through the local API."""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("PORTALHUB_WILLMUX", "https://127.0.0.1:7070").rstrip("/")
TIMEOUT = float(os.environ.get("PORTALHUB_WILLMUX_TIMEOUT", "6"))
ALLOWED_ACTIONS = {
    "start", "stop", "restart", "freeze", "resume", "pause", "unpause", "delete", "attach",
}


def _context() -> ssl.SSLContext:
    return ssl._create_unverified_context()


def _request(path: str, *, method: str = "GET", payload: dict | None = None,
             timeout: float | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "portalhub/0.1",
        },
    )
    with urllib.request.urlopen(
        request, timeout=timeout or TIMEOUT, context=_context()
    ) as response:
        body = response.read(10_000_000)
    return json.loads(body) if body else {}


def fetch_vms(include_remote: bool = False) -> dict:
    """Return {'ok', 'resources', 'items', 'error'} without raising."""
    try:
        data = _request("/api/vms?include_remote=" + ("1" if include_remote else "0"))
        items = data.get("items") if isinstance(data, dict) else data
        return {
            "ok": True,
            "resources": data.get("resources", {}) if isinstance(data, dict) else {},
            "items": items or [],
            "error": None,
        }
    except Exception as error:  # noqa: BLE001 - observation must fail soft
        return {
            "ok": False,
            "resources": {},
            "items": [],
            "error": f"{type(error).__name__}: {error}",
        }


def find_vm(vm_id: str, include_remote: bool = True) -> tuple[dict | None, dict]:
    data = fetch_vms(include_remote=include_remote)
    item = next((entry for entry in data["items"] if entry.get("id") == vm_id), None)
    return item, data


def control_vm(vm_id: str, action: str) -> dict:
    """Proxy one action offered by willmux for this VM. Never invents actions."""
    action = str(action or "").strip().lower()
    if action not in ALLOWED_ACTIONS:
        return {"ok": False, "error": f"action {action!r} not allowed"}
    item, data = find_vm(vm_id)
    if item is None:
        return {
            "ok": False,
            "error": f"unknown VM {vm_id!r}",
            "vms_error": data.get("error"),
        }
    offered = set(item.get("actions") or [])
    if action not in offered:
        return {
            "ok": False,
            "error": f"action {action!r} not offered for {vm_id} (fail closed)",
            "actions": sorted(offered),
        }
    try:
        result = _request(
            "/api/vms/" + urllib.parse.quote(vm_id, safe=":/._-") + "/action",
            method="POST",
            payload={"action": action},
        )
        return {"ok": True, "id": vm_id, "action": action, "result": result}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
