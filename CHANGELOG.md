# Changelog

## [0.3.2] - 2026-12-12

### Features

- Hysteresis band per threshold: `hysteresis` in the alert config overrides the
  global `hysteresisPercent` for one trigger (e.g. `{"swap_percent": 25}`), so a
  wide band on swap no longer loosens `load` as well.
- Each alert in `/api/alerts` now reports `hysteresisPercent` and `band` in its own
  unit, `/api/alerts` exposes a `próg → efektywne %` map, and the alerts table has
  a **Pasmo histerezy** column.
- The "Alerty zasobów" section has a per-threshold row of inputs with
  **Zapisz pasma**; the value is persisted through `POST /api/alerts/config`.

### Fixes

- `POST /api/alerts/config` rejects an unknown threshold, a non-numeric band and a
  value outside `0..100` with `400 {ok:false,error}` instead of an unhandled error.

## [0.3.1] - 2026-12-12

### Features

- Thumbnail cache retention: `~/.cache/portalhub/thumbs` is now bounded by age
  (`PORTALHUB_THUMB_RETENTION_DAYS`, default 7) and by total size
  (`PORTALHUB_THUMB_CACHE_MAX_MB`, default 256 MiB), pruned at most once per
  `PORTALHUB_THUMB_PRUNE_INTERVAL` (default 300 s) from `/api/thumbs`.
- `/api/thumbs` reports `cache` (files, bytes, MB, age of the oldest file,
  retention, limit) and `prune` (removed count, freed bytes, reasons `age`/`size`),
  so the growth of the cache is observable instead of silent.

### Fixes

- Pruning touches only `*.png` inside the thumbnail directory, so a stray file in
  the cache folder can never be deleted by the service.

## [0.3.0] - 2026-12-12

### Features

- New `Narzędzia` ("tools") catalog group with a first-class `tool` kind: a
  curated companion tool wins over its HTTP answer, so `retire` (:18881) and
  `content` (:18882) are visible in the service catalog and in the embeddable
  menu (`/api/portal/menu` now carries `category`/`categoryLabel` per entry)
  instead of hiding among the APIs.
- `menu_portals()` is a pure, testable projection, so the menu payload no longer
  needs a live socket scan to be verified.

### Fixes

- A curated `tool` row is counted as a web service, so it cannot be reported as
  a port without an answer.

## [0.2.9] - 2026-12-12

### Features

- Standardised dataset sections (`dsRender`): one header with count, status, mode
  switch (Tabela / Panele / JSON) and close/restore; per-section refresh diffing
  so only changed sections are rewritten and sorting survives.
- Global search over every dataset with a categorised result section and hit
  highlighting; `Esc` clears, `/` focuses the search box.
- Thumbnails of local URLs (headless Chrome, 10 min cache, LAN gate) with a
  two-column gallery: name, SVG action bar, selection and a missing-card notice.
- SVG resource chart: 10 s samples, 3 min window, grid every 25 %, minute ticks.
- Resource alerts (`swap-high`, `mem-low`, `disk-low`, `load-high`, `psi-memory`)
  with voice, desktop and SMTP e-mail channels, 15 % hysteresis and delivery
  outside the state lock.
- Service catalog: one classified row per port (GUI/TUI/API/ctl/service/raw) with
  real per-row actions (systemd unit, container, locate), stopped containers stay
  startable, per-service CPU/RAM/disk-IO/GPU usage.
- UriBus view: the last 200 bus events with status chips and search integration.
- Deep links (`?q=&cat=&group=&view=grid&grid=`), action traces in the URL
  (`act`/`arg`), click-then-undo toast instead of a confirmation dialog.
- Governed error catalog (`PORTALHUB-CATALOG/NOTIFY/THUMB-001`) with runbooks,
  OpenAPI 0.3.0 covering all ten paths, and a browser smoke test
  (`scripts/ui_smoke.py`, 30 checks).

### Fixes

- Alert delivery no longer deadlocks on its own state lock.
- A LAN browser may preview and alert; destructive control still needs loopback.
- Thumbnails no longer flood the console with 404s; check boxes are no longer
  stretched by the text-input rule.

## [Unreleased]

- Group resource release with per-application priorities, swap first:
  `/api/resources` (groups, priority, swap, plan) and `/api/resources/release`
  (ids + confirm, loopback or token). `critical` groups are never released.
- One batched `systemctl show` for all units: the panel builds in 0.5 s
  instead of 8 s, and `Id=` (printed last by systemd) is parsed per block.

## [0.2.0] - 2026-12-11

- Renamed the project from `portahub` to `portalhub` (canonical package, CLI and service).
- Added `/api/menu` with CORS for embeddable `portalmenu` clients.

## [Unreleased]

## [0.2.9] - 2026-12-11

### Docs
- Update README.md

## [0.2.8] - 2026-12-11

### Docs
- Update README.md

## [0.2.7] - 2026-12-11

### Docs
- Update README.md

## [0.2.6] - 2026-12-11

### Docs
- Update README.md

## [0.2.5] - 2026-12-11

### Docs
- Update README.md

## [0.2.4] - 2026-12-11

### Docs
- Update README.md

## [0.2.3] - 2026-12-11

### Docs
- Update README.md

## [0.2.2] - 2026-12-11

### Docs
- Update README.md

## [0.2.1] - 2026-12-11

### Docs
- Update README.md

## [0.2.0] - 2026-12-11

### Docs
- Update README.md

### Other
- Update uv.lock

## [0.1.1] - 2026-12-11

### Docs
- Update README.md

### Other
- Update .env.example
- Update .gitignore
- Update uv.lock


## [0.1.0] - 2026-12-11

- Initial release: local portal discovery/status dashboard and willmux VMs
  observation/control, packaged as `portalhub` with CLI and user systemd unit.
