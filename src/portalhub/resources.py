"""Grouped resource release with per-application priorities (swap first).

A host under swap pressure must free the cheapest thing first. PortalHub already
knows the groups — user systemd units, Docker containers, willmux VMs — so this
module ranks them by a declared priority and by observed swap, then releases a
whole selection at once.

Read-only until `release()` is called with `confirm=True`. Nothing here touches a
unit whose priority is `critical` (PortalHub itself, the bus, the watchdog).
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

PRIORITIES: tuple[str, ...] = ("critical", "high", "normal", "low", "disposable")
# Lower priority is released first: weight 4 goes before weight 1.
WEIGHT = {"critical": 0, "high": 1, "normal": 2, "low": 3, "disposable": 4}
DEFAULT_PRIORITY = "normal"

# Longest pattern wins. A pattern may use shell wildcards.
DEFAULT_PRIORITIES: dict[str, str] = {
    # Never released: the console, the ledger, the guard, the validators.
    "portalhub*": "critical",
    "urtlog*": "critical",
    "subactor-hostguard*": "critical",
    "fixos-guard*": "critical",
    "shs-watchdog*": "high",
    "shs-*": "high",
    "willmux*": "high",
    "validator*": "high",
    "monag-*": "normal",
    "fixos-*": "normal",
    "subactor-*": "normal",
    "c2004-*": "low",
    "koru-*": "low",
    "oqllm*": "low",
    "ollama*": "disposable",
    "twinpilot-*": "disposable",
    "snap.opencode*": "disposable",
    "app-com.google.Chrome*": "disposable",
    # A terminal tab is a human's work surface: high, released only on request.
    "vte-spawn-*": "high",
    "app-org.gnome.Terminal*": "high",
}

Runner = Callable[[Sequence[str], float], str]

# Two observations are enough to tell an idle app from a working one.
_CPU: dict[str, int] = {}
_CGROUP: dict[str, str] = {}
_ACTIVITY: dict[str, tuple[float, int]] = {}
ACTIVE_CPU_MS = float(os.environ.get("PORTALHUB_ACTIVE_CPU_MS", "50"))
ACTIVE_PERCENT = float(os.environ.get("PORTALHUB_ACTIVE_PERCENT", "5"))
TICKING_PERCENT = float(os.environ.get("PORTALHUB_TICKING_PERCENT", "0.5"))


def _run(args: Sequence[str], timeout: float = 5.0) -> str:
    try:
        done = subprocess.run(
            list(args), capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    # A single vanished scope makes `systemctl show` exit 1 while still printing
    # every other unit, so stdout is kept regardless of the exit code.
    return done.stdout or ""


def priorities_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "portalhub" / "priorities.json"


def load_priorities(path: Path | None = None) -> dict[str, str]:
    """Merge the operator's overrides over the defaults; ignore a broken file."""
    merged = dict(DEFAULT_PRIORITIES)
    target = path or priorities_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return merged
    if isinstance(raw, Mapping):
        for pattern, value in raw.items():
            if isinstance(pattern, str) and value in PRIORITIES:
                merged[pattern] = str(value)
    return merged


def priority_for(name: str, priorities: Mapping[str, str] | None = None) -> str:
    """Longest matching pattern wins; unmatched names are `normal`."""
    table = priorities or DEFAULT_PRIORITIES
    best: tuple[int, str] | None = None
    for pattern, priority in table.items():
        if fnmatch.fnmatchcase(name, pattern):
            score = len(pattern.replace("*", ""))
            if best is None or score > best[0]:
                best = (score, priority)
    return best[1] if best else DEFAULT_PRIORITY


