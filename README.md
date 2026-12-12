# portalhub


## Weryfikacja

```bash
# szybko, offline, bez przeglądarki (86 testów)
python3 -m pytest

# 29 sprawdzeń w prawdziwej przeglądarce (Playwright + Chrome)
python3 scripts/ui_smoke.py --base-url http://127.0.0.1:18880/

# to samo przez pytest, tylko gdy wiemy, że instancja działa
PORTALHUB_UI_SMOKE=http://127.0.0.1:18880/ python3 -m pytest tests/test_ui_smoke.py
```

`scripts/ui_smoke.py` sprawdza: liczbę sekcji, pojedynczy katalog usług, brak
starych tabel, kafelki, wykres SVG, kanały alertów, miniatury, chipsy kategorii,
selektor grupowania, akcje w wierszach, trzy tryby, filtr kategorii, grupowanie po
rodzinie, ślad akcji w URL, galerię (pasek karty, ikony SVG, 2 kolumny, Esc),
wyszukiwanie globalne + reset, zamrożenie/zamknięcie/przywrócenie sekcji oraz
pauzę i wznowienie. Kod wyjścia ≠ 0 przy błędzie lub błędzie w konsoli.

Kody diagnostyczne (np. `PORTALHUB-CATALOG-001`, `PORTALHUB-NOTIFY-001`,
`PORTALHUB-THUMB-001`) są zarejestrowane w [`errors/catalog.v1.json`](errors/catalog.v1.json)
razem z runbookami; test `tests/test_error_catalog.py` pilnuje zgodności katalogu
z kodami, które naprawdę zwraca API.

## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.2.9-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.10-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-13.2h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.0972 (21 commits)
- 👤 **Human dev:** ~$1318 (13.2h @ $100/h, 30min dedup)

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

## Interfejsy (CLI, REST, MCP, A2A, gRPC)

| Warstwa | Status | Jak |
| --- | --- | --- |
| **CLI** | działa | `portalhub resources list\|plan\|release`, `portalhub uri <action-uri>` |
| **REST** | działa | `GET /api/resources`, `POST /api/resources/release`, `GET /api/operations`, `GET /api/openapi` |
| **MCP** | przez `urirun` | rejestr tras → `urirun-connector-mcp` (`GET /routes` → narzędzia MCP → `POST /run`) |
| **A2A** | przez `urirun` | ten sam rejestr → `urirun-connector-a2a` (Agent Card z `/routes`) |
| **gRPC** | brak | nie ma go w tym stacku (ani w `urirun-connectors`, ani w standardach `wellmanifest/nl-*`) |

### Podglądy URL (miniatury, cache 10 min)

#### Retencja cache: wiek + limit rozmiaru

Katalog `~/.cache/portalhub/thumbs` nie rośnie w nieskończoność. Przy każdym
`/api/thumbs` — nie częściej niż raz na `PORTALHUB_THUMB_PRUNE_INTERVAL`
(domyślnie 300 s) — usuwane są pliki starsze niż `PORTALHUB_THUMB_RETENTION_DAYS`
(domyślnie 7 dni), a następnie najstarsze pliki, dopóki katalog nie zmieści się
w `PORTALHUB_THUMB_CACHE_MAX_MB` (domyślnie 256 MB).

Odpowiedź `/api/thumbs` raportuje:

```json
{
  "cache": {"files": 65, "bytes": 2200000, "megabytes": 2.098,
            "oldestAgeSeconds": 3600.0, "retentionDays": 7.0, "limitMegabytes": 256.0},
  "prune": {"removed": 0, "freedBytes": 0, "keptFiles": 65, "reasons": []}
}
```

`prune` jest `null`, gdy interwał jeszcze nie minął (żadnego skanowania katalogu
przy każdym żądaniu), a `reasons` mówi, co zadziałało: `age` albo `size`.
Sprzątane są wyłącznie pliki `*.png` w tym katalogu — nic, czego usługa sama nie
utworzyła.

#### Przeglądarka miniatur (siatka 2 kolumn)

#### Pasek karty: nazwa, akcje i ikony SVG

Każda karta w siatce ma **listwę** z lewej nazwę usługi, z prawej akcje jako
**ikony SVG** (inline `<symbol>`, nie emoji):

