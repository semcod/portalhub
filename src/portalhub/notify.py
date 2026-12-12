"""Alert triggers with voice, desktop and e-mail notification.

One place decides *when* the host is short of resources (swap, RAM, disk, load,
PSI) and *how* to say it: local speech (`spd-say`/`espeak-ng`), a desktop
notification (`notify-send`) and e-mail over SMTP. Every channel is best-effort
and never raises into the sampler; when nothing is configured the module only
reports ``skipped`` so the UI can explain what is missing.
"""

from __future__ import annotations

import json
import os
import shutil
import smtplib
import subprocess
import threading
import time
from email.message import EmailMessage
from pathlib import Path

CONFIG_PATH = Path(
    os.environ.get("PORTALHUB_NOTIFY_CONFIG")
    or Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "portalhub" / "notify.json"
)
STATE_PATH = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "portalhub" / "notify-state.json"

DEFAULTS: dict = {
    "thresholds": {
        "swap_percent": 90.0,
        "available_gib": 2.0,
        "disk_free_gib": 10.0,
        "load_per_cpu": 2.0,
        "psi_memory_avg10": 10.0,
    },
    "voice": {"enabled": True, "lang": "pl", "minSeverity": "warn"},
    "desktop": {"enabled": True, "minSeverity": "bad"},
    "email": {
        "enabled": False,
        "to": "",
        "from": "",
        "host": "",
        "port": 587,
        "starttls": True,
        "ssl": False,
        "user": "",
    },
    "hysteresisPercent": 15.0,
    #: per-threshold override; an empty map means every trigger uses the global band
    "hysteresis": {},
    "cooldownSeconds": 300,
    "renotifySeconds": 1800,
}

SEVERITY = {"info": 0, "warn": 1, "bad": 2}
_LOCK = threading.RLock()
_HISTORY: list[dict] = []
_HISTORY_MAX = 30


def _merge(base: dict, patch: dict) -> dict:
    out = {key: (dict(val) if isinstance(val, dict) else val) for key, val in base.items()}
    for key, val in (patch or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], val)
        else:
            out[key] = val
    return out


def load_config() -> dict:
    """Defaults, then the config file, then explicit environment overrides."""
    cfg = _merge(DEFAULTS, {})
    try:
        cfg = _merge(cfg, json.loads(CONFIG_PATH.read_text()))
    except (OSError, ValueError):
        pass
    env = os.environ
    if env.get("PORTALHUB_ALERT_EMAIL"):
        cfg["email"] = _merge(cfg["email"], {"enabled": True, "to": env["PORTALHUB_ALERT_EMAIL"]})
    for field, name in (
        ("host", "PORTALHUB_SMTP_HOST"),
        ("user", "PORTALHUB_SMTP_USER"),
        ("from", "PORTALHUB_SMTP_FROM"),
    ):
        if env.get(name):
            cfg["email"][field] = env[name]
    if env.get("PORTALHUB_SMTP_PORT"):
        cfg["email"]["port"] = int(env["PORTALHUB_SMTP_PORT"])
    if env.get("PORTALHUB_VOICE") == "0":
        cfg["voice"]["enabled"] = False
    if env.get("PORTALHUB_NOTIFY") == "0":
        cfg["voice"]["enabled"] = False
        cfg["desktop"]["enabled"] = False
        cfg["email"]["enabled"] = False
    return cfg


def save_config(patch: dict) -> dict:
    """Merge a patch into the config file (0600). Secrets stay out of Git."""
    patch = dict(patch or {})
    if "hysteresis" in patch and not isinstance(patch["hysteresis"], dict):
        raise ValueError("hysteresis must be a map of threshold -> percent")
    bands = {}
    for key, raw in (patch.get("hysteresis") or {}).items():
        if key not in DEFAULTS["thresholds"]:
            raise ValueError("unknown threshold %r (use one of: %s)"
                             % (key, ", ".join(sorted(DEFAULTS["thresholds"]))))
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError("hysteresis for %r must be a number" % key) from None
        if value < 0 or value > 100:
            raise ValueError("hysteresis for %r must be within 0..100%%" % key)
        bands[key] = round(value, 2)
    if "hysteresis" in patch:
        patch["hysteresis"] = bands
    cfg = _merge(load_config(), patch)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    try:
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass
    return cfg


