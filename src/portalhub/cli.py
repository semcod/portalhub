"""Command line interface for portalhub."""

from __future__ import annotations

import argparse
import json
import sys

from . import willmux

try:
    from importlib.metadata import version as _dist_version

    __version__ = _dist_version("portalhub")
except Exception:  # pragma: no cover - source checkout
    from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="portalhub",
        description="Local portal and willmux VM observation/control hub.",
    )
    parser.add_argument("--version", action="version", version=f"portalhub {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="start the web UI and API")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)

    sub.add_parser("status", help="print host and system state as JSON")

    scan = sub.add_parser("scan", help="discover local portals as JSON")
    scan.add_argument("--json", action="store_true", help="JSON output (default)")

    vms = sub.add_parser("vms", help="list willmux VMs")
    vms.add_argument("--json", action="store_true")
    vms.add_argument("--remote", action="store_true", help="include remote VMs")

    action = sub.add_parser("vm-action", help="run one action offered by willmux for a VM")
    action.add_argument("vm_id")
    action.add_argument("action")
    action.add_argument("--dry-run", action="store_true", help="show the offered actions without calling willmux")

    res = sub.add_parser("resources", help="grupy zasobów: list, plan, release")
    res_sub = res.add_subparsers(dest="res_command", required=True)
    res_list = res_sub.add_parser("list", help="grupy z priorytetem, swapem i istotnością")
    res_list.add_argument("--json", action="store_true")
    res_list.add_argument("--top", type=int, default=25)
    res_plan = res_sub.add_parser("plan", help="plan zwolnienia do celu swapu")
    res_plan.add_argument("--json", action="store_true")
    res_release = res_sub.add_parser("release", help="zatrzymaj wybrane grupy")
    res_release.add_argument("--ids", required=True, help="id grupy, oddzielone przecinkami")
    res_release.add_argument("--confirm", action="store_true", help="wymagane, żeby naprawdę zatrzymać")
    res_release.add_argument("--json", action="store_true")

    services = sub.add_parser("services", help="katalog usług: jedna tabela, bez duplikatów")
    services.add_argument("--json", action="store_true")
    services.add_argument("--cat", default="", help="gui|tui|api|ctl|service|raw")

    alerts = sub.add_parser("alerts", help="alerty zasobów: show, check, test")
    alerts_sub = alerts.add_subparsers(dest="alerts_command", required=True)
    al_show = alerts_sub.add_parser("show", help="bieżące alerty, progi i kanały jako JSON")
    al_show.add_argument("--json", action="store_true", help="JSON (domyślnie i tak JSON)")
    al_check = alerts_sub.add_parser("check", help="oceń progi i wyślij powiadomienia")
    al_check.add_argument("--dry-run", action="store_true", help="tylko oceń, nic nie wysyłaj")
    alerts_sub.add_parser("test", help="wyślij powiadomienie testowe wszystkimi kanałami")

    uri = sub.add_parser("uri", help="wywołaj Action URI, np. uri://portalhub/resources/list")
    uri.add_argument("action_uri")
    uri.add_argument("--ids", default="")
    uri.add_argument("--confirm", action="store_true")
    uri.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        from .server import serve as serve_server

        serve_server(getattr(args, "host", None), getattr(args, "port", None))
        return 0
    if args.command == "vms":
        data = willmux.fetch_vms(include_remote=args.remote)
        if args.json or not data["ok"]:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0 if data["ok"] else 1
        for item in data["items"]:
            print(
                f"{item.get('id', ''):<32} {item.get('state', '?'):<9} "
                f"{item.get('name', '')} {item.get('cpu_pct', '')} {item.get('mem_usage', '')}"
            )
        return 0
    if args.command == "vm-action":
        if args.dry_run:
            item, data = willmux.find_vm(args.vm_id)
            print(json.dumps({
                "dry_run": True,
                "found": item is not None,
                "actions": sorted((item or {}).get("actions") or []),
                "would": args.action,
                "vms_error": data.get("error"),
            }, ensure_ascii=False, indent=2))
            return 0 if item is not None else 1
        result = willmux.control_vm(args.vm_id, args.action)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    if args.command == "resources":
        if args.res_command == "list":
            return _resources_list(args.json, args.top)
        if args.res_command == "plan":
            from . import server

            snap = _warm_snapshot()
            _print(snap.get("plan") or {}, True)
            return 0
        return _resources_release(
            [item for item in args.ids.split(",") if item], args.confirm, args.json
        )
    if args.command == "services":
        from . import server

        data = server.service_catalog()
        rows = [r for r in data["rows"] if not args.cat or r["category"] == args.cat]
        if args.json:
            _print({**data, "rows": rows, "count": len(rows)}, True)
            return 0
        print(f"{len(rows)} usług w {len(data['categories'])} kategoriach")
        print(f"{'KATEGORIA':<16} {'PORT':>6}  {'NAZWA':<34} {'STATUS':<22} AKCJE")
        for row in rows:
            probe = row.get("probe") or {}
            state = ("HTTP %s" % probe["status"]) if probe.get("status") else (probe.get("error") or "TCP")
            print(f"{row['category']:<16} {row['port']:>6}  {row['name'][:34]:<34} {state[:22]:<22} "
                  f"{','.join(row['actions']) or 'brak'}")
        return 0
    if args.command == "alerts":
        return _alerts(args)
    if args.command == "uri":
        return _uri(args.action_uri, [item for item in args.ids.split(",") if item], args.confirm, args.json)
    if args.command in {"status", "scan"}:
        from . import server

        data = server.system_state() if args.command == "status" else {
            "portals": server.portal_rows(),
            "system": server.system_state(),
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    parser.error("unknown command")
    return 2

def _alerts(args) -> int:
    from . import notify, server

    if args.alerts_command == "show":
        _print(notify.status(server.system_state()), True)
        return 0
    if args.alerts_command == "check":
        result = notify.check(server.system_state(), dry_run=args.dry_run)
        _print(result, True)
        return 0 if not result["alerts"] else 3
    alert = {"code": "test", "title": "Test powiadomienia PortalHub",
             "detail": "wywołane z CLI", "severity": "bad",
             "speech": "Test powiadomień PortalHub. Zasoby są w porządku."}
    channels = notify.dispatch([alert], subject="PortalHub: test powiadomienia",
                               intro="To jest test powiadomień o zasobach.")
    _print({"ok": True, "channels": channels}, True)
    return 0

def _print(data, as_json: bool) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))