| Ikona | Znaczenie |
| --- | --- |
| strzałka w ramce | otwórz stronę |
| okrągła strzałka | `restart` jednostki / `docker-restart` |
| kwadrat | `stop` / `docker-stop` |
| trójkąt | `start` |
| kontener | proces należy do kontenera |
| tarcza | proces systemowy (bez kontenera) |
| celownik | `locate` — pokaż grupę w „Zwalnianiu zasobów” |
| kwadrat z ptakiem | **zaznacz** usługę do akcji zbiorczej |
| kłódka | **nie można zaznaczyć** — brak jednostki systemd i kontenera |

Zaznaczone karty mają pomarańczową ramkę, a na górze pojawia się pasek
`zaznaczono N · zatrzymaj zaznaczone · wyczyść`. Wybór trwa w `localStorage`
(`ph.ds.sel`).

#### Każda akcja zostawia ślad w adresie (debug)

Kliknięcie dowolnej akcji dopisuje do URL `act` i `arg`, a stopka pokazuje
ostatnią akcję z czasem i licznikiem:

```
/?act=filter&arg=svc%3Agui&cat=gui      # klik w chip kategorii
/?act=gallery&arg=wszystkie             # otwarcie siatki
/?act=select&arg=8088%3Aon              # zaznaczenie usługi
/?act=svc%3Arestart&arg=7070            # restart jednostki
/?act=mode&arg=res%3Apanels             # przełączenie trybu sekcji
```

Stopka: `akcja: filter svc:gui · 22:10:44 · #1`. Wklejenie takiego linku
odtwarza ślad (`readUrl()`), więc zrzut ekranu + URL wystarczą do reprodukcji.
`window.__phTrace()` zwraca ostatni wpis z konsoli.



Klik w dowolną miniaturę (tabela lub panele) albo w przycisk **▣ Miniatury**
otwiera pełnoekranową przeglądarkę:

- **2 kolumny** szerokich miniatur (`repeat(2, minmax(0,1fr))`, na wąskim ekranie
  jedna kolumna), tło nieprzezroczyste, `Esc` zamyka,
- pod każdą miniaturą **jedna linia informacji z ikonografiką**:
  `● status ▪ :port ■ kontener/proces ▪ rodzaj ▸ tytuł ▪ wiek podglądu ▸ otwórz ↻`
  (kropka = HTTP/TCP, `▪` = pole, `■` = kontener, `▸` = link, `↻` = odśwież tę miniaturę),
- klik w miniaturę **powiększa** ją na całą szerokość siatki (`grid-column:1/-1`),
- kolejność: kliknięta miniatura, potem świeże (`fresh`), na końcu brakujące —
  brakująca pokazuje `▣ pobierz podgląd` zamiast pustego obrazka,
- `↻ Odśwież` w nagłówku zamawia nowe zrzuty wszystkich portali (`/api/thumbs`).



Każdy portal z adresem `http://` dostaje miniaturę strony w kolumnie **Podgląd**
(tabela i panele). Miniatura nie jest osadzonym `iframe` — to zrzut zrzutu
ekranu z lokalnego cache:

- zrzut robi headless Chrome (`--screenshot`) na `http://127.0.0.1:<port>/`,
- wynik leży w `~/.cache/portalhub/thumbs/<sha1[:16]>.png` i jest podawany przez
  `GET /thumb/<key>.png` z `Cache-Control: max-age=<TTL>`,
- TTL to **600 s** (`PORTALHUB_THUMB_TTL`); po wygaśnięciu zrzut jest odświeżany,
- na raz powstaje maks. `PORTALHUB_THUMB_MAX` (domyślnie 4) zrzutów, żeby jeden
  przegląd nie zjadał CPU; resztę dociągają kolejne cykle (10 s),
- brak miniatury pokazuje przycisk `▣ podgląd`, który zamawia zrzut
  (`POST /api/thumbs/capture`),
- wyłączenie: `PORTALHUB_THUMBS=0`;
- tylko adresy lokalne (`127.*`, `192.168.*`, `10.*`, `100.64.*`…) — miniatura
  nigdy nie jest sondą na zewnątrz.

Stan cache: `GET /api/thumbs` (`wellmanifest.portalhub/thumbs/v1`) → dla każdego
URL `state` (`fresh`/`stale`/`missing`/`disabled`), `ageSeconds`, `ttlSeconds`.

### Dostęp: co wolno z sieci lokalnej

Strona jest zwykle otwierana jako `http://<lan-ip>:18880/`, więc bramki są dwie:

