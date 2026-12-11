from portahub import server


def test_listeners_parses_ss(monkeypatch):
    sample = (
        'LISTEN 0 4096 127.0.0.1:18081 0.0.0.0:* users:(("docker-proxy",pid=1,fd=3))\n'
        'LISTEN 0 128 *:8080 0.0.0.0:*\n'
    )
    monkeypatch.setattr(server, "run", lambda *a, **k: sample)
    ports = server.listeners()
    assert ports[18081]["process"] == "docker-proxy"
    assert "*" in ports[8080]["addrs"]


def test_docker_ports_mapping(monkeypatch):
    sample = "web\t127.0.0.1:18769->8000/tcp\tUp 2 hours (healthy)\n"
    monkeypatch.setattr(server, "run", lambda *a, **k: sample)
    by_port, containers = server.docker_ports()
    assert by_port[18769]["container"] == "web"
    assert by_port[18769]["target"] == "8000"
    assert containers[0]["mappings"][0]["host"] == 18769


def test_system_action_disabled_without_allowlist(monkeypatch):
    monkeypatch.delenv("PORTAHUB_UNITS", raising=False)
    result = server._system_action("subactor-supervisor.service", "restart")
    assert result["ok"] is False
    assert "PORTAHUB_UNITS" in result["error"]


def test_system_action_allowlist(monkeypatch):
    monkeypatch.setenv("PORTAHUB_UNITS", "demo.service")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: type("P", (), {"returncode": 1, "stdout": "", "stderr": "denied"})())
    result = server._system_action("other.service", "restart")
    assert result["ok"] is False and "not in PORTAHUB_UNITS" in result["error"]


def test_cached_reuses_value():
    server._cache.clear()
    calls = []
    assert server.cached("k", 60, lambda: calls.append(1) or {"v": 1})["v"] == 1
    assert server.cached("k", 60, lambda: calls.append(2) or {"v": 2})["v"] == 1
    assert calls == [1]


def test_ui_contains_vms_section_and_control_route():
    assert "VMs (willmux" in server.INDEX_HTML
    assert "/api/vms/action" in server.INDEX_HTML
    assert "vmAction(" in server.INDEX_HTML
