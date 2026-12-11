---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "portalhub-api",
  "kind": "service",
  "version": 1,
  "title": "Portalhub HTTP API for portals, VMs and control",
  "status": "accepted",
  "owner": "semcod/portalhub",
  "scope": "repository",
  "updated": "2026-12-11",
  "source_revision": "7c477eb43f1e7025475914b2a1d7b87c604da504",
  "priority": "P1",
  "evidence": ["src/portalhub/server.py", "tests/test_core.py"]
}
---

# Portalhub HTTP API for portals, VMs and control

<!-- docs:section summary -->
## Cel i wynik

The API exposes a read-only view of local portals, subdomains, host health and willmux VMs, plus explicitly gated control actions for existing projects.

<!-- docs:section details -->
## Zakres i rozwiązanie

- `GET /api/menu` — compact CORS-enabled payload from a background VMs snapshot (`vms.stale`, `vms.age_seconds`); never blocks on willmux latency (`Access-Control-Allow-Origin: *`): `wellmanifest.portal/menu/v1` with portals (`name`, `kind`, `port`, `urls`, `status`, `title`), `vms.count`, VM pressure and host health. This is the contract consumed by `portalmenu` from any origin.
- `GET /api/state` — full read-only snapshot: portals, subdomains, containers, system, VMs. No CORS by design.
- `POST /api/vms/action` — `{"id": "docker:name", "action": "freeze"}` proxied to willmux `/api/vms/{id}/action`; only actions reported by willmux are accepted (fail closed); denied unless the caller is loopback or `PORTALHUB_TOKEN` matches `X-Portahub-Token`.
- `POST /api/system/action` — `{"unit": "...", "action": "start|stop|restart"}`; disabled until `PORTALHUB_UNITS` names the allowed user units and the same control gate passes.
- `GET /api/boot` — boot-enabled user/system units and cron inventory; `POST /api/boot/action` and `/api/cron/action` are loopback/token gated, need `confirm`, and system scope needs `PORTALHUB_SYSTEM_CONTROL=1`. Cron edits are limited to the user crontab and `/etc/cron.d/portalhub-managed`; backups go to `~/.local/state/portalhub/backups/`.
- `GET /api/portal/menu` — standard `wellmanifest.portal/menu/v1` (CORS read-only); `/api/menu` remains as compatibility alias.
- `POST /api/portal/control` — request `wellmanifest.portal/control/v1` (grant required), response `wellmanifest.portal/control-decision/v1` (`target{kind,id,scope?}`, `action`, `details?`, `confirmation:"explicit"`, `grant`), decision+receipt; denies with `PORTAL-*` codes.
- `GET /api/portal/report` — `wellmanifest.portal/report/v1` projection with `conformance` deviations.
- `GET /healthz` — liveness. `GET /` — dashboard.

Environment: `PORTALHUB_PORT`, `PORTALHUB_BIND`, `PORTALHUB_WILLMUX`, `PORTALHUB_CONTROL`, `PORTALHUB_TOKEN`, `PORTALHUB_UNITS`.

<!-- docs:section validation -->
## Weryfikacja

```bash
curl -s -H 'Origin: http://example.local' http://127.0.0.1:18880/api/menu | ...
# Access-Control-Allow-Origin: * ; schema portahub.menu/v1 ; 76 portals / 38 VMs
curl -s http://127.0.0.1:18880/api/state
PYTHONPATH=src python -m pytest -q   # 12 tests incl. menu_state_shape
```
Verified on 2026-12-11 against the live service (`portalhub.service`, 0.2.0).

<!-- docs:section risks -->
## Ryzyka i następny krok

`/api/menu` is intentionally public on localhost/LAN because it is read-only; it exposes portal names/ports and aggregate health. Do not add secrets to that payload. Control endpoints fail closed and are loopback/token gated; systemd execution is off by default. Next: add an OpenAPI description if external clients need schema tooling.