def _password(cfg: dict) -> str:
    return os.environ.get("PORTALHUB_SMTP_PASSWORD") or str(cfg["email"].get("password") or "")


def evaluate(system: dict, cfg: dict | None = None) -> list[dict]:
    """Triggers derived from a ``system_state()`` snapshot (same as the UI badges)."""
    cfg = cfg or load_config()
    thr = cfg["thresholds"]
    mem = (system or {}).get("memory") or {}
    disk = (system or {}).get("disk") or {}
    load = (system or {}).get("load") or {}
    psi = ((system or {}).get("psi") or {}).get("memory") or {}
    found: list[dict] = []

    def add(code: str, title: str, detail: str, value, threshold, unit: str, severity: str) -> None:
        found.append({
            "code": code,
            "title": title,
            "detail": detail,
            "value": value,
            "threshold": threshold,
            "unit": unit,
            "severity": severity,
            "hysteresisPercent": round(hysteresis_percent(code, cfg), 2),
            "band": round(hysteresis_band(code, cfg), 3),
            "speech": "%s. %s." % (title, detail),
        })

    swap = mem.get("swap_percent")
    if swap is not None and swap >= thr["swap_percent"]:
        add("swap-high", "Za mało zasobów: swap",
            "swap %s%% (próg %s%%)" % (swap, thr["swap_percent"]),
            swap, thr["swap_percent"], "%", "bad")
    avail = mem.get("available_gib")
    if avail is not None and avail < thr["available_gib"]:
        add("mem-low", "Za mało wolnej pamięci",
            "zostało %s GiB (próg %s GiB)" % (avail, thr["available_gib"]),
            avail, thr["available_gib"], "GiB", "bad")
    free = (disk.get("free_gib"))
    if free is not None and free < thr["disk_free_gib"]:
        add("disk-low", "Za mało miejsca na dysku",
            "%s GiB wolne (próg %s GiB)" % (free, thr["disk_free_gib"]),
            free, thr["disk_free_gib"], "GiB", "bad")
    per_cpu = load.get("per_cpu")
    if per_cpu is not None and per_cpu > thr["load_per_cpu"]:
        add("load-high", "Wysokie obciążenie CPU",
            "load %s na CPU (próg %s)" % (per_cpu, thr["load_per_cpu"]),
            per_cpu, thr["load_per_cpu"], "/CPU", "warn")
    avg10 = psi.get("avg10")
    if avg10 is not None and avg10 > thr["psi_memory_avg10"]:
        add("psi-memory", "Procesy czekają na pamięć",
            "PSI memory avg10 %s%% (próg %s%%)" % (avg10, thr["psi_memory_avg10"]),
            avg10, thr["psi_memory_avg10"], "%", "warn")
    return found


#: code -> (system section, field inside it, threshold key in the config)
_METRIC = {
    "swap-high": ("memory", "swap_percent", "swap_percent"),
    "mem-low": ("memory", "available_gib", "available_gib"),
    "disk-low": ("disk", "free_gib", "disk_free_gib"),
    "load-high": ("load", "per_cpu", "load_per_cpu"),
    "psi-memory": ("psi", "memory.avg10", "psi_memory_avg10"),
}


def metric_of(system: dict, code: str) -> float | None:
    section, field, _ = _METRIC.get(code, ("", "", ""))
    node = (system or {}).get(section) or {}
    for part in field.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    try:
        return float(node)
    except (TypeError, ValueError):
        return None


