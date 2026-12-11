from portalhub import willmux


def test_fetch_vms_shape(monkeypatch):
    monkeypatch.setattr(
        willmux,
        "_request",
        lambda path, **kwargs: {
            "resources": {"cpu_count": 16, "pressure": "high"},
            "items": [{"id": "docker:a", "actions": ["freeze", "stop"], "state": "running"}],
        },
    )
    data = willmux.fetch_vms()
    assert data["ok"] is True
    assert data["resources"]["cpu_count"] == 16
    assert data["items"][0]["id"] == "docker:a"


def test_fetch_vms_fails_soft(monkeypatch):
    def boom(path, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(willmux, "_request", boom)
    data = willmux.fetch_vms()
    assert data["ok"] is False and data["items"] == [] and "offline" in data["error"]


def test_control_rejects_unknown_action(monkeypatch):
    calls = []
    monkeypatch.setattr(willmux, "_request", lambda *a, **k: calls.append(1) or {})
    result = willmux.control_vm("docker:a", "explode")
    assert result["ok"] is False
    assert "not allowed" in result["error"]
    assert calls == []


def test_control_honours_actions_offered_by_willmux(monkeypatch):
    def fake(path, **kwargs):
        if kwargs.get("method") == "POST":
            return {"ok": True, "action": "freeze"}
        return {"items": [{"id": "docker:a", "actions": ["freeze"]}]}

    monkeypatch.setattr(willmux, "_request", fake)
    assert willmux.control_vm("docker:a", "stop")["ok"] is False
    assert willmux.control_vm("docker:a", "freeze")["ok"] is True


def test_control_rejects_unknown_vm(monkeypatch):
    monkeypatch.setattr(willmux, "_request", lambda path, **kwargs: {"items": []})
    result = willmux.control_vm("docker:missing", "stop")
    assert result["ok"] is False and "unknown VM" in result["error"]
