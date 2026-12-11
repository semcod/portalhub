# AGENTS — semcod/portalhub

- Governance: Wellmanifest; run `wellman check` before delivery.
- Docs: `docs/README.md` (wellmanifest.docs v2, adopted revision `68b1dedf00b88649ad6fff9e309554d5ee5478d2`).
- API/CLI/integration docs: `docs/SERVICE/*.md`.
- Tests: `PYTHONPATH=src python -m pytest -q`; build: `python -m build`.
- Runtime: `portalhub serve`; do not commit secrets; control endpoints stay loopback/token gated.