| Bramka | Kto przechodzi | Czego dotyczy |
| --- | --- | --- |
| `_local_client()` | loopback **i** prefiksy lokalne (`192.168.*`, `10.*`, `100.*`, `172.*`) lub token | miniatury (`/api/thumbs/capture`), alerty (`/api/alerts/test|check|config`) |
| `_control_allowed()` | tylko loopback lub `X-Portalhub-Token` | jednostki **systemowe**, zwalnianie grup, `/api/portal/control`, boot/cron |

Akcje usług są rozstrzygane **per wiersz**, nie jedną bramką:

| Wiersz | Z sieci LAN | Z hosta / z tokenem |
| --- | --- | --- |
| kontener (`docker-start/stop/restart`) | ✅ | ✅ |
| jednostka **user** (`restart/stop/start`) | ✅ | ✅ |
| jednostka **system** | ⛔ `PORTALHUB-CONTROL-001` (przycisk pokazuje kłódkę) | ✅ (+ `PORTALHUB_SYSTEM_CONTROL=1`) |

Przeglądarka pyta `GET /api/whoami` o swoje uprawnienia, więc zamiast gołego 403
widzi zablokowany przycisk z wyjaśnieniem, a odmowa w API mówi wprost, czego brakuje.

Czyli z telefonu w LAN obejrzysz podglądy i wyślesz test powiadomienia, ale **nie
zatrzymasz usługi** — to zostaje na hoście (albo wymaga tokenu / `PORTALHUB_CONTROL=any`).

### Alerty zasobów: głos, pulpit, e-mail

Gdy progi zasobów są przekroczone, PortalHub **mówi**, pokazuje powiadomienie
desktopowe i (jeśli skonfigurowane) wysyła e-mail. Trigger jest liczony serwerowo
co 10 s przez sampler, więc działa bez otwartej karty.

Progi (domyślne, zmienialne w `~/.config/portalhub/notify.json`):

| Kod | Warunek | Waga |
| --- | --- | --- |
| `swap-high` | swap ≥ 90 % | bad |
| `mem-low` | wolna RAM < 2 GiB | bad |
| `disk-low` | wolne < 10 GiB na `/` | bad |
| `load-high` | load > 2 na CPU | warn |
| `psi-memory` | PSI memory avg10 > 10 % | warn |

Kanały:

- **głos (serwer)** — `spd-say -w -l pl`, fallback `espeak-ng`; słychać na
  głośnikach tej maszyny, także gdy nikt nie patrzy na stronę,
- **pulpit** — `notify-send -u critical`,
- **głos w karcie** — Web Speech API (`speechSynthesis`) + krótki sygnał
  (WebAudio); wymaga kliknięcia „Włącz dźwięk w tej karcie” (polityka autoplay),
  wybór trwa w `localStorage` (`ph.voice`); odzywa się **tylko przy nowym**
  alercie, nie przy każdym odświeżeniu,
- **e-mail** — SMTP (`smtplib`, STARTTLS/SSL) z konfiguracji
  `~/.config/portalhub/notify.json` (0600) lub ze środowiska:
  `PORTALHUB_ALERT_EMAIL` (adresat), `PORTALHUB_SMTP_HOST`, `PORTALHUB_SMTP_PORT`,
  `PORTALHUB_SMTP_USER`, `PORTALHUB_SMTP_FROM`, `PORTALHUB_SMTP_PASSWORD`
  (hasło trzymaj w env, nie w pliku).

Zachowanie: nowy alert → natychmiast wszystkie kanały; nadal aktywny →
przypomnienie po `renotifySeconds` (1800 s); ustąpienie → jedna wiadomość
„wróciło do normy”. Wysyłka biegnie **poza blokadą stanu** (SMTP/audio nie
trzymają `_LOCK`), a każda dostawa trafia do historii raz — jako wpis, nie klucze. Powtórki są debounce’owane (`cooldownSeconds`, 300 s),
stan w `~/.cache/portalhub/notify-state.json`.

API: `GET /api/alerts` (progi, kanały, historia), `POST /api/alerts/check`
(`{dryRun}`), `POST /api/alerts/test`, `POST /api/alerts/config`
(`{patch:{email:{enabled,to,host,port,...}}}`). CLI: `portalhub alerts show|check|test`.

### Wykres zasobów: 10 s próbki, 3 min historii (SVG)

