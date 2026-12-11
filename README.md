# portalhub


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.2.8-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.10-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-12.4h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.0967 (20 commits)
- 👤 **Human dev:** ~$1239 (12.4h @ $100/h, 30min dedup)

Generated on 2026-12-11 using [openrouter/qwen/qwen3-coder-next](https://openrouter.ai/qwen/qwen3-coder-next)

---

Wspólne menu i panel kontroli dla **wszystkich lokalnych portali** oraz **VMs w willmux**
(`/vms?session=vms`). Jedna strona: localhost, LAN, subdomeny, Docker, systemd i VMs.

## Co pokazuje

- **Portale** — auto-discovery `ss` + mapowania portów Docker + `/etc/hosts`,
  probe HTTP(S) z tytułem i statusem, linki localhost / LAN / tailscale / TLS.
- **Subdomeny** i nazwy lokalne (np. `c2004.local`, `*.clustername.local`).
- **System** — load/CPU, RAM, swap, dysk, PSI, GPU, failed units, pętle restartów,
  timery, top procesy, handlery uribus.
- **VMs (willmux)** — lista z `/api/vms`, stan, CPU/RAM, porty, `novnc_url`,
  oraz akcje oferowane przez willmux (`freeze`, `stop`, …). Link do `/vms`.

## Zwalnianie zasobów (grupy + priorytety, swap najpierw)

Panel **Zwalnianie zasobów** grupuje działające unity użytkownika i pokazuje, ile
swapu trzyma każda z nich. Zaznaczasz grupy i zwalniasz je jednym przyciskiem;
plan liczy, ile swapu trzeba oddać, żeby zejść do celu.

Priorytety (`critical`, `high`, `normal`, `low`, `disposable`) decydują o
kolejności — `disposable` idzie pierwsze, `critical` nigdy nie jest ruszane:

| Priorytet | Domyślnie |
| --- | --- |
| `critical` | `portalhub*`, `urtlog*`, `subactor-hostguard*`, `fixos-guard*` |
| `high` | `shs-watchdog*`, `shs-*`, `willmux*`, `validator*` |
| `normal` | `monag-*`, `fixos-*`, `subactor-*` |
| `low` | `c2004-*`, `koru-*`, `oqllm*` |
| `disposable` | `ollama*`, `twinpilot-*`, `snap.opencode*`, Chrome |

Własne nadpisania (wzorce glob, najdłuższy wygrywa):

```json
// ~/.config/portalhub/priorities.json
{"moj-agent*": "disposable", "baza*": "critical"}
```

```bash
curl -s http://127.0.0.1:18880/api/resources | jq '.plan, .swap'
curl -s -X POST http://127.0.0.1:18880/api/resources/release   -H 'Content-Type: application/json'   -d '{"ids":["unit:ollama.service"],"confirm":true}'
```

### Istotność aplikacji (nie tylko priorytet)

Priorytet to deklaracja, nie dowód. Panel mierzy **aktywność**: dwa pomiary
`CPUUsageNSec` (5–10 s odstępu) dają `cpuMs`, `elapsedS` i `active`. Klasyfikacja:

| Istotność | Warunek | Znaczenie |
| --- | --- | --- |
| `keep` | `critical` albo CPU > 50 ms między pomiarami | praca trwa — nie ruszać |
| `release-first` | bezczynna i priorytet `disposable`/`low` | pierwsza do zwolnienia |
| `optional` | bezczynna, wyższy priorytet | tylko gdy brak innych |
| `unknown` | pierwszy pomiar | odśwież za chwilę |

Każda grupa dostaje `guidance` (zdanie z uzasadnieniem), a plan pomija grupy
`keep`. Pierwszy pomiar po restarcie pokazuje `unknown` — to celowe, lepsze niż
zmyślona aktywność.

Bezpieczeństwo: klient wysyła **identyfikatory**, nigdy komendy; serwer
przelicza plan z aktualnego stanu i odmawia dla `critical`. Wymagane
`confirm=true`, a sterowanie działa tylko z loopback (albo z `PORTALHUB_TOKEN`).
Cel swapu: `PORTALHUB_SWAP_TARGET` (domyślnie 80%).

## Instalacja

```bash
pip install portalhub
portalhub serve            # http://127.0.0.1:18880/
```

Z LAN: `http://<ip-hosta>:18880/`.

## CLI

```bash
portalhub serve [--host 0.0.0.0 --port 18880]
portalhub status           # JSON: system
portalhub scan             # JSON: portale + system
portalhub vms [--json] [--remote]
portalhub vm-action <vm_id> <action>   # np. docker:hw-tic249 freeze
```

## Konfiguracja (env)

| Zmienna | Znaczenie |
|---|---|
| `PORTALHUB_PORT` / `PORTALHUB_BIND` | port i adres UI (domyślnie `18880`, `0.0.0.0`) |
| `PORTALHUB_WILLMUX` | bazowy URL willmux (domyślnie `https://127.0.0.1:7070`) |
| `PORTALHUB_CONTROL` | `loopback` (domyślnie) lub `any` dla akcji z LAN |
| `PORTALHUB_TOKEN` | jeśli ustawiony, akcje wymagają nagłówka `X-Portalhub-Token` |
| `PORTALHUB_UNITS` | lista unitów user dopuszczonych do start/stop/restart |
| `PORTALHUB_WILLMUX_TIMEOUT` | timeout API VMs w sekundach (domyślnie 6) |

**Bezpieczeństwo:** UI jest tylko do odczytu. Akcje (VM i opcjonalnie systemd) są
domyślnie dozwolone wyłącznie z loopbacku; z LAN wymagają `PORTALHUB_TOKEN` lub
`PORTALHUB_CONTROL=any`. Kontrola systemd jest wyłączona, dopóki nie ustawisz
`PORTALHUB_UNITS`. VM actions są ograniczone do listy `actions` zwróconej przez willmux.

## systemd (user)

```bash
mkdir -p ~/.config/systemd/user
cp systemd/portalhub.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now portalhub
```

## Rozwój

```bash
python -m pytest -q
python -m build
goal -a -y        # testy + commit/tag/push + PyPI
```


## License

Licensed under Apache-2.0.
## Dokumentacja

Zobacz [docs/README.md](docs/README.md) (wellmanifest.docs v2).
