# PORTALHUB-NOTIFY-001: Alert notification not delivered

## Error DSL

```log-error-dsl
{"category": "RUNTIME", "causes": "A notification channel is disabled, missing a recipient, missing an SMTP host, or the transport failed.", "code": "PORTALHUB-NOTIFY-001", "doNot": ["Do not store an SMTP password in the config file or in Git", "Do not silence the trigger by raising the threshold without a reason"], "meaning": "The resource trigger fired but at least one channel reported skipped or error, so nobody was told.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Read channels from GET /api/alerts, fill the missing recipient or SMTP host, keep the password in PORTALHUB_SMTP_PASSWORD, then POST /api/alerts/test.", "schema": "wellmanifest.logs/error/v1", "severity": "WARN", "title": "Alert notification not delivered", "verification": ["curl -s localhost:18880/api/alerts", "portalhub alerts test"], "version": 1}
```

## Situation

`GET /api/alerts` shows a channel as `skipped`/`error`, or `POST /api/alerts/test`
returned a channel result other than `sent`.

## Safe resolution

1. Inspect the channels: `curl -s localhost:18880/api/alerts | python3 -m json.tool | head -40`.
2. For e-mail: `enabled` must be true, `to` and `host` must be set, and the port/TLS mode must match your provider; the password belongs in `PORTALHUB_SMTP_PASSWORD`, never in `~/.config/portalhub/notify.json`.
3. For voice: `spd-say` or `espeak-ng` must be on PATH and the speech dispatcher reachable; `PORTALHUB_VOICE=0` disables it.
4. Send a test: `portalhub alerts test`, then confirm the history entry appears in `GET /api/alerts`.

## Verification

`portalhub alerts show` and `python3 -m pytest -q`.

## Do not

Do not disable the trigger to hide a delivery failure, and do not put credentials in the config file.