Próbki CPU / RAM / swap / GPU lecą co **10 s** (okno **180 s**, maks. 60 próbek
w pierścieniu) i są rysowane jako **SVG** (bez canvasu i bez bibliotek):

- warstwy: pasma 0–100 % co 25 %, pionowe linie co minutę (`−3 min … teraz`),
- dla każdej serii: wypełnienie 10 %, linia 2 px i punkt na ostatniej próbce,
- legenda pokazuje **ostatnią**, **średnią** i **maksymalną** wartość z okna.

Endpoint: `GET /api/metrics/history` (`wellmanifest.portalhub/metrics-history/v1`).

### Wyszukiwanie globalne + kategoryzacja

Pole w nagłówku przeszukuje **wszystkie** dane jednym zapytaniem (bez
przeładowania strony, po stronie przeglądarki):

| Kategoria | Przeszukiwane pola |
| --- | --- |
| Portale i usługi | nazwa, port, tytuł HTTP, proces, kontener, URL-e, rodzaj |
| VMs | nazwa, id, stan, szczegóły |
| Problemy | treść problemu (failed / restart loop) |
| Subdomeny | nazwa, IP |
| Timery | pełna linia `systemctl --user list-timers` |
| Top procesy | nazwa procesu |
| Grupy zasobów | etykieta, nazwa cgroup, uzasadnienie, istotność |

Zachowanie przy aktywnym filtrze:

- na górze pojawia się sekcja **„Wyniki „…” — N trafień w K kategoriach”**: po
  jednej karcie na kategorię, z listą trafień i podświetleniem (`<mark>`) frazy,
- licznik trafień stoi też przy polu szukania,
- każda sekcja-kategoria pokazuje **tylko swoje trafienia** (badge = liczba),
- kategorie bez trafień są **ukryte** — zamiast jednej długiej strony masz
  kilka osobnych tabel,
- `Esc` czyści filtr, `/` ustawia fokus w polu szukania.

### Akcje bez pytania + 5 sekund na cofnięcie

Kliknięcie akcji **wykonuje ją od razu** — nie ma okna „Czy na pewno?”. Zamiast
tego na dole pojawia się pasek na **5 sekund** z przyciskiem cofnięcia i licznikiem:

```
wykonano: docker-start #6083 llm-account-hub-softreck      [cofnij docker-start (4)]  ✕
```

- mapowanie odwrotności: `stop ↔ start`, `docker-stop ↔ docker-start`,
  `restart ↔ restart`, `docker-restart ↔ docker-restart`,
- akcja zbiorcza (zaznaczone karty) daje **jeden pasek z cofnięciem dla całej listy**:
  `zatrzymano 3 z 3` → `cofnij stop (5)` uruchamia z powrotem te, które się udało,
- `locate`/`open` nie mają odwrotności — pasek tylko informuje o wyniku,
- `Esc` zamyka pasek, ✕ też; po 5 s znika sam,
- przycisk VM (`willmux`) działa tak samo — bez dialogu, wynik w pasku.

Jedyny wyjątek to **`Zwolnij zaznaczone`** w sekcji „Zwalnianie zasobów”:
to zabija procesy (bezpowrotnie), więc tam potwierdzenie zostaje.
Każda akcja nadal trafia do URL (`act`/`arg`) i do stopki, więc można ją odtworzyć.

### Linki do widoku (deep links)

Filtry są zapisane w adresie, więc widok można dodać do zakładek i wysłać komuś:

```
/?q=nlp2dsl                 # globalne szukanie
/?cat=gui                   # tylko kategoria gui (tui|api|ctl|service|raw|problems)
/?cat=problems              # tylko wiersze z problemem (4xx/5xx albo brak odpowiedzi)
/?q=connect&cat=api&group=family
/?view=grid                     # otwiera siatkę (grid) 2 kolumn
/?view=grid&grid=7070           # siatka + karta portu 7070 wyróżniona i przewinięta
/?view=grid&grid=7070&cat=gui   # ta sama siatka, zawężona do kategorii
```

