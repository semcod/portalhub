# PORTALHUB-THUMB-001: Thumbnail not captured

## Error DSL

```log-error-dsl
{"category": "RUNTIME", "causes": "No headless browser on PATH, the target page did not render within the capture timeout, or the URL is outside the local prefixes.", "code": "PORTALHUB-THUMB-001", "doNot": ["Do not add a remote host to LOCAL_PREFIXES to make a preview work", "Do not delete the thumbnail cache while a capture is running"], "meaning": "GET /thumb/<key>.png has no file yet: the preview is missing, the port itself may still be healthy.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Confirm google-chrome is on PATH and the port answers; request one capture with POST /api/thumbs/capture {url}; the file lands in ~/.cache/portalhub/thumbs with a 600 s TTL.", "schema": "wellmanifest.logs/error/v1", "severity": "INFO", "title": "Thumbnail not captured", "verification": ["curl -s 'localhost:18880/api/thumbs?capture=0'", "ls ~/.cache/portalhub/thumbs | wc -l"], "version": 1}
```

## Situation

The card shows `brak miniatury` with a `pobierz podgląd` button, and
`GET /api/thumbs` reports `missing` or `stale` for that URL.

## Safe resolution

1. Check the cache: `curl -s 'localhost:18880/api/thumbs?capture=0' | python3 -m json.tool | grep -A3 '"state": "missing"'`.
2. Confirm the browser exists: `command -v google-chrome chromium`; without it every capture is skipped by design.
3. Confirm the service really answers: `curl -sI http://127.0.0.1:<port>/`.
4. Request one capture and wait: `curl -s -X POST -H 'Content-Type: application/json' -d '{"url":"http://127.0.0.1:<port>/"}' localhost:18880/api/thumbs/capture`, then reload the gallery.

## Verification

`curl -s localhost:18880/api/thumbs?capture=0` shows `fresh`, and the PNG appears in `~/.cache/portalhub/thumbs`.

## Do not

Do not widen the thumbnail allow-list to non-local URLs: the preview must never become an egress probe.
