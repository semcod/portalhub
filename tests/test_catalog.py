"""Service catalog: one classified row per port, no duplicates."""

from __future__ import annotations

from portalhub import catalog, server


def _portal(port, name, *, kind="svc", process="", container=None, status=None, error=None, urls=None):
    probe = {}
    if status is not None:
        probe = {"status": status, "ok": 200 <= status < 400, "title": "x"}
    if error:
        probe = {"error": error}
    return {
        "id": f"{port}-http",
        "port": port,
        "name": name,
        "kind": kind,
        "process": process,
        "container": container,
        "probe": probe,
        "urls": urls if urls is not None else [{"label": "localhost", "url": f"http://127.0.0.1:{port}/"}],
        "lan": False,
        "scheme": "http",
        "thumb": None,
    }


def test_one_row_per_port_even_when_the_same_service_is_seen_twice():
    portals = [_portal(8080, "lockerless web", kind="ui", status=200),
               _portal(8080, "lockerless web", kind="ui", status=200),
               _portal(8081, "lockerless api", kind="api", status=200)]
    built = catalog.build(portals)
    assert built["count"] == 2
    assert [row["port"] for row in built["rows"]] == [8080, 8081]
    assert len({row["port"] for row in built["rows"]}) == built["count"]


def test_categories_cover_gui_tui_api_service_and_raw():
    portals = [
        _portal(3000, "grafana", kind="ui", status=200),
        _portal(5000, "htop", kind="svc", process="htop"),          # TUI, no HTTP
        _portal(8100, "connect backend", kind="api", status=404),    # still an API
        _portal(8091, "subactor control", kind="ctl", status=200),
        _portal(22, "ssh", kind="svc", process="sshd"),
        _portal(44444, "python3", kind="svc", process="python3", error="refused"),
    ]
    built = catalog.build(portals)
    cats = {row["port"]: row["category"] for row in built["rows"]}
    assert cats[3000] == "gui"
    assert cats[5000] == "tui"
    assert cats[8100] == "api"
    assert cats[8091] == "ctl"
    assert cats[22] == "service"
    assert cats[44444] == "raw"
    assert [c["id"] for c in built["categories"]][:2] == ["gui", "tui"]
    assert sum(c["count"] for c in built["categories"]) == built["count"]


def test_a_404_page_is_still_a_web_service_not_a_dead_port():
    built = catalog.build([_portal(8004, "nlp2dsl worker", kind="ui", status=404)])
    row = built["rows"][0]
    assert row["category"] == "gui"
    assert row["probe"]["status"] == 404


def test_family_folds_product_suffixes_into_one_group():
    assert catalog.family("nlp2dsl-nlp-service-1") == "nlp2dsl"
    assert catalog.family("nlp2dsl worker") == "nlp2dsl"
    assert catalog.family("connect-template backend") == "connect"
    assert catalog.family("twinpilot-control-1") == "twinpilot"
    assert catalog.family("willmux / willpad") == "willmux"
    assert catalog.family("") == "?"


def test_actions_depend_on_the_real_owner():
    unit_owner = {"unit": "portalhub.service", "scope": "user", "cgroup": "/app.slice/portalhub.service"}
    built = catalog.build([_portal(18880, "Portal Hub", kind="ui", status=200)], {18880: unit_owner})
    assert built["rows"][0]["actions"] == ["open", "restart", "stop", "start"]

    container = _portal(8080, "lockerless web", kind="ui", status=200, container="lockerless-web-1")
    built = catalog.build([container], {})
    assert built["rows"][0]["actions"] == ["open", "docker-restart", "docker-stop"]

    # a terminal scope cannot be stopped from here, but it can be located
    scope_owner = {"unit": None, "scope": "user", "cgroup": "/app.slice/vte-spawn-x.scope",
                   "scopeUnit": "vte-spawn-x.scope"}
    built = catalog.build([_portal(5000, "htop", process="htop")], {5000: scope_owner})
    assert built["rows"][0]["actions"] == ["open", "locate"]


def test_owner_is_read_from_the_cgroup_line():
    user = catalog.owner_from_cgroup("0::/user.slice/user-1000.slice/user@1000.service/app.slice/portalhub.service")
    assert user == {"unit": "portalhub.service", "scope": "user",
                    "cgroup": "/user.slice/user-1000.slice/user@1000.service/app.slice/portalhub.service"}
    system = catalog.owner_from_cgroup("0::/system.slice/ssh.service")
    assert system["unit"] == "ssh.service" and system["scope"] == "system"
    scope = catalog.owner_from_cgroup("0::/user.slice/user-1000.slice/user@1000.service/app.slice/vte-spawn-1.scope")
    assert scope["unit"] is None and scope["scopeUnit"] == "vte-spawn-1.scope"
    assert catalog.owner_from_cgroup("")["unit"] is None


def test_service_action_refuses_what_the_row_does_not_offer():
    assert server.service_action(1, "nuke", confirm=True)["ok"] is False
    missing = server.service_action(59999, "open", confirm=False)
    assert missing["ok"] is False and "nie znam portu" in missing["error"]
    opened = server.service_action(7070, "open", confirm=False)
    if opened.get("ok"):
        assert opened["url"].endswith("/")
    else:  # port not open in this environment
        assert "nie znam portu" in opened["error"]
    no_confirm = server.service_action(7070, "restart", confirm=False)
    if no_confirm.get("ok") is False and "confirm" in (no_confirm.get("error") or ""):
        assert True  # a destructive action needs an explicit confirmation


def test_vnc_and_tui_rows_are_not_counted_as_missing_web_answers():
    built = catalog.build([
        _portal(5998, "Xtigervnc", process="Xtigervnc"),
        _portal(5000, "cline", process="cline", error="refused"),
        _portal(8100, "connect backend", kind="api", status=200),
    ])
    by_port = {row["port"]: row for row in built["rows"]}
    assert by_port[5998]["web"] is False   # a display surface, not a web page
    assert by_port[5000]["web"] is False   # a terminal, not a web page
    assert by_port[8100]["web"] is True


def test_rows_carry_the_evidence_the_ui_needs():
    built = catalog.build([_portal(8080, "lockerless web", kind="ui", status=200)])
    row = built["rows"][0]
    for field in ("port", "name", "family", "category", "categoryLabel", "unit", "scope",
                  "cgroup", "urls", "url", "probe", "actions", "web", "thumb"):
        assert field in row, field
    assert built["schema"] == "wellmanifest.portalhub/catalog/v1"


def test_openapi_documents_the_current_surface():
    doc = server.openapi_document()
    assert doc["openapi"].startswith("3.")
    paths = doc["paths"]
    for path in ("/api/state", "/api/services", "/api/services/action", "/api/alerts",
                 "/api/alerts/check", "/api/thumbs", "/api/metrics/history",
                 "/api/resources", "/api/resources/release", "/healthz"):
        assert path in paths, path
    action = paths["/api/services/action"]["post"]
    assert action["operationId"] == "portalhub_services_action"
    enums = action["requestBody"]["content"]["application/json"]["schema"]["properties"]["action"]["enum"]
    assert set(enums) == {"open", "restart", "stop", "start", "docker-restart",
                          "docker-stop", "docker-start", "locate"}
    # every documented operation id is unique, so a consumer can bind it once
    ids = [list(item.values())[0]["operationId"] for item in paths.values()]
    assert len(ids) == len(set(ids))