def _warm_snapshot():
    """Two samples ~1.2 s apart, so a one-shot CLI call already knows activity."""
    import time

    from . import server

    server._cache.pop("resources", None)  # noqa: SLF001 - same package
    server.resources_snapshot()
    time.sleep(1.2)
    server._cache.pop("resources", None)  # noqa: SLF001
    return server.resources_snapshot()

def _resources_list(as_json: bool, top: int) -> int:
    from . import server

    snap = _warm_snapshot()
    if as_json:
        _print(snap, True)
        return 0
    swap = snap.get("swap") or {}
    plan = snap.get("plan") or {}
    print(f"swap {swap.get('swapPercent')}% / cel {plan.get('targetSwapPercent')}%  "
          f"| do oddania {plan.get('plannedSwapMiB')} MiB z {len(plan.get('steps') or [])} grup")
    print(f"{'GRUPA':<52} {'PRIORYTET':<11} {'SWAP MiB':>9}  ISTOTNOŚĆ")
    for group in (snap.get("groups") or [])[:top]:
        name = (group.get("label") or group["name"])[:52]
        print(f"{name:<52} {group['priority']:<11} "
              f"{group['swapMiB']:>9.1f}  {group['importance']} — {group['guidance']}")
    return 0


def _resources_release(ids: list[str], confirm: bool, as_json: bool) -> int:
    from . import server

    result = server.resources_release(ids, confirm=confirm)
    if as_json:
        _print(result, True)
    else:
        print(f"ok={result.get('ok')} count={result.get('count')} error={result.get('error', '')}")
        for item in result.get("released") or []:
            print(f"  {item.get('id')}: {'ok' if item.get('ok') else item.get('error')}")
    return 0 if result.get("ok") else 1


def _uri(action_uri: str, ids: list[str], confirm: bool, as_json: bool) -> int:
    """Deterministic Action URI dispatch (wellmanifest/nl-uri-dsl-llm), no LLM."""
    from . import server

    route = action_uri.removeprefix("uri://portalhub/").strip("/")
    if route == "resources/list":
        return _resources_list(as_json, 25)
    if route == "resources/release":
        return _resources_release(ids, confirm, as_json)
    if route == "system/state":
        _print(server.system_state(), True)
        return 0
    known = [op["uri"] for op in server.resources_operations()["operations"]]
    print(f"nieznana akcja: {action_uri}", file=sys.stderr)
    print("dostępne: " + ", ".join(known), file=sys.stderr)
    return 2
