"""Per-process resource usage for the service catalog.

The catalog knows *which pid* owns a port, so the page can show how much CPU,
RAM, GPU memory and disk I/O that service actually uses. Everything here is a
cheap read of ``/proc`` plus one ``nvidia-smi`` call; the deltas (CPU, I/O) need
two samples, so the server's existing 10 s sampler drives this module.
"""

from __future__ import annotations

import os
from pathlib import Path

CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
_LAST: dict[int, tuple[float, int, int, int]] = {}


def _stat_ticks(pid: int) -> int | None:
    """utime + stime in clock ticks."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None
    try:
        return int(fields[11]) + int(fields[12])
    except (IndexError, ValueError):
        return None


def _rss_mib(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError):
        return None
    return None


def _io_bytes(pid: int) -> tuple[int, int] | None:
    """read_bytes + write_bytes (real block I/O, not the page cache)."""
    try:
        text = Path(f"/proc/{pid}/io").read_text()
    except OSError:
        return None
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key in {"read_bytes", "write_bytes"}:
            try:
                values[key] = int(value.strip())
            except ValueError:
                return None
    if len(values) < 2:
        return None
    return values["read_bytes"], values["write_bytes"]


def gpu_by_pid() -> dict[int, float]:
    """GPU memory per pid in MiB (``nvidia-smi`` has no per-process utilisation)."""
    from . import server  # local import: server owns the bounded subprocess runner

    out = server.run(["nvidia-smi", "--query-compute-apps=pid,used_memory",
                      "--format=csv,noheader,nounits"], 2.0)
    found: dict[int, float] = {}
    for line in out.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            found[int(parts[0])] = float(parts[1])
        except ValueError:
            continue
    return found


def sample(pids: list[int] | tuple = (), *, now: float | None = None,
           gpu: dict[int, float] | None = None) -> dict[int, dict]:
    """Usage for every pid that still exists; deltas use the previous sample."""
    import time

    moment = now if now is not None else time.time()
    gpu = gpu_by_pid() if gpu is None else gpu
    out: dict[int, dict] = {}
    for pid in {int(pid) for pid in pids if pid}:
        ticks = _stat_ticks(pid)
        if ticks is None:
            _LAST.pop(pid, None)
            continue
        io = _io_bytes(pid)
        previous = _LAST.get(pid)
        cpu = read_rate = write_rate = None
        if previous:
            prev_ts, prev_ticks, prev_read, prev_write = previous
            span = max(0.05, moment - prev_ts)
            cpu = round(100.0 * max(0, ticks - prev_ticks) / (CLK_TCK * span), 1)
            if io:
                read_rate = round(max(0, io[0] - prev_read) / span / 1024 / 1024, 2)
                write_rate = round(max(0, io[1] - prev_write) / span / 1024 / 1024, 2)
        _LAST[pid] = (moment, ticks, io[0] if io else 0, io[1] if io else 0)
        out[pid] = {
            "pid": pid,
            "cpu": cpu,
            "rssMiB": _rss_mib(pid),
            "readMBs": read_rate,
            "writeMBs": write_rate,
            "gpuMiB": gpu.get(pid),
        }
    for gone in [pid for pid in _LAST if pid not in out]:
        _LAST.pop(gone, None)
    return out
