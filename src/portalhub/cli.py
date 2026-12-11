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
