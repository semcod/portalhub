from portalhub import server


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
    monkeypatch.delenv("PORTALHUB_UNITS", raising=False)
    result = server._system_action("subactor-supervisor.service", "restart")
    assert result["ok"] is False
    assert "PORTALHUB_UNITS" in result["error"]


def test_system_action_allowlist(monkeypatch):
    monkeypatch.setenv("PORTALHUB_UNITS", "demo.service")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: type("P", (), {"returncode": 1, "stdout": "", "stderr": "denied"})())
    result = server._system_action("other.service", "restart")
    assert result["ok"] is False and "not in PORTALHUB_UNITS" in result["error"]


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


def test_all_views_get_the_same_personauth_header():
    for view in (server.INDEX_HTML, server.BOOT_HTML, server.INTEGRATIONS_HTML):
        rendered = server.with_portal_header(view)
        assert f"<body>{server.PORTAL_HEADER}" in rendered
        assert rendered.count(server.PORTAL_HEADER) == 1


def test_personauth_menu_keeps_upstream_links_and_order(monkeypatch):
    import io
    import json

    paths = ["https://z.test", "https://a.test"]
    menu = {
        "schema": "wellmanifest.portal/menu/v1",
        "generatedAt": "2026-12-18T00:00:00+00:00",
        "health": {},
        "portals": [
            {"name": name, "kind": "ui", "urls": [{"label": "tls", "url": url}]}
            for name, url in zip(("Zulu", "Alpha"), paths)
        ],
    }

    def urlopen(url, timeout):
        assert url == "https://personauth.com/api/v1/portal/menu"
        assert timeout > 0
        return io.BytesIO(json.dumps(menu).encode())

    monkeypatch.setattr(server.urllib.request, "urlopen", urlopen)
    assert server.personauth_menu() == menu


def test_menu_state_shape(monkeypatch):
    server._cache.clear()
    monkeypatch.setattr(server, "portal_rows", lambda: [{
        "name": "Demo UI", "kind": "ui", "port": 1234,
        "urls": [{"label": "localhost", "url": "http://127.0.0.1:1234/"}],
        "probe": {"status": 200, "title": "Demo"},
    }, {"name": "db", "kind": "svc", "port": 5432, "urls": [], "probe": {}}])
    monkeypatch.setattr(server, "system_state", lambda: {"load": {"load1": 1.0}, "memory": {"used_percent": 10.0}, "disk": {"free_gib": 20.0}})
    monkeypatch.setattr(server, "vms_snapshot", lambda max_age=10.0: {"items": [{"id": "docker:a"}], "resources": {"pressure": "low"}, "error": None, "stale": False, "age_seconds": 0.0})
    payload = server.menu_state()
    assert payload["schema"] == "wellmanifest.portal/menu/v1"
    assert [p["name"] for p in payload["portals"]] == ["Demo UI"]
    assert payload["vms"]["count"] == 1
    assert payload["health"]["load1"] == 1.0


def test_menu_discovery_labels_legacy_and_canonical_routes():
    paths = server.openapi_document()["paths"]
    assert paths["/api/menu"]["get"]["deprecated"] is True
    assert paths["/api/portal/menu"]["get"]["responses"]["200"]["description"] == "wellmanifest.portal/menu/v1"
    assert paths["/api/services"]["get"]["responses"]["200"]["description"] == "wellmanifest.portalhub/catalog/v1"


def test_vms_snapshot_returns_cached_and_schedules_refresh(monkeypatch):
    server._vms_state = {"ok": True, "items": [{"id": "docker:a"}], "resources": {}, "error": None}
    server._vms_at = 0.0
    server._vms_refreshing = False
    started = []
    monkeypatch.setattr(server.threading, "Thread", lambda *a, **k: type("T", (), {"start": lambda self: started.append(1)})())
    data = server.vms_snapshot()
    assert data["items"][0]["id"] == "docker:a"
    assert data["stale"] is True
    assert started


def test_valid_cron_fields():
    from portalhub.bootcron import valid_cron
    assert valid_cron("* * * * * /bin/true", system=False)
    assert not valid_cron("* * * * *", system=False)
    assert valid_cron("* * * * * root /bin/true", system=True)
    assert not valid_cron("* * * * * /bin/true\nrm -rf /", system=False)


def test_boot_action_rejects_bad_input():
    from portalhub.bootcron import boot_action
    assert boot_action("root", "x.service", "start")["ok"] is False
    assert boot_action("user", "x.service", "explode")["ok"] is False
    assert boot_action("user", "../x.service", "stop")["ok"] is False


def test_cron_action_rejects_bad_scope_and_line(monkeypatch):
    from portalhub import bootcron
    assert bootcron.cron_action("root", "add", line="* * * * * x")["ok"] is False
    assert bootcron.cron_action("user", "add", line="* * * * *")["ok"] is False


def test_portalmenu_asset_is_packaged():
    from pathlib import Path
    asset = Path(__file__).parents[1] / "src/portalhub/static/portalmenu.js"
    assert asset.is_file() and "portal-menu" in asset.read_text(encoding="utf-8")


def test_integrations_page_mentions_hub_asset():
    from portalhub.integrations_page import INTEGRATIONS_HTML
    assert "/portalmenu.js" in INTEGRATIONS_HTML and "data-portalmenu" in INTEGRATIONS_HTML
    assert "fetch('/api/services')" in INTEGRATIONS_HTML
    assert 'data-menu-path="/api/portal/menu"' in server.with_portal_header(INTEGRATIONS_HTML)


def test_portal_control_requires_standard_fields():
    from portalhub.server import portal_control
    base = {"schema": "wellmanifest.portal/control/v1", "target": {"kind": "unit", "id": "x.service"}, "action": "restart"}
    assert portal_control(base)["decision"] == "deny"
    missing_grant = {**base, "confirmation": "explicit"}
    assert portal_control(missing_grant)["decision"] == "deny"
    dec = portal_control({**base, "confirmation": "explicit", "grant": "capability://portal/control/v1"})
    assert dec["schema"] == "wellmanifest.portal/control-decision/v1"


def test_portal_report_shape(monkeypatch):
    server._cache.clear()
    monkeypatch.setattr(server, "menu_state", lambda: {"portals": [{"name": "x"}], "vms": {"count": 1, "stale": False}})
    report = server.portal_report()
    assert report["schema"] == "wellmanifest.portal/report/v1"
    assert set(["observations", "proposals", "grants", "executions", "receipts"]).issubset(report)
    assert "conformance" in report


def test_ecosystem_menu_asset():
    from pathlib import Path
    asset = Path(__file__).parents[1] / "src/portalhub/static/ecosystem-menu.js"
    assert asset.is_file() and "heyasa-eco" in asset.read_text(encoding="utf-8")
    assert "data-eco-orientation" in asset.read_text(encoding="utf-8") and "syncLinks" in asset.read_text(encoding="utf-8") and "ICON_PATHS" in asset.read_text(encoding="utf-8")
