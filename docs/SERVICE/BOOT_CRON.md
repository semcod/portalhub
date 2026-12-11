---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "portalhub-boot-cron",
  "kind": "service",
  "version": 1,
  "title": "Portalhub Start & Cron control panel",
  "status": "accepted",
  "owner": "semcod/portalhub",
  "scope": "repository",
  "updated": "2026-12-11",
  "source_revision": "3335fb9337182b7c508ef8150faf30bfa15713bc",
  "priority": "P1",
  "evidence": ["src/portalhub/bootcron.py", "src/portalhub/boot_page.py", "tests/test_core.py"]
}
---

# Portalhub Start & Cron control panel

<!-- docs:section summary -->
## Cel i wynik

One panel lists every boot-enabled user/system unit and the cron inventory, with explicit, gated actions to start/stop/restart/enable/disable/mask and to add/change/delete cron entries.

<!-- docs:section details -->
## Zakres i rozwiązanie

`GET /api/boot` returns enabled units for the user and system manager plus user/system cron entries. `POST /api/boot/action` runs allowlisted systemctl actions; `POST /api/cron/action` edits the user crontab or the managed `/etc/cron.d/portalhub-managed` file. UI: `/boot`. Control requires loopback or `PORTALHUB_TOKEN`, `confirm:true`, and system scope requires `PORTALHUB_SYSTEM_CONTROL=1`; every write keeps a backup in `~/.local/state/portalhub/backups/`. Other `/etc/cron.d` files are shown read-only to avoid breaking package-owned jobs.

<!-- docs:section validation -->
## Weryfikacja

`PYTHONPATH=src python -m pytest -q` covers cron validation and boot input rejection; `/api/boot` and `/boot` are verified on the live service; the panel does not execute actions in tests.

<!-- docs:section risks -->
## Ryzyka i następny krok

systemd and cron are destructive surfaces: system actions rely on passwordless sudo and are off unless explicitly enabled; cron edits are limited to user crontab and one managed file. Next: per-action audit log in URTLog and a read-only mode switch.
