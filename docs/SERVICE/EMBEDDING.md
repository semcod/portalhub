---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "portalhub-embedding",
  "kind": "service",
  "version": 1,
  "title": "Embedding portalmenu from portalhub",
  "status": "accepted",
  "owner": "semcod/portalhub",
  "scope": "repository",
  "updated": "2026-12-11",
  "source_revision": "4af6987eb6695988cf10544de599fbc6bbe6ba84",
  "priority": "P1",
  "evidence": ["src/portalhub/static/portalmenu.js", "src/portalhub/integrations_page.py", "tests/test_core.py"]
}
---

# Embedding portalmenu from portalhub

<!-- docs:section summary -->
## Cel i wynik

Each existing HTML portal can add the shared menu with one script tag served by portalhub, without a CDN dependency.

<!-- docs:section details -->
## Zakres i rozwiązanie

`GET /portalmenu.js` serves the widget from the installed portalhub package. `GET /integrations` lists every UI portal with a copy-ready tag:

```html
<script src="http://192.168.188.212:18880/portalmenu.js"
        data-portalmenu-hub="http://192.168.188.212:18880" defer></script>
```

The widget reads `GET /api/menu` with CORS. API-only services do not embed the widget; they integrate via the API contract. Ownership of each UI layout remains with its repository (subactor, heyasa, maskservice), so adding the tag there is a one-line change in that repository, not in portalhub.

<!-- docs:section validation -->
## Weryfikacja

`/portalmenu.js` returns 200 with the widget; `/integrations` returns 200 and lists UI portals; tests verify the packaged asset and page; `/api/menu` keeps returning 76 portals/38 VMs.

<!-- docs:section risks -->
## Ryzyka i następny krok

CSP on a target UI must allow the script source. Third-party layouts still need their owning repo's ticket/build; the bookmark and this page remain the fallback. Next: open one-line PRs for Subactor Platform and willmux.