def save_priorities(overrides: Mapping[str, str], path: Path | None = None) -> Path:
    """Persist only operator overrides, validated against the closed set."""
    clean = {str(k): str(v) for k, v in overrides.items() if v in PRIORITIES}
    target = path or priorities_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(clean, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def _swap_map(units: Sequence[str], run: Runner) -> dict[str, tuple[float, float]]:
    """One `systemctl show` for every unit. Blocks are blank-line separated.

    systemd prints the requested properties in reverse order, so `Id=` arrives
    last: a block is collected first and identified at the end. One call per unit
    cost ~150 ms each, which is why a 200-unit host spent 8 s here.
    """
    if not units:
        return {}
    out = run(
        ["systemctl", "--user", "show", *units, "-p", "Id",
         "-p", "MemorySwapCurrent", "-p", "MemoryCurrent", "-p", "CPUUsageNSec",
         "-p", "ControlGroup"],
        20.0,
    )
    values: dict[str, tuple[float, float]] = {}

    def flush(block: dict[str, str]) -> None:
        unit = block.get("Id")
        if not unit:
            return
        def mib(key: str) -> float:
            raw = block.get(key, "")
            return round(int(raw) / 1048576, 1) if raw.isdigit() else 0.0
        values[unit] = (mib("MemorySwapCurrent"), mib("MemoryCurrent"))
        raw_cpu = block.get("CPUUsageNSec", "")
        if raw_cpu.isdigit():
            _CPU[unit] = int(raw_cpu)
        cgroup = block.get("ControlGroup", "").strip()
        if cgroup:
            _CGROUP[unit] = cgroup

    block: dict[str, str] = {}
    for line in out.splitlines():
        line = line.strip()
        if not line:
            flush(block)
            block = {}
            continue
        key, _, raw = line.partition("=")
        block[key.strip()] = raw.strip()
    flush(block)
    return values


def _activity(units: Sequence[str]) -> dict[str, dict[str, Any] | None]:
    """CPU consumed since the previous observation, per unit.

    One sample cannot tell an idle app from a busy one, so the first request
    reports `None` instead of inventing activity.
    """
    now = time.monotonic()
    result: dict[str, dict[str, Any] | None] = {}
    for unit in units:
        cpu = _CPU.get(unit)
        previous = _ACTIVITY.get(unit)
        if cpu is None:
            result[unit] = None
            continue
        _ACTIVITY[unit] = (now, cpu)
        if previous is None:
            result[unit] = None
            continue
        elapsed = max(0.001, now - previous[0])
        delta_ms = max(0.0, (cpu - previous[1]) / 1e6)
        percent = round(100 * delta_ms / (elapsed * 1000), 2)
        result[unit] = {
            "cpuMs": round(delta_ms, 1),
            "elapsedS": round(elapsed, 1),
            "cpuPercent": percent,
            # A terminal UI ticks a little even when nobody works in it, so a
            # millisecond count alone is not evidence of work.
            "active": percent >= ACTIVE_PERCENT,
            "ticking": TICKING_PERCENT <= percent < ACTIVE_PERCENT,
        }
    return result


def importance(group: Mapping[str, Any], activity: Mapping[str, Any] | None) -> tuple[str, str]:
    """Classify a group as `keep`, `optional`, `release-first` or `unknown`, with a reason."""
    if group.get("protected"):
        return "keep", "priorytet critical — nigdy nie zwalniana"
    if activity is None:
        return "unknown", "pierwszy pomiar — odśwież za chwilę, żeby zmierzyć aktywność"
    if activity.get("active"):
        return "keep", f"pracuje: {activity.get('cpuPercent', 0)}% CPU"
    swap_mib = float(group.get("swapMiB") or 0.0)
    if activity.get("ticking") and swap_mib >= 500:
        return "optional", (
            f"ledwo drga ({activity.get('cpuPercent', 0)}% CPU), a trzyma {swap_mib:.0f} MiB swapu"
            " — to zwykle porzucona sesja"
        )
    priority = str(group.get("priority") or "")
    if priority in {"disposable", "low"}:
        return "release-first", (
            f"bezczynna ({activity.get('cpuPercent', 0)}% CPU) i priorytet {priority} — pierwsza do zwolnienia"
        )
    return "optional", (
        f"bezczynna ({activity.get('cpuPercent', 0)}% CPU), ale priorytet {priority} — tylko gdy brak innych"
    )


def _current_cgroup() -> str:
    """The cgroup of the process asking, so the caller never frees its own tab."""
    try:
        line = Path("/proc/self/cgroup").read_text().strip().splitlines()[-1]
    except (OSError, IndexError):
        return ""
    return line.split(":", 2)[-1].strip()


def _label_from_cmd(cmd: str, unit: str = "") -> str:
    """Turn a leader command line into something a person recognises.

    Only `vte-spawn-*` is a terminal tab; a snap/app scope keeps its own name so
    `snap.opencode.*` is not mislabelled as somebody's terminal.
    """
    lowered = cmd.lower()
    prefix = "terminal: " if unit.startswith("vte-spawn-") else ""
    for tool in ("cline", "opencode", "claude", "codex", "gemini", "aider"):
        if tool in lowered:
            return f"{prefix}{tool}"
    if any(shell in lowered for shell in ("bash", "zsh", "fish")):
        return f"{prefix}shell"
    words = cmd.split()
    if not words:
        return ""
    return f"{prefix}{words[0].rsplit('/', 1)[-1]}"


def _describe(unit: str) -> dict[str, Any]:
    """Name a transient scope by its processes: a `vte-spawn-<uuid>` says nothing.

    `vte-spawn-*.scope` is one GNOME Terminal tab: VTE creates a random UUID per
    spawn, so the only way to know what a tab is belongs to is to read its cgroup.
    """
    info: dict[str, Any] = {
        "label": unit, "processes": 0, "leaderPid": None, "leaderCmd": None, "cwd": None,
    }
    cgroup = _CGROUP.get(unit)
    if not cgroup:
        return info
    base = Path("/sys/fs/cgroup") / cgroup.lstrip("/")
    try:
        pids = sorted(int(value) for value in (base / "cgroup.procs").read_text().split())
    except (OSError, ValueError):
        return info
    if not pids:
        return info
    leader = pids[0]
    try:
        raw = (Path("/proc") / str(leader) / "cmdline").read_bytes()
    except OSError:
        raw = b""
    cmd = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
    try:
        cwd = os.readlink(f"/proc/{leader}/cwd")
    except OSError:
        cwd = None
    info.update({
        "processes": len(pids),
        "leaderPid": leader,
        "leaderCmd": cmd[:200] or None,
        "cwd": cwd,
        "label": _label_from_cmd(cmd, unit) or unit,
    })
    return info


def collect(
    *,
    priorities: Mapping[str, str] | None = None,
    run: Runner | None = None,
    units: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """List releasable groups with priority, swap and memory. Read-only."""
    runner = run or _run
    table = priorities or load_priorities()
    if units is None:
        raw = runner(
            ["systemctl", "--user", "list-units", "--type=service", "--type=scope",
             "--state=running", "--no-legend", "--plain", "--no-pager"],
            6.0,
        )
        units = [line.split()[0] for line in raw.splitlines() if line.split()]
    current_cgroup = _current_cgroup()
    wanted = [u for u in units if u.endswith((".service", ".scope"))]
    usage = _swap_map(wanted, runner)
    activity = _activity(wanted)
    groups: list[dict[str, Any]] = []
    for unit in wanted:
        swap_mib, mem_mib = usage.get(unit, (0.0, 0.0))
        if swap_mib <= 0 and mem_mib <= 0:
            continue
        priority = priority_for(unit, table)
        group = {
            "id": f"unit:{unit}",
            "kind": "unit",
            "name": unit,
            "priority": priority,
            "weight": WEIGHT[priority],
            "swapMiB": swap_mib,
            "memoryMiB": mem_mib,
            "protected": priority == "critical",
            "action": "systemctl --user stop " + unit,
        }
        group.update(_describe(unit))
        group["current"] = bool(current_cgroup and _CGROUP.get(unit) == current_cgroup)
        level, reason = importance(group, activity.get(unit))
        group["activity"] = activity.get(unit)
        group["importance"] = level
        group["guidance"] = reason
        groups.append(group)
    groups.sort(key=lambda g: (-g["weight"], -g["swapMiB"], g["name"]))
    return groups


def plan(
    groups: Sequence[Mapping[str, Any]],
    *,
    current_swap_percent: float = 0.0,
    target_swap_percent: float = 80.0,
    swap_total_gib: float = 0.0,
    priority_floor: str = "high",
) -> dict[str, Any]:
    """Order a group release: lowest priority first, biggest swap first inside it.

    `priority_floor` is the highest priority that may still be released. Nothing
    at or above `critical` is ever planned.
    """
    floor = WEIGHT.get(priority_floor, WEIGHT["high"])
    needed_mib = max(
        0.0, (current_swap_percent - target_swap_percent) / 100.0 * swap_total_gib * 1024
    )
    steps: list[dict[str, Any]] = []
    freed = 0.0
    for group in groups:
        if group.get("protected") or int(group.get("weight", 0)) < floor:
            continue
        # An app that is working right now is not a candidate, whatever its priority.
        if group.get("importance") == "keep":
            continue
        steps.append({
            "id": group["id"],
            "name": group["name"],
            "priority": group["priority"],
            "importance": group.get("importance"),
            "guidance": group.get("guidance"),
            "swapMiB": group.get("swapMiB", 0.0),
            "action": group.get("action"),
        })
        freed += float(group.get("swapMiB") or 0.0)
        if needed_mib and freed >= needed_mib:
            break
    return {
        "schema": "wellmanifest.portalhub/resource-plan/v1",
        "currentSwapPercent": current_swap_percent,
        "targetSwapPercent": target_swap_percent,
        "neededSwapMiB": round(needed_mib, 1),
        "plannedSwapMiB": round(freed, 1),
        "priorityFloor": priority_floor,
        "steps": steps,
        "dryRun": True,
    }


def release(
    steps: Sequence[Mapping[str, Any]],
    *,
    confirm: bool,
    run: Runner | None = None,
) -> dict[str, Any]:
    """Stop the planned groups. Refuses without confirm; never touches a protected id."""
    if not confirm:
        return {
            "schema": "wellmanifest.portalhub/resource-release/v1",
            "ok": False,
            "error": "confirm=true required",
            "released": [],
        }
    runner = run or _run
    released: list[dict[str, Any]] = []
    for step in steps:
        action = str(step.get("action") or "")
        if not action.startswith("systemctl --user stop "):
            released.append({"id": step.get("id"), "ok": False, "error": "unsupported action"})
            continue
        unit = action.removeprefix("systemctl --user stop ").strip()
        if priority_for(unit) == "critical":
            released.append({"id": step.get("id"), "ok": False, "error": "protected priority"})
            continue
        out = runner(["systemctl", "--user", "stop", unit], 20.0)
        released.append({"id": step.get("id"), "ok": True, "unit": unit, "output": out.strip()[:200]})
    return {
        "schema": "wellmanifest.portalhub/resource-release/v1",
        "ok": all(item.get("ok") for item in released) if released else False,
        "released": released,
        "count": len(released),
    }
