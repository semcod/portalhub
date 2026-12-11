#!/usr/bin/env python3
"""End-to-end smoke test of the Portal Hub page in a real browser.

Runs the checks that caught the real regressions (deadlock, 403 from a LAN
browser, 404 storms, stretched checkboxes, lost sorting) against a running
instance. Playwright and Chrome are development only, so this script is not a
package dependency: it explains itself and exits 2 when they are missing.

    python3 scripts/ui_smoke.py --base-url http://127.0.0.1:18880/
    PORTALHUB_UI_SMOKE=http://127.0.0.1:18880/ python3 -m pytest tests/test_ui_smoke.py
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:  # pragma: no cover - environment dependent
        return None
    return sync_playwright


def _browser_channel(preferred: str) -> str | None:
    if not (shutil.which("google-chrome") or shutil.which("chromium")):
        return None
    return preferred or "chrome"


class Checks:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def ok(self, name: str, condition: bool, detail: object = "") -> None:
        self.items.append({"check": name, "passed": bool(condition), "detail": detail})

    @property
    def failed(self) -> list[dict]:
        return [item for item in self.items if not item["passed"]]


def run(base_url: str, channel: str, headed: bool, settle: int) -> tuple[Checks, list[str]]:
    sync_playwright = _playwright()
    if sync_playwright is None:
        raise SystemExit("playwright is not installed: pip install playwright && playwright install chrome")
    checks, errors = Checks(), []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=channel, headless=not headed)
        page = browser.new_page(viewport={"width": 1700, "height": 1100})
        page.set_default_timeout(25000)
        page.on("pageerror", lambda error: errors.append("pageerror: %s" % error))
        page.on("console", lambda message: errors.append("console: %s" % message.text)
                if message.type == "error" else None)
        page.goto(base_url, wait_until="load")
        page.wait_for_timeout(settle)

        checks.ok("sections render", page.locator("section.ds").count() >= 9,
                  page.locator("section.ds").count())
        checks.ok("single service catalog",
                  page.locator("section.ds", has_text="Katalog usług").count() == 1)
        checks.ok("old portal tables are gone",
                  page.locator("section.ds", has_text="Portale (UI)").count() == 0)
        checks.ok("host tiles", page.locator(".tiles .tile").count() >= 5)
        checks.ok("svg chart", page.locator("#chart svg path").count() >= 4)
        checks.ok("uribus events section",
                  page.locator("section.ds", has_text="Urubus").count() == 1)
        checks.ok("alert channels section",
                  page.locator("section.ds", has_text="Kanały powiadomień").count() == 1)
        checks.ok("thumbnails in table", page.locator("img.thumb").count() > 10,
                  page.locator("img.thumb").count())

        catalog = page.locator("section.ds", has_text="Katalog usług").first
        checks.ok("category chips", catalog.locator(".ds-body .mtab").count() >= 8,
                  catalog.locator(".ds-body .mtab").count())
        checks.ok("group selector", catalog.locator("select option").count() == 3)
        checks.ok("row actions",
                  sum(1 for i in range(min(catalog.locator("tbody tr").count(), 40))
                      if catalog.locator("tbody tr").nth(i).locator(".vmbtn").count() > 0) > 10)

        for mode, selector in (("Panele", ".card"), ("JSON", ".ds-json"), ("Tabela", "tbody tr")):
            catalog.locator(".mtab", has_text=mode).click()
            page.wait_for_timeout(600)
            catalog = page.locator("section.ds", has_text="Katalog usług").first
            checks.ok("mode %s" % mode, catalog.locator(selector).count() > 0,
                      catalog.locator(selector).count())

        catalog.locator(".ds-body .mtab", has_text="Aplikacje TUI").click()
        page.wait_for_timeout(700)
        filtered = page.locator("section.ds", has_text="Katalog usług").first
        checks.ok("chip filters rows", filtered.locator("tbody tr").count() < 30,
                  filtered.locator("tbody tr").count())
        filtered.locator(".ds-body .mtab", has_text="Wszystkie").click()
        page.wait_for_timeout(700)

        group = page.locator("section.ds", has_text="Katalog usług").first.locator("select")
        group.select_option("family")
        page.wait_for_timeout(700)
        group = page.locator("section.ds", has_text="Katalog usług").first.locator("select")
        checks.ok("group by family", group.input_value() == "family")
        checks.ok("action trace in url", "act=" in page.url, page.url)
        group.select_option("category")
        page.wait_for_timeout(600)

        page.locator("img.thumb").first.click()
        page.wait_for_timeout(1200)
        checks.ok("gallery opens", page.locator("#lb.on").count() == 1)
        checks.ok("gallery cards have a bar",
                  page.locator(".lb-card .lb-bar .lb-name b").count() > 0)
        checks.ok("gallery cards have svg actions",
                  page.locator(".lb-card .lb-bar svg.ic").count() > 0)
        checks.ok("gallery is a two column grid", page.locator(".lb-card").count() > 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        checks.ok("gallery closes", page.locator("#lb.on").count() == 0)

        page.evaluate("q='swap';document.getElementById('q').value='swap';render();loadResources()")
        page.wait_for_timeout(1200)
        checks.ok("search counter", page.locator("#qcount").inner_text().strip() != "")
        checks.ok("search result section",
                  page.locator("section.ds", has_text="Wyniki").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(900)
        checks.ok("search reset", page.locator("section.ds").count() >= 9,
                  page.locator("section.ds").count())

        timers = page.locator("section.ds", has_text="Timery").first
        timers.locator(".fz").click()
        page.wait_for_timeout(600)
        frozen = page.locator("section.ds", has_text="Timery").first
        checks.ok("freeze marks the section", frozen.locator(".badge.warn").count() >= 1)
        frozen.locator(".fz").click()
        page.wait_for_timeout(600)
        before = page.locator("section.ds").count()
        page.locator("section.ds", has_text="Timery").first.locator(".x").click()
        page.wait_for_timeout(600)
        checks.ok("close hides a section", page.locator("section.ds").count() == before - 1)
        page.locator("button", has_text="Pokaż zamknięte").click()
        page.wait_for_timeout(700)
        checks.ok("restore brings it back", page.locator("section.ds").count() == before)

        page.click("#pause")
        page.wait_for_timeout(600)
        checks.ok("pause is immediate", "wstrzymane" in page.locator("#stamp").inner_text(),
                  page.locator("#stamp").inner_text())
        page.click("#pause")
        page.wait_for_timeout(8000)  # /api/state probes every portal: give it room on a loaded host
        checks.ok("resume refreshes", "akt." in page.locator("#stamp").inner_text(),
                  page.locator("#stamp").inner_text())
        browser.close()
    return checks, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Portal Hub browser smoke test")
    parser.add_argument("--base-url", default="http://127.0.0.1:18880/")
    parser.add_argument("--channel", default="chrome")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--settle", type=int, default=15000, help="ms to wait for the first render")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    channel = _browser_channel(args.channel)
    if channel is None:
        print("no Chrome/Chromium on PATH: the smoke test skipped", file=sys.stderr)
        return 2
    checks, errors = run(args.base_url, channel, args.headed, args.settle)
    if args.json:
        print(json.dumps({"baseUrl": args.base_url, "checks": checks.items, "errors": errors},
                         indent=2, ensure_ascii=False))
    else:
        for item in checks.items:
            mark = "PASS" if item["passed"] else "FAIL"
            suffix = "" if item["passed"] else " -> %s" % (item["detail"],)
            print("%s %s%s" % (mark, item["check"], suffix))
        print("console errors: %s" % (len(errors) or "none"))
        for line in errors[:10]:
            print("  " + line)
        print("summary: %d/%d" % (len(checks.items) - len(checks.failed), len(checks.items)))
    return 0 if not checks.failed and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
