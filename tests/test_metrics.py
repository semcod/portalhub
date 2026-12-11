"""Per-process usage: CPU/RAM/IO deltas and honest absence of a measurement."""

from __future__ import annotations

import os

from portalhub import catalog, metrics, server


def test_own_process_yields_rss_and_cpu_after_two_samples():
    pid = os.getpid()
    first = metrics.sample([pid], now=1000.0)
    assert first[pid]["rssMiB"] and first[pid]["rssMiB"] > 0
    assert first[pid]["cpu"] is None  # a delta needs a previous sample
    second = metrics.sample([pid], now=1001.0)
    assert isinstance(second[pid]["cpu"], float)
    assert second[pid]["cpu"] >= 0.0


def test_readers_tolerate_missing_processes():
    assert metrics._stat_ticks(999999) is None
    assert metrics._rss_mib(999999) is None
    assert metrics._io_bytes(999999) is None
    assert metrics.sample([999999], now=5.0) == {}


def test_gpu_mapping_is_parsed_from_nvidia_smi(monkeypatch):
    monkeypatch.setattr(server, "run", lambda *a, **k: "12345, 512\n222, 128\nbroken\n")
    found = metrics.gpu_by_pid()
    assert found == {12345: 512.0, 222: 128.0}


def test_catalog_rows_carry_usage_only_when_it_was_measured():
    built = catalog.build([{"id": "1", "port": 7070, "name": "willmux", "kind": "ui",
                            "process": "willmux", "probe": {"status": 200}, "urls": [],
                            "pid": 4242, "usage": {"cpu": 1.5, "rssMiB": 296.1,
                                                    "readMBs": 0.0, "writeMBs": 0.0,
                                                    "gpuMiB": None}}])
    row = built["rows"][0]
    assert row["pid"] == 4242
    assert row["usage"]["cpu"] == 1.5

    built = catalog.build([{"id": "2", "port": 7071, "name": "other", "kind": "ui",
                            "process": "other", "probe": {}, "urls": []}])
    assert built["rows"][0]["usage"] is None