Siatka jest opisana w adresie tak samo jak tabela: `view=grid` mówi **że to siatka**,
`grid=<port>` **która karta**, a `cat`/`q` **jaki zakres**. Hover na karcie pokazuje
`title` z pełną tożsamością (`siatka: wszystkie usługi · 2 kolumny · karta #53 port 53`),
a numer portu (`#53`) pojawia się w rogu karty; nagłówek siatki zawsze mówi, w której
siatce pracujesz. Gdy link wskazuje kartę, której w siatce nie ma (np. kontener
zatrzymany bez opublikowanego portu), siatka mówi to wprost: `karta #18123 nie
występuje w tej siatce` + link „pokaż wszystkie usługi”.

`readUrl()` stosuje je przy starcie, `syncUrl()` (`history.replaceState`) aktualizuje
adres przy każdej zmianie filtra, trybu i grupowania — bez przeładowania strony.

W katalogu jest też chip **`tylko problemy`** z licznikiem, żeby jednym kliknięciem
zobaczyć wyłącznie usługi, które nie odpowiadają.

Gdy karta jest w tle, odpytywanie `/api/state` jest wstrzymane
(`visibilitychange` → stopka „karta w tle — odświeżanie wstrzymane”), a po powrocie
odświeża się natychmiast.

### Niezależne odświeżanie sekcji (bez migotania)

Strona nie jest już przebudowywana w całości co 10 s. Każda sekcja ma własny
klucz i własny podpis treści:

- `mount(key, html)` podmienia **tylko tę sekcję, której dane się zmieniły**
  (porównanie HTML-a), reszta DOM-u zostaje nietknięta — brak skoku scrolla,
  brak utraty sortowania,
- sortowanie jest pamiętane i **odtwarzane** (`resortAll`) po podmianie,
- `❚❚` w nagłówku sekcji **zamraża jedną sekcję** (`zamrożona` badge) — jej
  dane przestają się odświeżać, reszta działa,
- `❚❚ Pauza` w nagłówku strony wstrzymuje cały cykl (stan w `localStorage`,
  `▶ Wznów` przywraca), `Odśwież` działa zawsze.

### Widok Urubus: 200 ostatnich zdarzeń

Sekcja **„Urubus — N z 200 ostatnich zdarzeń”** pokazuje strumień zdarzeń z magistrali
(`http://127.0.0.1:18799/v1/events?limit=200`), najnowsze pierwsze:

| Kolumna | Znaczenie |
| --- | --- |
| Czas | `urt.at` zdarzenia |
| Aktor | kto to zrobił (`actor` / `owner_principal`) |
| Typ | `kind` / `log_type` + schemat rekordu (`uritime.urtlog.record/v2`) |
| Status | kropka: zielona `succeeded`, żółta `planned`, czerwona `failed` |
| Cel | akcja z `uri.action` (np. `sensor_read`, `evaluate_operation`) |
| Repozytorium | `repository`, jeśli zdarzenie je niesie |
| Podsumowanie | krótkie `summary`, a gdy go brak — DSL zdarzenia |

- **chipsy statusu** (`Wszystkie · failed · planned · succeeded`) filtrują tę samą tabelę,
- tabela ma standardowe tryby **Tabela / Panele / JSON**, licznik i `❚❚`/`✕`,
- gdy magistrala nie odpowiada, sekcja pokazuje `offline` z powodem i podpowiedzią
  (`heyasa-uribus-dispatcher`, port 18799) — **nie** pustą tabelę udającą zdrowie,
- globalne szukanie ma kategorię **„Urubus (zdarzenia)”**, więc `?q=heyasa` pokazuje też
  zdarzenia, w których ta nazwa występuje.

API: `GET /api/uribus?limit=200` (`wellmanifest.portalhub/uribus/v1`), limit zawsze
przycięty do 200; `limit=0` znaczy „domyślne okno”.

### Zużycie per usługa: CPU, RAM, dysk IO, GPU

Każdy wiersz katalogu (i każda karta w panelach oraz w siatce) pokazuje, ile ta
konkretna usługa realnie zjada:

| Ikona | Metryka | Skąd |
| --- | --- | --- |
| `cpu` | CPU % procesu (10 s) | `/proc/<pid>/stat` (delta) lub `docker stats` |
| `ram` | RAM (RSS) w MiB | `/proc/<pid>/status` lub `docker stats` |
| `io` | odczyt/zapis MB/s | `/proc/<pid>/io` (delta) lub `docker stats` |
| `gpu` | pamięć GPU procesu w MiB | `nvidia-smi --query-compute-apps` |

- kontenery (`docker stats --no-stream`) są mierzone osobno, bo ich pidy są
  niewidoczne dla `ss`/`/proc` — dzięki temu **139 z 164** wierszy ma pomiar,
