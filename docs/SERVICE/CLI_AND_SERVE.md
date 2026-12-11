---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "portalhub-cli-serve",
  "kind": "service",
  "version": 1,
  "title": "Portalhub CLI, web serve and existing-project integration",
  "status": "accepted",
  "owner": "semcod/portalhub",
  "scope": "repository",
  "updated": "2026-12-11",
  "source_revision": "7c477eb43f1e7025475914b2a1d7b87c604da504",
  "priority": "P1",
  "evidence": ["src/portalhub/cli.py", "systemd/portalhub.service", "README.md"]
}
---

# Portalhub CLI, web serve and existing-project integration

<!-- docs:section summary -->
## Cel i wynik

Portalhub runs as a local CLI, a web dashboard/API and a user systemd service; existing projects integrate by calling the API or embedding `portalmenu`.

<!-- docs:section details -->
## Zakres i rozwiązanie

```bash
portalhub serve [--host 0.0.0.0 --port 18880]
portalhub status            # JSON: host/system
portalhub scan              # JSON: portals + system
portalhub vms [--json] [--remote]
portalhub vm-action <vm_id> <action> [--dry-run]
```
Systemd: `systemd/portalhub.service` (user unit, `Restart=always`, port 18880). Live deployment uses a venv and the published package; the repository remains the delivery source.

Existing projects: call `GET /api/menu` from a browser or backend, or embed the widget:
```html
<script src="https://cdn.jsdelivr.net/gh/semcod/portalmenu@v0.1.1/portalmenu.js"
        data-portalmenu-hub="http://192.168.188.212:18880" defer></script>
```
Inside this host use `http://127.0.0.1:18880`; other devices use the LAN IP.

<!-- docs:section validation -->
## Weryfikacja

CLI smoke: `portalhub --version` → 0.2.0; `status`/`vms` return JSON/table; live `portalhub.service` active and `menu.local`/LAN/localhost return 200. `/api/menu` CORS verified with `Origin: http://example.local`.

<!-- docs:section risks -->
## Ryzyka i następny krok

The hub is a read-only LAN service; protecting `/api/menu` requires a reverse proxy or network policy. Publishing a new release must use `goal -a`; the docs change alone does not require a release. Next: add an auth option for multi-tenant LANs.
