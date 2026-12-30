# Verification: ticket-008

- `PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest -q -o addopts="" tests/test_dockuri_manifest.py`: `2 passed in 0.14s` (zero skips, recursive `_assert_closed_schema` over all 6 operations, exact-key assertions for `owner` and `alerts`).
- CoTutorial `29eb3cb` `_classify_output_schema` over `src/dockuri.json`: `TOTAL: 6 NON_CLOSED: []`.
- `PYTHONDONTWRITEBYTECODE=1 ruff check tests/test_dockuri_manifest.py`: `All checks passed!`.
- `PYTHONDONTWRITEBYTECODE=1 ./project/governance-check.sh`: `GOV-PASS: passed (0 errors, 1 warnings)` (pre-existing `GOV-WORKSTREAM-005` warning for unowned paths).
- Secret/host-path leak scan: `LEAK_HITS: []`; zero edits to `src/portalhub/**`; `grants_execution_authority: false`.