- gdy pomiaru nie ma, wiersz mówi to wprost: „brak pomiaru — proces innego
użytkownika”, zamiast pokazywać zera,
- nad tabelą jest kontekst hosta: `host: CPU 12% · RAM 51% · swap 88% · GPU 3% · PSI-io 6,7%`,
  żeby wartość przy usłudze dało się odnieść do całości,
- `docker stats` nie podaje pamięci GPU kontenera — tooltip mówi to wprost.

### Histereza alertów

Alert nie gaśnie, gdy metryka tylko *dotknie* progu — musi wyjść z pasma
`hysteresisPercent` (domyślnie 15 %). Bez tego `load` oscylujący wokół 2,0/CPU
zgłaszał alert i powrót do normy na przemian, a głos odzywał się co kilkadziesiąt
sekund. Teraz: alert → cisza w paśmie → jedna wiadomość o powrocie dopiero po
zejsciu poniżej `próg − pasmo`.

#### Pasmo per próg (konfigurowalne)

Pasmo można ustawić **osobno dla każdego progu**; globalne 15 % zostaje wartością
domyślną dla progów bez własnego wpisu. W sekcji „Alerty zasobów” jest wiersz
`swap __% · wolna RAM __% · dysk __% · load/CPU __% · PSI __%` i przycisk
**Zapisz pasma**; kolumna **Pasmo histerezy** w tabeli pokazuje, ile procent i ile
jednostek (`±X%`, `±Y GiB`) obowiązuje przy danym alercie.

Zapis idzie przez `POST /api/alerts/config` z `{"patch": {"hysteresis": {"swap_percent": 25}}}`;
walidacja odrzuca nieznany próg (400), wartość spoza `0..100` i wartość nieliczbową.
Odpowiedź `/api/alerts` zawiera `hysteresisPercent` (globalne) oraz `hysteresis`
(mapę `próg → efektywne %`), a każdy alert w `alerts[]` niesie `hysteresisPercent`
i `band` w swojej jednostce.

### Katalog usług: jedna tabela, zero duplikatów

Cztery nakładające się tabele („Portale (UI)”, „API i usługi”, „Sterowanie”,
„Pozostałe porty TCP”) zastąpił **jeden katalog**: dokładnie **jeden wiersz na
port** (`wellmanifest.portalhub/catalog/v1`), z kategorią i rodzinnym produktem.

| Kategoria | Co zawiera |
| --- | --- |
| Aplikacje GUI | strony i pulpity (HTTP UI, VNC/X11) |
| Aplikacje TUI | programy terminalowe nasłuchujące na porcie (htop, cline, tmux…) |
| API i usługi | backendy HTTP |
| Sterowanie | panele kontrolne |
| Narzędzia | kurowane narzędzia towarzyszące (`retire` :18881, `content` :18882) — rodzaj `tool` wygrywa z odpowiedzią HTTP, więc narzędzie nie chowa się w „API i usługi” |
| Usługi systemowe | porty < 1024, kontenery bez HTTP |
| Surowe porty | efemeryczne python/ssh bez jednostki i bez kontenera |

- **Chipsy kategorii** (`Wszystkie · GUI · TUI · API · Sterowanie · Narzędzia · Usługi · Surowe`)
  filtrują jedną tabelę — nie tworzą kopii wierszy,
- **`grupuj:` kategoria | rodzina produktu | status** — ta sama tabela, inna
  kolejność: „rodzina produktu” stawia obok siebie `nlp2dsl`, `connect`,
  `subactor`; „status” sortuje od awarii do zdrowych (bad → warn → idle → ok),
- kolumna **Akcje** to realne możliwości wiersza: `↻ restart`, `■ stop`,
  `▷ start` (jednostka systemd z `/proc/<pid>/cgroup`), `↻/■ docker`
  (kontener), `⛶ grupa` (proces w scope terminala → skok do „Zwalniania zasobów”),
- każda akcja wymaga potwierdzenia, sterowanie systemowe wymaga
  `PORTALHUB_SYSTEM_CONTROL=1`, a endpoint jest za bramką loopback/token,
- licznik w nagłówku mówi prawdę: `N usług · M web · K problemów (X 4xx/5xx, Y brak odpowiedzi)`
  — porty TCP bez HTTP (VNC, TUI, ssh) **nie** są liczone jako „brak odpowiedzi”,