def hysteresis_percent(code: str, cfg: dict) -> float:
    """The band for one trigger: a per-threshold value wins over the global default."""
    key = (_METRIC.get(code) or ("", "", ""))[2]
    overrides = cfg.get("hysteresis") or {}
    raw = overrides.get(key, cfg.get("hysteresisPercent", 15.0))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = float(cfg.get("hysteresisPercent", 15.0))
    return max(0.0, value)


def hysteresis_band(code: str, cfg: dict) -> float:
    """Absolute width of the dead band around one trigger's threshold."""
    if code not in _METRIC:
        return 0.0
    thresholds = cfg.get("thresholds") or {}
    try:
        threshold = float(thresholds.get(_METRIC[code][2], 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return abs(threshold) * hysteresis_percent(code, cfg) / 100.0


def cleared(code: str, system: dict, cfg: dict) -> bool:
    """Hysteresis: an alert must leave the band, not just touch the threshold.

    Without this a metric sitting on the threshold (load around 2/CPU, swap
    around 90%) re-fires every sample and the recovery line follows it. The band
    is per trigger, so swap can be wide while load stays tight.
    """
    value = metric_of(system, code)
    threshold = float((cfg.get("thresholds") or {}).get(_METRIC[code][2], 0) or 0)
    if value is None or not threshold:
        return True
    band = hysteresis_band(code, cfg)
    lower_is_worse = code in {"mem-low", "disk-low"}
    if lower_is_worse:
        return value > threshold + band
    return value < threshold - band


def _sev_ok(min_severity: str, severity: str) -> bool:
    return SEVERITY.get(severity, 0) >= SEVERITY.get(min_severity, 1)


def _voice_command() -> tuple[list[str], str] | None:
    """Prefer the speech-dispatcher client, fall back to a direct synthesiser."""
    if shutil.which("spd-say"):
        return (["spd-say", "-w", "-l", "pl"], "spd-say")
    for binary in ("espeak-ng", "espeak"):
        if shutil.which(binary):
            return ([binary, "-v", "pl"], binary)
    return None


def speak(text: str, cfg: dict | None = None, *, wait: bool = False) -> dict:
    """Say one short sentence on the local audio device (never blocking by default)."""
    cfg = cfg or load_config()
    if not cfg["voice"].get("enabled"):
        return {"channel": "voice", "state": "skipped", "code": "PORTALHUB-NOTIFY-001", "reason": "wyłączone w konfiguracji"}
    found = _voice_command()
    if not found:
        return {"channel": "voice", "state": "skipped", "code": "PORTALHUB-NOTIFY-001", "reason": "brak spd-say/espeak-ng"}
    cmd, name = found
    lang = str(cfg["voice"].get("lang") or "pl")
    cmd = [part if part != "pl" else lang for part in cmd]
    try:
        if wait:
            subprocess.run(cmd + [text], timeout=30, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(cmd + [text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        return {"channel": "voice", "state": "error", "reason": str(error)}
    return {"channel": "voice", "state": "sent", "via": name}


def desktop(text: str, cfg: dict | None = None, *, urgency: str = "critical") -> dict:
    cfg = cfg or load_config()
    if not cfg["desktop"].get("enabled"):
        return {"channel": "desktop", "state": "skipped", "code": "PORTALHUB-NOTIFY-001", "reason": "wyłączone w konfiguracji"}
    if not shutil.which("notify-send"):
        return {"channel": "desktop", "state": "skipped", "code": "PORTALHUB-NOTIFY-001", "reason": "brak notify-send"}
    try:
        subprocess.run(["notify-send", "-u", urgency, "-a", "PortalHub", "PortalHub", text],
                       timeout=10, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        return {"channel": "desktop", "state": "error", "reason": str(error)}
    return {"channel": "desktop", "state": "sent", "via": "notify-send"}


def smtp_ready(cfg: dict | None = None) -> tuple[bool, str]:
    cfg = cfg or load_config()
    mail = cfg["email"]
    if not mail.get("enabled"):
        return False, "e-mail wyłączony"
    if not mail.get("to"):
        return False, "brak adresata (to)"
    if not mail.get("host"):
        return False, "brak serwera SMTP (host)"
    return True, ""


def send_email(subject: str, body: str, cfg: dict | None = None, *, to: str | None = None) -> dict:
    """Plain SMTP delivery; returns a channel result instead of raising."""
    cfg = cfg or load_config()
    ok, reason = smtp_ready(cfg)
    if not ok:
        return {"channel": "email", "state": "skipped", "code": "PORTALHUB-NOTIFY-001", "reason": reason}
    mail = cfg["email"]
    sender = str(mail.get("from") or mail.get("user") or "portalhub@localhost")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to or str(mail["to"])
    message.set_content(body)
    try:
        if mail.get("ssl"):
            server = smtplib.SMTP_SSL(str(mail["host"]), int(mail["port"]), timeout=15)
        else:
            server = smtplib.SMTP(str(mail["host"]), int(mail["port"]), timeout=15)
        with server:
            if mail.get("starttls") and not mail.get("ssl"):
                server.starttls()
            if mail.get("user"):
                server.login(str(mail["user"]), _password(cfg))
            server.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError) as error:
        return {"channel": "email", "state": "error", "reason": str(error)}
    return {"channel": "email", "state": "sent", "to": message["To"]}


def _dedupe_history(items: list[dict]) -> list[dict]:
    seen: set = set()
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("at")), json.dumps(item.get("channels") or [], sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _load_state() -> dict:
    try:
        state = json.loads(STATE_PATH.read_text())
        if isinstance(state, dict) and isinstance(state.get("active"), dict):
            return state
    except (OSError, ValueError):
        pass
    return {"active": {}, "history": []}


def _save_state(state: dict) -> None:
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _record(entry: dict) -> None:
    with _LOCK:
        _HISTORY.append(entry)
        del _HISTORY[:-_HISTORY_MAX]


def dispatch(alerts: list[dict], *, cfg: dict | None = None, subject: str, intro: str,
             record: bool = True) -> list[dict]:
    """Send one message through every enabled channel that matches the severity."""
    cfg = cfg or load_config()
    worst = max((SEVERITY.get(a.get("severity"), 0) for a in alerts), default=0)
    severity_name = "bad" if worst >= 2 else ("warn" if worst >= 1 else "info")
    lines = [intro] + ["• %s — %s" % (a["title"], a["detail"]) for a in alerts]
    body = "\n".join(lines) + "\n\n" + time.strftime("%Y-%m-%d %H:%M:%S")
    speech = " ".join([intro] + [a.get("speech") or a["title"] for a in alerts[:3]])
    results: list[dict] = []
    if _sev_ok(str(cfg["voice"].get("minSeverity") or "warn"), severity_name):
        results.append(speak(speech, cfg))
    if _sev_ok(str(cfg["desktop"].get("minSeverity") or "bad"), severity_name):
        results.append(desktop(body, cfg))
    results.append(send_email(subject, body, cfg))
    entry = {
        "at": time.strftime("%H:%M:%S"),
        "ts": round(time.time(), 1),
        "subject": subject,
        "severity": severity_name,
        "codes": [a["code"] for a in alerts],
        "channels": results,
    }
    if record:
        _record(entry)
    return results


def check(system: dict, *, cfg: dict | None = None, now: float | None = None,
          dry_run: bool = False) -> dict:
    """Evaluate triggers, notify on new alerts and on recovery.

    ``renotifySeconds`` repeats a still-active alert so a forgotten 100% swap
    does not stay silent forever. The bookkeeping happens under the lock, but
    delivery runs *outside* it: ``dispatch`` may block on SMTP or audio and must
    never hold the state lock (that self-deadlocked the sampler once).
    """
    cfg = cfg or load_config()
    now = now if now is not None else time.time()
    host = os.uname().nodename
    alerts = evaluate(system, cfg)
    current = {alert["code"]: alert for alert in alerts}
    fresh: list[dict] = []
    repeated: list[dict] = []
    recovered: list[dict] = []
    with _LOCK:
        state = _load_state()
        active: dict = state["active"]
        for code, alert in current.items():
            previous = active.get(code)
            if previous is None:
                fresh.append(alert)
                active[code] = {"since": now, "lastSent": now, "severity": alert["severity"]}
            elif now - float(previous.get("lastSent") or 0) >= float(cfg["renotifySeconds"]):
                repeated.append(alert)
                previous["lastSent"] = now
        for code in [c for c in active if c not in current and cleared(c, system, cfg)]:
            recovered.append({"code": code, "title": "Zasoby wróciły do normy",
                              "detail": "warunek %s już nie jest spełniony" % code,
                              "severity": "info", "speech": "Zasoby wróciły do normy."})
            active.pop(code, None)
        state["active"] = active
        if not dry_run:
            _save_state(state)
    sent: list[dict] = []
    if not dry_run:
        for alert in fresh:
            sent.extend(dispatch([alert], cfg=cfg, subject="PortalHub: %s" % alert["title"],
                                 intro="Alert zasobów na %s." % host, record=False))
        for alert in repeated:
            sent.extend(dispatch([alert], cfg=cfg, subject="PortalHub (nadal): %s" % alert["title"],
                                 intro="Alert nadal aktywny na %s." % host, record=False))
        for alert in recovered:
            sent.extend(dispatch([alert], cfg=cfg,
                                 subject="PortalHub: powrót do normy (%s)" % alert["code"],
                                 intro="Alert %s ustąpił na %s." % (alert["code"], host), record=False))
        if sent:
            with _LOCK:
                state = _load_state()
                state.setdefault("history", []).append(
                    {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "channels": sent})
                state["history"] = [item for item in state["history"] if isinstance(item, dict)][-20:]
                _save_state(state)
    with _LOCK:
        state = _load_state()
        active = state.get("active") or {}
    return {
        "schema": "wellmanifest.portalhub/alerts/v1",
        "evaluatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "alerts": alerts,
        "active": sorted(active),
        "notifications": sent,
        "dryRun": dry_run,
    }


def status(system: dict | None = None, cfg: dict | None = None) -> dict:
    """Everything the UI needs: triggers, thresholds, channels and history."""
    cfg = cfg or load_config()
    state = _load_state()
    mail_ok, mail_reason = smtp_ready(cfg)
    voice = _voice_command()
    return {
        "schema": "wellmanifest.portalhub/alerts/v1",
        "alerts": evaluate(system or {}, cfg),
        "active": sorted(state.get("active") or {}),
        "thresholds": cfg["thresholds"],
        "channels": {
            "voice": {"enabled": bool(cfg["voice"].get("enabled")), "ready": bool(voice),
                       "via": voice[1] if voice else None,
                       "minSeverity": cfg["voice"].get("minSeverity")},
            "desktop": {"enabled": bool(cfg["desktop"].get("enabled")),
                        "ready": bool(shutil.which("notify-send")),
                        "minSeverity": cfg["desktop"].get("minSeverity")},
            "email": {"enabled": bool(cfg["email"].get("enabled")), "ready": mail_ok,
                      "reason": mail_reason, "to": cfg["email"].get("to") or "",
                      "host": cfg["email"].get("host") or ""},
        },
        "cooldownSeconds": cfg["cooldownSeconds"],
        "renotifySeconds": cfg["renotifySeconds"],
        "hysteresisPercent": cfg.get("hysteresisPercent", 15.0),
        # key -> effective percent, so the UI can show the band each trigger uses
        "hysteresis": {key: round(hysteresis_percent(code, cfg), 2)
                       for key, code in {spec[2]: spec_code for spec_code, spec in _METRIC.items()}.items()},
        "history": _dedupe_history((state.get("history") or [])[-5:] + _HISTORY[-5:]),
        "configPath": str(CONFIG_PATH),
    }
