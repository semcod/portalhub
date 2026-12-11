"""UriBus view: the last N bus events, normalised for the page.

The bus itself lives on ``http://127.0.0.1:18799`` (``/v1/events?limit=``). This
module never writes to it and never invents an event: when the bus is down the
answer is ``available: false`` with the reason, so the section can say so instead
of showing an empty table that looks healthy.
"""

from __future__ import annotations

import json
import os
import urllib.request

DEFAULT_URL = os.environ.get("PORTALHUB_URIBUS_URL", "http://127.0.0.1:18799")
MAX_EVENTS = 200
SCHEMA = "wellmanifest.portalhub/uribus/v1"


def _normalise(event: dict) -> dict:
    """One flat row: what happened, who did it, where and how it ended."""
    urt = event.get("urt") or {}
    uri = event.get("uri") or {}
    at = urt.get("at") or ""
    action = uri.get("action") or uri.get("op_path") or ""
    summary = (event.get("summary") or "").strip()
    if not summary:
        summary = event.get("dsl") or ""
    return {
        "id": event.get("event_id") or "",
        "at": at,
        "actor": event.get("actor") or event.get("owner_principal") or "",
        "kind": event.get("kind") or "",
        "logType": event.get("log_type") or "",
        "stage": event.get("stage") or "",
        "status": event.get("status") or "",
        "action": action,
        "summary": str(summary)[:300],
        "repository": event.get("repository") or "",
        "runId": event.get("run_id") or "",
        "sensitivity": event.get("sensitivity") or "",
        "source": event.get("source") or "",
        "eventSchema": event.get("schema") or "",
        "callPath": event.get("call_path") or "",
    }


def events(limit: int = MAX_EVENTS, *, url: str | None = None, timeout: float = 3.0) -> dict:
    """Newest-first bus events, bounded to ``MAX_EVENTS``."""
    # 0/None means "the default window"; anything bigger is clamped to the cap
    wanted = MAX_EVENTS if not limit else max(1, min(int(limit), MAX_EVENTS))
    base = (url or DEFAULT_URL).rstrip("/")
    try:
        with urllib.request.urlopen("%s/v1/events?limit=%d" % (base, wanted), timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001 - the bus being down is a normal state
        return {"schema": SCHEMA, "available": False, "uri": base, "limit": wanted,
                "count": 0, "events": [], "error": str(error)}
    raw = payload.get("events") or []
    rows = [_normalise(item) for item in raw if isinstance(item, dict)]
    rows.sort(key=lambda row: row["at"], reverse=True)
    return {
        "schema": SCHEMA,
        "available": True,
        "uri": base,
        "limit": wanted,
        "count": len(rows),
        "reported": payload.get("count"),
        "statuses": {status: sum(1 for row in rows if row["status"] == status)
                     for status in {row["status"] for row in rows if row["status"]}},
        "events": rows[:wanted],
    }
