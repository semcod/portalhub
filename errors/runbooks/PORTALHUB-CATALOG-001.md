# PORTALHUB-CATALOG-001: Service action refused

## Error DSL

```log-error-dsl
{"category": "CONTRACT", "causes": "The requested action is not offered for that port (no systemd unit, no container), confirm was missing, or the port is unknown.", "code": "PORTALHUB-CATALOG-001", "doNot": ["Do not invent an action the row does not list", "Do not send commands; send port plus action"], "meaning": "A service action was rejected by the catalog before anything was executed.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Read `actions` from GET /api/services for that port and send one of them with confirm=true; a row without a unit or container can only be opened or located.", "schema": "wellmanifest.logs/error/v1", "severity": "WARN", "title": "Service action refused", "verification": ["python3 -m pytest -q", "curl -s localhost:18880/api/services | python3 -m json.tool"], "version": 1}
```

## Situation

`POST /api/services/action` answered `{"ok": false, "code": "PORTALHUB-CATALOG-001"}`.
Nothing was executed: the catalog refuses before it touches systemd or docker.

## Safe resolution

1. Fetch the row: `curl -s localhost:18880/api/services | python3 -c "import json,sys;print([r for r in json.load(sys.stdin)['rows'] if r['port']==PORT])"`.
2. Check `actions` (e.g. only `["open","locate"]` means the port has neither a systemd unit nor a container) and `unit`/`scope`/`container`.
3. Retry with one of the offered actions and `confirm: true`; for a terminal scope use `locate` and release the group in the resources section instead.

## Verification

`python3 -m pytest -q` and `curl -s localhost:18880/api/services`.

## Do not

Do not add an action to a row that does not own a unit or a container, and do not run `systemctl`/`docker` by hand to work around the refusal.