- adresy w kolumnie „Otwórz” są zwinięte do `localhost +N` (jeden wpis zamiast pięciu),
- **zatrzymany kontener zostaje w katalogu** (status `zatrzymany`, akcja `▷ docker`,
  port z `docker inspect`), bo inaczej nie dałoby się go ponownie uruchomić —
  katalog nie jest już jednokierunkowy.

API: `GET /api/services`, `POST /api/services/action {port,action,confirm}` —
oba opisane w `GET /api/openapi` (OpenAPI 3.0.3, 10 ścieżek, unikalne `operationId`).
CLI: `portalhub services [--cat gui|tui|api|ctl|service|raw] [--json]`.

### Sekcje danych: Tabela / Panele / JSON + zamykanie

Każdy zbiór danych (zasoby, portale UI/API/sterowanie, VM, problemy, porty TCP,
subdomeny, timery, top procesy) jest sekcją `section.ds` z jednym nagłówkiem:
**tytuł · licznik rekordów · status · przełącznik trybu · ✕**.

- **Tabela** — sortowanie po nagłówku, pasek Kopiuj/JSON/TSV, nagłówek w `<thead>`
  (nie miesza się z danymi przy sortowaniu),
- **Panele** — karty z tymi samymi polami,
- **JSON** — surowy zestaw rekordów (do skopiowania lub porównania),
- **✕** zamyka sekcję, a przycisk „Pokaż zamknięte sekcje (N)” ją przywraca.

Wybór trybu i stan zamknięcia trwają w `localStorage` (`ph.ds`), więc przetrwają
odświeżenie. Status sekcji jest policzalny: portale pokazują liczbę bez
odpowiedzi, VM liczbę `running`, problemy liczbę awarii, zasoby próg swapu.

### Wykres i eksport tabel

Pod kaflami jest **jeden wykres z ostatniej minuty**: CPU, RAM, swap i GPU w skali
0–100% (próbka co 5 s, `GET /api/metrics/history`, pierścień 40 próbek). Legenda
pokazuje wartość ostatnią i maksimum z okna.

Każda tabela ma pasek narzędzi: **Kopiuj** (TSV do schowka), **JSON**, **TSV**
(pobranie pliku) oraz sortowanie po kliknięciu nagłówka (liczby numerycznie,
tekst po polsku). Schowek działa też na `http://` — jest fallback
`textarea`+`execCommand`, bo `navigator.clipboard` wymaga bezpiecznego kontekstu.

### CLI

```bash
portalhub resources list --top 15          # grupy: priorytet, swap, istotność
portalhub resources plan                   # plan JSON do celu swapu
portalhub resources release --ids unit:ollama.service --confirm
portalhub uri uri://portalhub/resources/list
portalhub uri uri://portalhub/resources/release --ids unit:x.scope --confirm
```

`resources list` bierze **dwa pomiary CPU** (1,2 s), żeby jedna komenda już znała
aktywność; bez tego istotność byłaby `unknown`.

### Kanoniczna warstwa URI (`wellmanifest/nl-uri-dsl-llm`)

`GET /api/operations` zwraca `wellmanifest.portalhub/operations/v1` — dla każdej
operacji: Action URI, metoda REST, argumenty i efekt (`read`/`mutate` +
`authority`). To ten artefakt czyta adapter transportu, a nie kod źródłowy:

```
uri://portalhub/resources/list      GET  /api/resources
uri://portalhub/resources/release   POST /api/resources/release   mutate, loopback-or-token
uri://portalhub/system/state        GET  /api/state
uri://portalhub/vms/action          POST /api/vms/action          mutate
```

### MCP i A2A: rejestracja w `urirun`

```bash
urirun add-openapi http://127.0.0.1:18880/api/openapi --scheme portalhub --target api
urirun compile && urirun list            # trasy w rejestrze
# dalej: urirun-connector-mcp (narzędzia MCP) i urirun-connector-a2a (Agent Card)
```

Dwie znane przeszkody w tym środowisku (stan 2026-12-11): `urirun add-openapi`
kończy się `ModuleNotFoundError: urirun_openapi_import` (brak pakietu
`urirun-openapi-import`), a `urirun add-command` zapisuje binding, który wymaga
`urirun compile` i schematu `<scheme>://<target>/<path>` — nie `uri://`.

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
