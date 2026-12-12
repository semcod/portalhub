# PORTALHUB-WILLMUX-001: Willmux VM API unavailable

## Error DSL

```log-error-dsl
{"category": "RUNTIME", "causes": "willmux is stopped, the TLS endpoint is unreachable, or PORTAHUB_WILLMUX points to a wrong host.", "code": "PORTALHUB-WILLMUX-001", "doNot": ["Do not disable the control gate or CORS contract", "Do not put credentials in browser payloads"], "meaning": "The VMs section could not read the willmux API at the configured URL.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Start willmux; verify https://127.0.0.1:7070/api/vms?include_remote=0; fix PORTAHUB_WILLMUX; refresh.", "schema": "wellmanifest.logs/error/v1", "severity": "ERROR", "title": "Willmux VM API unavailable", "verification": ["wellman check", "python3 -m pytest -q"], "version": 2}
```

## Situation

The VMs section could not read the willmux API at the configured URL.

## Safe resolution

1. Start willmux.
2. Verify https://127.0.0.1:7070/api/vms?include_remote=0.
3. Fix PORTAHUB_WILLMUX.
4. Refresh.

## Verification

Run `wellman check` and the repository test suite.

## Do not

Do not bypass the control gate, CORS contract, or governed verification.
