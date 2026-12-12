"""Service catalog: one row per listening port, no duplicates.

Every open port is classified once — GUI, TUI, API, control plane, service or
raw socket — and grouped under a *product family* (``nlp2dsl``), so the page can
show a single table instead of four overlapping ones. The same module decides
which actions a row may offer: a systemd unit can be restarted, a container can
be stopped, a terminal scope cannot be stopped from here.
"""

from __future__ import annotations

import re
from pathlib import Path

CATEGORIES: list[tuple[str, str]] = [
    ("gui", "Aplikacje GUI"),
    ("tui", "Aplikacje TUI"),
    ("api", "API i usługi"),
    ("ctl", "Sterowanie"),
    ("tools", "Narzędzia"),
    ("service", "Usługi systemowe"),
    ("raw", "Surowe porty"),
]
CATEGORY_IDS = [item[0] for item in CATEGORIES]

#: interactive programs whose listening socket is a terminal UI, not a web app
TUI_TOKENS = {
    "htop", "btop", "top", "atop", "ncdu", "ranger", "mc", "midnight",
    "vim", "nvim", "nano", "emacs", "less", "more", "tmux", "screen", "zellij",
    "tig", "lazygit", "k9s", "claude", "cline", "opencode", "codex", "gemini",
    "irssi", "weechat", "mutt", "alpine", "newsboat", "nload", "iftop",
    "iotop", "nethogs", "watch", "cmus", "ncmpcpp", "fzf",
}

#: GUI-ish names that are not a web page but a desktop/remote-display surface
GUI_TOKENS = {"xtigervnc", "x11vnc", "vncserver", "xorg", "weston", "wayland", "novnc"}

_SERVICE_SUFFIX = re.compile(
    r"[-_. ](?:backend|frontend|worker|service|server|api|app|ui|web|gateway|"
    r"runtime|store|router|agent|control|manager|core|probe|db|redis|clickhouse|"
    r"board|lab|stacknet|boardnet|\d+)$",
    re.IGNORECASE,
)


def family(name: str) -> str:
    """Product family for a service name: ``nlp2dsl-nlp-service-1`` -> ``nlp2dsl``."""
    text = (name or "").strip().lower()
    text = re.sub(r"^(docker|snap|app)-", "", text)
    previous = None
    while text and text != previous:
        previous = text
        text = _SERVICE_SUFFIX.sub("", text)
    text = text.strip("- .")
    if not text:
        return (name or "").strip().lower() or "?"
    head = re.split(r"[^a-z0-9+]", text)[0]
    return head or text


def _looks(process: str, container: str | None, tokens: set[str]) -> bool:
    """Whole-word match only: ``xtigervnc`` must not match the TUI tool ``tig``."""
    haystack = " ".join(filter(None, [process or "", container or ""])).lower()
    if not haystack:
        return False
    return any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", haystack)
               for token in tokens)


def categorize(*, kind: str, name: str, process: str = "", container: str | None = None,
               probe: dict | None = None, port: int | None = None) -> str:
    """One category per port, decided from live evidence only."""
    probe = probe or {}
    is_http = bool(probe.get("status")) or bool(probe.get("title")) or bool(probe.get("ok"))
    if _looks(process, container, TUI_TOKENS) and not is_http:
        return "tui"
    if _looks(process, container, GUI_TOKENS):
        return "gui"
    if kind == "ctl":
        return "ctl"
    # A curated companion tool answers HTTP, so the kind must win over the probe:
    # otherwise retire/content would vanish into "API i usługi" and never be found
    # in the "Narzędzia" group the menu offers.
    if kind == "tool":
        return "tools"
    if kind == "api":
        return "api"
    if kind == "ui":
        return "gui" if is_http else "service"
    if is_http:
        return "api"
    if container or (port is not None and port < 1024):
        return "service"
    if re.search(r"(service|server|daemon|gateway|router|agent)", name or "", re.IGNORECASE):
        return "service"
    return "raw"


def owner_from_cgroup(text: str) -> dict:
    """Map a ``/proc/<pid>/cgroup`` body to the systemd owner of that process."""
    for line in text.splitlines():
        if "::" not in line:
            continue
        cgroup = line.split("::", 1)[1].strip()
        if not cgroup.startswith("/"):
            cgroup = "/" + cgroup
        unit = cgroup.rstrip("/").rsplit("/", 1)[-1]
        scope = "system" if cgroup.startswith("/system.slice") else "user"
        if unit.endswith(".service"):
            return {"unit": unit, "scope": scope, "cgroup": cgroup}
        if unit.endswith(".scope"):
            return {"unit": None, "scope": scope, "cgroup": cgroup, "scopeUnit": unit}
    return {"unit": None, "scope": None, "cgroup": None}


