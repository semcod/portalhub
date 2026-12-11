"""Boot services and cron inventory/control for the Portalhub panel."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

STATE = Path.home() / ".local/state/portalhub/backups"
MANAGED = Path("/etc/cron.d/portalhub-managed")
SCOPES = {"user", "system"}
ACTIONS = {"start", "stop", "restart", "enable", "disable", "mask", "unmask"}
CRON_ACTIONS = {"add", "update", "delete"}
UNIT_SUFFIXES = (".service", ".timer", ".socket", ".path")


def _run(cmd: list[str], timeout: float = 30, input_text: str | None = None):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input_text)
        return proc.returncode, proc.stdout, proc.stderr
    except Exception as error:  # noqa: BLE001
        return 1, "", f"{type(error).__name__}: {error}"


def _backup(name: str, text: str) -> str:
    STATE.mkdir(parents=True, exist_ok=True)
    path = STATE / f"{name}-{time.strftime('%Y%m%dT%H%M%S')}.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _units(scope: str) -> list[dict]:
    flag = ["--user"] if scope == "user" else []
    _, out, _ = _run(["systemctl", *flag, "list-unit-files", "--state=enabled", "--no-legend", "--plain"])
    enabled = [
        line.split()[0]
        for line in out.splitlines()
        if line.split() and line.split()[0].endswith(UNIT_SUFFIXES)
    ]
    _, out, _ = _run(["systemctl", *flag, "list-units", "--all", "--no-legend", "--plain"])
    states: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].endswith(UNIT_SUFFIXES):
            states[parts[0]] = f"{parts[2]}/{parts[3]}"
    return [
        {"unit": unit, "scope": scope, "enabled": True, "state": states.get(unit, "unknown")}
        for unit in sorted(set(enabled))
    ]


def _crontab_raw() -> tuple[list[str], str | None]:
    rc, out, _ = _run(["crontab", "-l"])
    if rc != 0:
        return [], None
    return out.splitlines(), None


def _system_crons() -> list[dict]:
    rows: list[dict] = []
    paths = [Path("/etc/crontab"), *sorted(Path("/etc/cron.d").glob("*"))]
    for path in paths:
        rc, out, _ = _run(["sudo", "-n", "cat", str(path)])
        if rc != 0:
            continue
        for index, line in enumerate(out.splitlines(), 1):
            text = line.strip()
            if text and not text.startswith("#"):
                rows.append({"source": str(path), "line": index, "text": text,
                             "managed": path == MANAGED})
    return rows


def snapshot() -> dict:
    user_units: list[dict] = []
    system_units: list[dict] = []
    errors: list[str] = []
    try:
        user_units = _units("user")
    except Exception as error:  # noqa: BLE001
        errors.append(f"user units: {error}")
    try:
        system_units = _units("system")
    except Exception as error:  # noqa: BLE001
        errors.append(f"system units: {error}")
    raw, cron_error = _crontab_raw()
    if cron_error:
        errors.append(cron_error)
    user_cron = [
        {"source": "user crontab", "line": index, "text": text, "managed": True}
        for index, text in enumerate(raw, 1)
        if text.strip() and not text.lstrip().startswith("#")
    ]
    return {
        "generated_at": time.strftime("%H:%M:%S"),
        "services": {"user": user_units, "system": system_units},
        "cron": {"user": user_cron, "system": _system_crons(), "managed": str(MANAGED)},
        "system_control": os.environ.get("PORTALHUB_SYSTEM_CONTROL", "0") == "1",
        "errors": errors,
    }


def boot_action(scope: str, unit: str, action: str) -> dict:
    if scope not in SCOPES:
        return {"ok": False, "error": "scope must be user or system"}
    if action not in ACTIONS:
        return {"ok": False, "error": f"action {action!r} not allowed"}
    if not unit or unit.startswith("-") or "/" in unit or " " in unit:
        return {"ok": False, "error": "invalid unit name"}
    flag = ["--user"] if scope == "user" else []
    cmd = ["systemctl", *flag, action, unit]
    if scope == "system":
        cmd = ["sudo", "-n", *cmd]
    rc, out, err = _run(cmd)
    return {"ok": rc == 0, "returncode": rc, "stdout": out[-4000:], "stderr": err[-4000:]}


def valid_cron(line: str, *, system: bool) -> bool:
    if not line or "\n" in line or "\r" in line:
        return False
    fields = line.split()
    return len(fields) >= (7 if system else 6)


def _write_user_cron(lines: list[str]) -> str:
    backup = _backup("user-crontab", "\n".join(lines) + "\n")
    rc, out, err = _run(["crontab", "-"], input_text="\n".join(lines) + "\n")
    if rc != 0:
        raise RuntimeError(err or out or "crontab write failed")
    return backup


def _managed_raw() -> list[str]:
    rc, out, _ = _run(["sudo", "-n", "cat", str(MANAGED)])
    return out.splitlines() if rc == 0 else ["# Managed by portalhub"]


def _write_managed(lines: list[str]) -> str:
    backup = _backup("system-cron-managed", "\n".join(lines) + "\n")
    rc, out, err = _run(["sudo", "-n", "tee", str(MANAGED)], input_text="\n".join(lines) + "\n")
    if rc != 0:
        raise RuntimeError(err or out or "managed cron write failed")
    return backup


def cron_action(scope: str, action: str, *, index: int | None = None, line: str | None = None) -> dict:
    if scope not in SCOPES:
        return {"ok": False, "error": "scope must be user or system"}
    if action not in CRON_ACTIONS:
        return {"ok": False, "error": f"action {action!r} not allowed"}
    if scope == "system" and os.environ.get("PORTALHUB_SYSTEM_CONTROL", "0") != "1":
        return {"ok": False, "error": "system cron control disabled (PORTALHUB_SYSTEM_CONTROL=1)"}
    system = scope == "system"
    if action in {"add", "update"} and not valid_cron(line or "", system=system):
        return {"ok": False, "error": f"invalid cron line (need {'7' if system else '6'} fields, no newlines)"}
    try:
        raw = _managed_raw() if system else _crontab_raw()[0]
        lines = list(raw)
        if action == "add":
            if not lines:
                lines = ["# Managed by portalhub"] if system else []
            lines.append(line or "")
        else:
            if index is None or index < 1 or index > len(lines):
                return {"ok": False, "error": "invalid line index"}
            if action == "delete":
                lines.pop(index - 1)
            else:
                lines[index - 1] = line or ""
        backup = _write_managed(lines) if system else _write_user_cron(lines)
        return {"ok": True, "backup": backup}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
