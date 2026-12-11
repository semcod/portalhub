"""The UriBus view: normalised rows, bounded to 200, honest when the bus is down."""

from __future__ import annotations

import json

from portalhub import uribus


def _raw(**over):
    event = {
        "event_id": "evt-1", "actor": "shs", "kind": "log", "log_type": "lifecycle",
        "stage": "completed", "status": "succeeded", "schema": "uritime.urtlog.record/v2",
        "source": "dsl", "repository": "semcod/shs", "run_id": "run-1",
        "sensitivity": "internal", "summary": "", "call_path": "/evt-1",
        "dsl": "LOG URT(at=2026-12-11T22:46:18Z) URI(proc://shs/core/sensor_read)",
        "uri": {"action": "sensor_read", "op_path": "op/proc/shs/core/sensor_read"},
        "urt": {"at": "2026-12-11T22:46:18.645399Z"},
    }
    event.update(over)
    return event


def test_events_are_flat_newest_first_and_bounded(monkeypatch):
    payload = {"count": 3, "events": [
        _raw(event_id="a", urt={"at": "2026-12-11T10:00:00Z"}),
        _raw(event_id="b", urt={"at": "2026-12-11T12:00:00Z"}),
        _raw(event_id="c", urt={"at": "2026-12-11T11:00:00Z"}),
    ]}

    class _Response:
        def read(self):
            return json.dumps(payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(uribus.urllib.request, "urlopen", lambda url, timeout=0: _Response())
    result = uribus.events(200)
    assert result["schema"] == "wellmanifest.portalhub/uribus/v1"
    assert result["available"] is True
    assert [row["id"] for row in result["events"]] == ["b", "c", "a"]  # newest first
    first = result["events"][0]
    assert first["actor"] == "shs" and first["status"] == "succeeded"
    assert first["action"] == "sensor_read"
    assert first["at"].startswith("2026-12-11T12:00")
    assert result["statuses"] == {"succeeded": 3}


def test_empty_summary_falls_back_to_the_dsl(monkeypatch):
    class _Response:
        def read(self):
            return json.dumps({"count": 1, "events": [_raw()]}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(uribus.urllib.request, "urlopen", lambda url, timeout=0: _Response())
    row = uribus.events(1)["events"][0]
    assert row["summary"].startswith("LOG URT")


def test_limit_is_clamped_to_two_hundred(monkeypatch):
    seen = {}

    class _Response:
        def read(self):
            return json.dumps({"count": 0, "events": []}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake(url, timeout=0):
        seen["url"] = url
        return _Response()

    monkeypatch.setattr(uribus.urllib.request, "urlopen", fake)
    assert uribus.events(5000)["limit"] == uribus.MAX_EVENTS
    assert "limit=200" in seen["url"]
    assert uribus.events(0)["limit"] == uribus.MAX_EVENTS  # 0 means the default window


def test_a_down_bus_is_reported_not_invented(monkeypatch):
    def boom(url, timeout=0):
        raise OSError("connection refused")

    monkeypatch.setattr(uribus.urllib.request, "urlopen", boom)
    result = uribus.events(200)
    assert result["available"] is False
    assert result["events"] == [] and result["count"] == 0
    assert "refused" in result["error"]
    assert result["uri"].startswith("http")
