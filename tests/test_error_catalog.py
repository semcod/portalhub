"""The governed error catalog must stay in sync with the codes the code emits."""

from __future__ import annotations

import json
import re
from pathlib import Path

from portalhub import notify, server

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "errors" / "catalog.v1.json"
RUNBOOKS = ROOT / "errors" / "runbooks"


def test_catalog_lists_every_shipped_code_with_a_runbook():
    catalog = json.loads(CATALOG.read_text())
    assert catalog["schema"] == "wellmanifest.logs/adopter-error-catalog/v1"
    assert catalog["namespace"] == "PORTALHUB"
    codes = catalog["diagnosticCodes"]
    assert len(codes) == len(set(codes)), "duplicate code in the catalog"
    for code in codes:
        runbook = RUNBOOKS / f"{code}.md"
        assert runbook.is_file(), f"missing runbook for {code}"
        text = runbook.read_text()
        assert text.startswith(f"# {code}: "), code
        assert "```log-error-dsl" in text, code
        payload = json.loads(re.search(r"```log-error-dsl\n(.*?)\n```", text, re.S).group(1))
        assert payload["code"] == code
        assert payload["schema"] == "wellmanifest.logs/error/v1"
        assert payload["severity"] in {"INFO", "WARN", "ERROR"}
        assert payload["remediation"] and payload["verification"]


def test_runbooks_have_readable_steps_not_letters():
    """A generator once split the resolution text into one letter per line."""
    for runbook in RUNBOOKS.glob("*.md"):
        text = runbook.read_text()
        block = text.split("## Safe resolution")[-1].split("## Verification")[0]
        steps = [line for line in block.splitlines() if re.match(r"\d+\.\s", line)]
        assert steps, runbook.name
        for step in steps:
            body = re.sub(r"^\d+\.\s", "", step).strip()
            assert len(body) > 4, f"{runbook.name}: step looks mangled: {step!r}"
            assert not re.fullmatch(r"(?:\w \.? ?)+", body) or " " in body.strip(" ."), step


def test_service_action_refusals_carry_the_catalog_code():
    unknown = server.service_action(59999, "open", confirm=False)
    assert unknown["ok"] is False
    assert unknown["code"] == "PORTALHUB-CATALOG-001"
    assert server.service_action(7070, "nuke", confirm=True)["code"] == "PORTALHUB-CATALOG-001"


def test_skipped_notification_channels_carry_the_notify_code():
    quiet = notify._merge(notify.DEFAULTS, {"voice": {"enabled": False},
                                            "desktop": {"enabled": False}})
    assert notify.speak("x", quiet)["code"] == "PORTALHUB-NOTIFY-001"
    assert notify.desktop("x", quiet)["code"] == "PORTALHUB-NOTIFY-001"
    assert notify.send_email("s", "b", quiet)["code"] == "PORTALHUB-NOTIFY-001"


def test_thumbnail_refusal_carries_the_thumb_code():
    assert server.capture_one("https://example.com/")["code"] == "PORTALHUB-THUMB-001"
