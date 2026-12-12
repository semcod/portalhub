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


_UNITS = {"B": 1 / 1024 / 1024, "KB": 1 / 1024, "kB": 1 / 1024, "MB": 1, "MiB": 1,
          "GB": 1024, "GiB": 1024, "TB": 1024 * 1024, "TiB": 1024 * 1024}
_DOCKER_LAST: dict[str, tuple[float, float, float]] = {}


def _size_mib(token: str) -> float | None:
    token = token.strip()
    for suffix in sorted(_UNITS, key=len, reverse=True):
        if token.endswith(suffix):
            try:
                return float(token[: -len(suffix)]) * _UNITS[suffix]
            except ValueError:
                return None
    return None


def container_pids() -> dict[str, int]:
    """Container name -> init pid, so GPU usage can be attributed to a service."""
    from . import server

    ids = [line.strip() for line in server.run(["docker", "ps", "-q"], 4.0).splitlines() if line.strip()]
    if not ids:
        return {}
    out = server.run(["docker", "inspect", "--format", "{{.Name}} {{.State.Pid}}"] + ids[:200], 8.0)
    found: dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            found[parts[0].lstrip("/")] = int(parts[1])
    return found


def sample_containers(*, now: float | None = None) -> dict[str, dict]:
    """docker stats for every running container: CPU%, RSS and block IO rate."""
    import time

    from . import server

    moment = now if now is not None else time.time()
    rows = server.run(["docker", "stats", "--no-stream", "--format",
                       "{{.Name}}\\t{{.CPUPerc}}\\t{{.MemUsage}}\\t{{.BlockIO}}"], 12.0)
    out: dict[str, dict] = {}
    for line in rows.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        name, cpu, mem, block = (part.strip() for part in parts[:4])
        try:
            cpu_pct = float(cpu.rstrip("%"))
        except ValueError:
            cpu_pct = None
        used = mem.split("/")[0].strip() if mem else ""
        read_token, _, write_token = block.partition("/")
        read_mib, write_mib = _size_mib(read_token), _size_mib(write_token) if write_token else None
        previous = _DOCKER_LAST.get(name)
        span = max(0.05, moment - previous[0]) if previous else 0
        read_rate = write_rate = None
        if previous and read_mib is not None and previous[1] is not None:
            read_rate = round(max(0.0, read_mib - previous[1]) / span, 2)
            write_rate = round(max(0.0, (write_mib or 0) - (previous[2] or 0)) / span, 2)
        _DOCKER_LAST[name] = (moment, read_mib or 0.0, write_mib or 0.0)
        out[name] = {"name": name, "cpu": cpu_pct, "rssMiB": round(_size_mib(used) or 0, 1),
                     "readMBs": read_rate, "writeMBs": write_rate, "gpuMiB": None}
    return out