def owner_for_pid(pid: int | None) -> dict:
    if not pid:
        return {"unit": None, "scope": None, "cgroup": None}
    try:
        return owner_from_cgroup(Path("/proc/%d/cgroup" % int(pid)).read_text())
    except (OSError, ValueError):
        return {"unit": None, "scope": None, "cgroup": None}


def actions(category: str, owner: dict, *, container: str | None, has_url: bool) -> list[str]:
    """Only what this row can actually do; nothing destructive is implied."""
    found: list[str] = []
    if has_url:
        found.append("open")
    if owner.get("unit") and owner.get("scope") in {"user", "system"}:
        found.extend(["restart", "stop", "start"])
    if container:
        found.extend(["docker-restart", "docker-stop"])
    if category in {"tui", "raw"} and not owner.get("unit") and not container:
        found.append("locate")
    return found


def build(portals: list[dict], owners: dict[int, dict] | None = None,
          stopped: list[dict] | None = None) -> dict:
    """Deduplicated catalog: exactly one row per port, sorted by category."""
    owners = owners or {}
    rows: list[dict] = []
    seen: set[int] = set()
    for portal in portals:
        port = int(portal.get("port") or 0)
        if not port or port in seen:
            continue
        seen.add(port)
        owner = owners.get(port) or {"unit": None, "scope": None, "cgroup": None}
        category = categorize(kind=str(portal.get("kind") or "svc"),
                              name=str(portal.get("name") or ""),
                              process=str(portal.get("process") or ""),
                              container=portal.get("container"),
                              probe=portal.get("probe"), port=port)
        urls = portal.get("urls") or []
        # a VNC/X11 port is a GUI without HTTP: it must not be counted as "no answer"
        web = category in {"api", "ctl", "tools"} or (category == "gui" and not _looks(
            str(portal.get("process") or ""), portal.get("container"), GUI_TOKENS))
        rows.append({
            "web": web,
            "id": portal.get("id") or "%d-%s" % (port, portal.get("scheme") or "http"),
            "port": port,
            "name": portal.get("name") or "port %d" % port,
            "family": family(str(portal.get("name") or "")),
            "category": category,
            "categoryLabel": dict(CATEGORIES).get(category, category),
            "kind": portal.get("kind"),
            "process": portal.get("process") or "",
            "container": portal.get("container"),
            "owner": owner,
            "unit": owner.get("unit"),
            "scope": owner.get("scope"),
            "cgroup": owner.get("cgroup"),
            "urls": urls,
            "url": (urls or [{}])[0].get("url", ""),
            "probe": portal.get("probe") or {},
            "pid": portal.get("pid"),
            "usage": portal.get("usage"),
            "thumb": portal.get("thumb"),
            "lan": bool(portal.get("lan")),
            "scheme": portal.get("scheme"),
            "actions": actions(category, owner, container=portal.get("container"),
                               has_url=bool(urls)),
        })
    for container in stopped or []:
        extra = stopped_row(container)
        if extra is None or extra["port"] in seen:
            continue
        seen.add(extra["port"])
        rows.append(extra)
    order = {name: index for index, name in enumerate(CATEGORY_IDS)}
    rows.sort(key=lambda row: (order.get(row["category"], 9), row["port"]))
    counts = {name: sum(1 for row in rows if row["category"] == name) for name in CATEGORY_IDS}
    return {
        "schema": "wellmanifest.portalhub/catalog/v1",
        "count": len(rows),
        "categories": [{"id": ident, "label": label, "count": counts[ident]}
                       for ident, label in CATEGORIES],
        "rows": rows,
    }


def stopped_row(container: dict) -> dict | None:
    """A stopped container keeps its place in the catalog, or it could never be started again."""
    mappings = container.get("mappings") or []
    port = mappings[0].get("host") if mappings else None
    name = str(container.get("name") or "")
    if not name or not port:
        return None
    return {
        "id": "%s-stopped" % port,
        "port": int(port),
        "name": name,
        "family": family(name),
        "category": "service",
        "categoryLabel": dict(CATEGORIES).get("service", "service"),
        "kind": "svc",
        "process": str(container.get("status") or "stopped"),
        "container": name,
        "owner": {"unit": None, "scope": None, "cgroup": None},
        "unit": None,
        "scope": None,
        "cgroup": None,
        "urls": [],
        "url": "",
        "probe": {},
        "thumb": None,
        "lan": False,
        "scheme": None,
        "web": False,
        "stopped": True,
        "actions": ["docker-start"],
    }
