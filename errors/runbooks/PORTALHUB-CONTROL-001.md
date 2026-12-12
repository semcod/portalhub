# PORTALHUB-CONTROL-001: Portalhub control action denied

## Error DSL

```log-error-dsl
{"category": "CONTRACT", "causes": "Control request came from a non-loopback client without PORTAHUB_TOKEN, or the unit/action was not allowlisted.", "code": "PORTALHUB-CONTROL-001", "doNot": ["Do not disable the control gate or CORS contract", "Do not put credentials in browser payloads"], "meaning": "A VM or system action was requested without satisfying the loopback/token control gate.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Use a loopback client or configure PORTAHUB_TOKEN; allow systemd units with PORTAHUB_UNITS; retry within the offered actions.", "schema": "wellmanifest.logs/error/v1", "severity": "ERROR", "title": "Portalhub control action denied", "verification": ["wellman check", "python3 -m pytest -q"], "version": 2}
```

## Situation

A VM or system action was requested without satisfying the loopback/token control gate.

## Safe resolution

1. Use a loopback client or configure PORTAHUB_TOKEN.
2. Allow systemd units with PORTAHUB_UNITS.
3. Retry within the offered actions.

## Verification

Run `wellman check` and the repository test suite.

## Do not

Do not bypass the control gate, CORS contract, or governed verification.
