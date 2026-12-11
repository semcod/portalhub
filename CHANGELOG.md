# Changelog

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
