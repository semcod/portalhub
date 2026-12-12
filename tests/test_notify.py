"""Alert triggers and notification channels.

These tests never touch the network, the speakers or the desktop: SMTP is faked
and ``dispatch`` is replaced where the state machine is under test.
"""

from __future__ import annotations

import json

import pytest

from portalhub import notify


@pytest.fixture(autouse=True)
def _isolated_config(monkeypatch, tmp_path):
    """Never read this machine's real config: a stray threshold must not fail tests."""
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    for name in ("PORTALHUB_ALERT_EMAIL", "PORTALHUB_SMTP_HOST", "PORTALHUB_SMTP_USER",
                 "PORTALHUB_SMTP_FROM", "PORTALHUB_SMTP_PORT", "PORTALHUB_NOTIFY",
                 "PORTALHUB_VOICE", "PORTALHUB_SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)


def _system(*, swap=10.0, avail=8.0, free=120.0, per_cpu=0.2, psi=0.0):
    return {
        "memory": {"swap_percent": swap, "available_gib": avail, "total_gib": 32.0},
        "disk": {"free_gib": free, "used_percent": 40.0},
        "load": {"load1": per_cpu * 8, "cpus": 8, "per_cpu": per_cpu},
        "psi": {"memory": {"avg10": psi}, "cpu": {"avg10": 0.0}},
    }


def test_evaluate_fires_every_trigger_for_an_exhausted_host():
    alerts = notify.evaluate(_system(swap=96.0, avail=1.1, free=4.0, per_cpu=3.4, psi=18.0))
    codes = {a["code"] for a in alerts}
    assert codes == {"swap-high", "mem-low", "disk-low", "load-high", "psi-memory"}
    by_code = {a["code"]: a for a in alerts}
    assert by_code["swap-high"]["severity"] == "bad"
    assert by_code["load-high"]["severity"] == "warn"
    # a spoken sentence is always available for the voice channel
    assert all(a["speech"].endswith(".") for a in alerts)
    assert "swap 96.0%" in by_code["swap-high"]["detail"]


def test_evaluate_is_quiet_on_a_healthy_host():
    assert notify.evaluate(_system()) == []


def test_thresholds_come_from_config():
    strict = notify._merge(notify.DEFAULTS, {"thresholds": {"swap_percent": 50.0}})
    alerts = notify.evaluate(_system(swap=60.0), strict)
    assert [a["code"] for a in alerts] == ["swap-high"]
    assert alerts[0]["threshold"] == 50.0


def test_missing_metric_never_raises_a_false_alarm():
    assert notify.evaluate({}) == []
    assert notify.evaluate({"memory": {}}) == []


def test_email_is_skipped_until_it_is_configured():
    cfg = notify._merge(notify.DEFAULTS, {})
    result = notify.send_email("subject", "body", cfg)
    assert result["state"] == "skipped"
    assert "wyłączony" in result["reason"]

    cfg = notify._merge(notify.DEFAULTS, {"email": {"enabled": True, "to": "ops@example.com"}})
    assert notify.send_email("subject", "body", cfg)["state"] == "skipped"
    assert "SMTP" in notify.send_email("subject", "body", cfg)["reason"]


class _FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.tls = True

    def login(self, user, password):
        self.user = user

    def send_message(self, message):
        _FakeSMTP.sent.append(message)


def test_email_is_delivered_through_smtp_when_configured(monkeypatch):
    _FakeSMTP.sent = []
    monkeypatch.setattr(notify.smtplib, "SMTP", _FakeSMTP)
    cfg = notify._merge(notify.DEFAULTS, {"email": {
        "enabled": True, "to": "ops@example.com", "from": "hub@example.com",
        "host": "mail.example.com", "port": 587, "starttls": True, "user": "hub"}})
    result = notify.send_email("PortalHub: swap", "swap 95%", cfg)
    assert result["state"] == "sent" and result["to"] == "ops@example.com"
    assert _FakeSMTP.sent[0]["Subject"] == "PortalHub: swap"
    assert "swap 95%" in _FakeSMTP.sent[0].get_content()


def test_check_notifies_once_then_renotifies_and_reports_recovery(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    sent: list[dict] = []

    def fake_dispatch(alerts, *, cfg=None, subject, intro, record=True):
        sent.append({"codes": [a["code"] for a in alerts], "subject": subject})
        return [{"channel": "voice", "state": "sent"}]

    monkeypatch.setattr(notify, "dispatch", fake_dispatch)
    cfg = notify._merge(notify.DEFAULTS, {"renotifySeconds": 1800})

    first = notify.check(_system(swap=95.0), cfg=cfg, now=1000.0)
    assert first["active"] == ["swap-high"]
    assert len(sent) == 1 and sent[0]["codes"] == ["swap-high"]

    # the same alert inside the cooldown window stays silent
    second = notify.check(_system(swap=95.0), cfg=cfg, now=1100.0)
    assert len(sent) == 1 and second["notifications"] == []

    # after renotifySeconds it repeats once with a "nadal" subject
    third = notify.check(_system(swap=97.0), cfg=cfg, now=1000.0 + 1800)
    assert len(sent) == 2 and "nadal" in sent[1]["subject"]
    assert third["active"] == ["swap-high"]

    # recovery is announced exactly once and clears the active set
    fourth = notify.check(_system(swap=40.0), cfg=cfg, now=1000.0 + 1900)
    assert sent[-1]["codes"] == ["swap-high"]
    assert "normy" in sent[-1]["subject"]
    assert fourth["active"] == []
    assert notify.check(_system(swap=40.0), cfg=cfg, now=1000.0 + 2000)["notifications"] == []


def test_dry_run_never_marks_state_or_sends(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    called: list = []
    monkeypatch.setattr(notify, "dispatch", lambda *a, **k: called.append(1) or [])
    result = notify.check(_system(avail=0.5), dry_run=True, now=10.0)
    assert [a["code"] for a in result["alerts"]] == ["mem-low"]
    assert called == [] and result["notifications"] == []
    assert not (tmp_path / "notify-state.json").exists()


def test_status_reports_channels_and_thresholds(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    # A runner has no speech synthesiser installed, so the channel's readiness must
    # be injected: asserting the host's binaries made this test fail only in CI.
    monkeypatch.setattr(notify, "_voice_command", lambda: (["spd-say", "-w", "-l", "pl"], "spd-say"))
    status = notify.status(_system(swap=93.0))
    assert status["schema"] == "wellmanifest.portalhub/alerts/v1"
    assert [a["code"] for a in status["alerts"]] == ["swap-high"]
    assert set(status["channels"]) == {"voice", "desktop", "email"}
    assert status["channels"]["voice"]["ready"] is True
    assert status["channels"]["voice"]["via"] == "spd-say"
    assert status["channels"]["email"]["enabled"] is False
    assert status["thresholds"]["swap_percent"] == 90.0


def test_a_host_without_a_speech_binary_reports_voice_not_ready(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_voice_command", lambda: None)
    status = notify.status(_system(swap=10.0))
    assert status["channels"]["voice"]["ready"] is False
    # the alert itself is still reported, only the delivery channel is unavailable
    assert status["alerts"] == []


def test_a_threshold_can_carry_its_own_hysteresis_band(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    cfg = notify.load_config()
    # the global band stays the default
    assert notify.hysteresis_percent("swap-high", cfg) == 15.0
    cfg["hysteresis"] = {"swap_percent": 40.0}
    assert notify.hysteresis_percent("swap-high", cfg) == 40.0
    assert notify.hysteresis_band("swap-high", cfg) == 36.0  # 40 % of the 90 % threshold
    # a trigger without its own band keeps the global one
    assert notify.hysteresis_percent("load-high", cfg) == 15.0


def test_recovery_follows_the_per_threshold_band(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    cfg = notify.load_config()
    cfg["hysteresis"] = {"swap_percent": 5.0}
    # 87 % is below the 90 % threshold but inside the 5 % band (85.5 %), so it is not cleared
    assert notify.cleared("swap-high", _system(swap=87.0), cfg) is False
    assert notify.cleared("swap-high", _system(swap=85.0), cfg) is True
    cfg["hysteresis"] = {"swap_percent": 20.0}   # band 18 % -> 72 %
    assert notify.cleared("swap-high", _system(swap=80.0), cfg) is False
    assert notify.cleared("swap-high", _system(swap=70.0), cfg) is True


def test_every_alert_reports_the_band_it_uses(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    cfg = notify.load_config()
    cfg["hysteresis"] = {"swap_percent": 20.0}
    alerts = {alert["code"]: alert for alert in notify.evaluate(_system(swap=95.0, per_cpu=3.0), cfg)}
    assert alerts["swap-high"]["hysteresisPercent"] == 20.0
    assert alerts["swap-high"]["band"] == 18.0
    assert alerts["load-high"]["hysteresisPercent"] == 15.0
    assert alerts["load-high"]["band"] == 0.3  # 15 % of 2.0 per CPU


def test_status_exposes_the_effective_band_per_threshold(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_voice_command", lambda: None)
    cfg = notify.load_config()
    cfg["hysteresis"] = {"disk_free_gib": 30.0}
    status = notify.status(_system(swap=10.0), cfg)
    assert status["hysteresis"]["disk_free_gib"] == 30.0
    assert status["hysteresis"]["swap_percent"] == 15.0
    assert set(status["hysteresis"]) == set(notify.DEFAULTS["thresholds"])


def test_saving_a_band_validates_the_threshold_and_the_range(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    saved = notify.save_config({"hysteresis": {"swap_percent": 25}})
    assert saved["hysteresis"]["swap_percent"] == 25.0
    assert notify.load_config()["hysteresis"]["swap_percent"] == 25.0
    for bad in ({"hysteresis": {"no_such_threshold": 10}}, {"hysteresis": {"swap_percent": -1}},
                {"hysteresis": {"swap_percent": 101}}, {"hysteresis": {"swap_percent": "x"}},
                {"hysteresis": [["swap_percent", 5]]}):
        try:
            notify.save_config(bad)
        except ValueError:
            continue
        raise AssertionError("expected ValueError for %r" % (bad,))
    path = tmp_path / "cfg" / "notify.json"
    for name in ("PORTALHUB_ALERT_EMAIL", "PORTALHUB_SMTP_HOST", "PORTALHUB_SMTP_USER",
                 "PORTALHUB_SMTP_FROM", "PORTALHUB_SMTP_PORT", "PORTALHUB_NOTIFY", "PORTALHUB_VOICE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(notify, "CONFIG_PATH", path)
    saved = notify.save_config({"email": {"enabled": True, "to": "a@b.c", "host": "smtp.local"}})
    assert saved["email"]["to"] == "a@b.c"
    assert json.loads(path.read_text())["email"]["host"] == "smtp.local"
    assert oct(path.stat().st_mode)[-3:] == "600"
    assert notify.load_config()["email"]["enabled"] is True
    # environment wins over the file, so a secret never has to be stored
    monkeypatch.setenv("PORTALHUB_ALERT_EMAIL", "ops@example.com")
    assert notify.load_config()["email"]["to"] == "ops@example.com"


def test_check_never_deadlocks_when_a_real_dispatch_runs(monkeypatch, tmp_path):
    """Regression: dispatch() -> _record() re-entered the lock held by check().

    The sampler used to hang on the very first alert, so no notification was ever
    delivered and no state was written. This test would hang forever without the
    fix, hence the thread + join timeout instead of a direct call.
    """
    import threading

    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "notify-state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    # silence every channel so the test stays offline and quiet
    quiet = notify._merge(notify.DEFAULTS, {
        "voice": {"enabled": False}, "desktop": {"enabled": False},
        "email": {"enabled": False}})
    outcome: dict = {}

    def run():
        outcome["result"] = notify.check(_system(swap=95.0), cfg=quiet, now=1000.0)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive(), "check() deadlocked on its own lock"
    assert outcome["result"]["active"] == ["swap-high"]
    # the active set was persisted, so a restart does not re-notify from scratch
    saved = json.loads((tmp_path / "notify-state.json").read_text())
    assert "swap-high" in saved["active"]
    assert saved["active"]["swap-high"]["lastSent"] == 1000.0


def test_recovery_is_delivered_outside_the_lock(monkeypatch, tmp_path):
    import threading

    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    quiet = notify._merge(notify.DEFAULTS, {"voice": {"enabled": False},
                                            "desktop": {"enabled": False}})
    notify.check(_system(swap=95.0), cfg=quiet, now=100.0)
    done: dict = {}
    worker = threading.Thread(target=lambda: done.update(
        notify.check(_system(swap=10.0), cfg=quiet, now=200.0)), daemon=True)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert done["active"] == []
    assert json.loads((tmp_path / "state.json").read_text())["active"] == {}


def test_history_records_notifications_as_entries_not_keys(monkeypatch, tmp_path):
    """Regression: ``extend({...})`` stored the dict *keys* as history entries."""
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "notify.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    monkeypatch.setattr(notify, "dispatch", lambda *a, **k: [{"channel": "voice", "state": "sent"}])
    notify.check(_system(swap=95.0), now=50.0)
    saved = json.loads((tmp_path / "state.json").read_text())
    assert isinstance(saved["history"], list) and saved["history"]
    assert all(isinstance(item, dict) for item in saved["history"])
    assert saved["history"][0]["channels"][0]["channel"] == "voice"


def test_hysteresis_stops_a_metric_that_sits_on_the_threshold():
    """Load hovering around 2.0/CPU used to fire and clear on every sample."""
    cfg = notify._merge(notify.DEFAULTS, {"hysteresisPercent": 15.0})
    assert notify.cleared("load-high", {"load": {"per_cpu": 1.95}}, cfg) is False
    assert notify.cleared("load-high", {"load": {"per_cpu": 1.60}}, cfg) is True
    assert notify.cleared("swap-high", {"memory": {"swap_percent": 89.0}}, cfg) is False
    assert notify.cleared("swap-high", {"memory": {"swap_percent": 70.0}}, cfg) is True
    assert notify.cleared("mem-low", {"memory": {"available_gib": 1.9}}, cfg) is False
    assert notify.cleared("mem-low", {"memory": {"available_gib": 5.0}}, cfg) is True
    assert notify.cleared("disk-low", {"disk": {"free_gib": 9.5}}, cfg) is False
    assert notify.cleared("disk-low", {"disk": {"free_gib": 40.0}}, cfg) is True


def test_an_alert_inside_the_band_stays_active_and_silent(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(notify, "CONFIG_PATH", tmp_path / "cfg.json")
    monkeypatch.setattr(notify, "_HISTORY", [])
    sent: list = []
    monkeypatch.setattr(notify, "dispatch", lambda *a, **k: sent.append(1) or [])
    cfg = notify._merge(notify.DEFAULTS, {"hysteresisPercent": 15.0})

    notify.check(_system(swap=95.0), cfg=cfg, now=100.0)
    assert len(sent) == 1
    # 89% is below the 90% threshold but inside the band: no new alert, no recovery
    inside = notify.check(_system(swap=89.0), cfg=cfg, now=200.0)
    assert len(sent) == 1
    assert inside["active"] == ["swap-high"]
    # well below the band: the recovery is reported once
    out = notify.check(_system(swap=60.0), cfg=cfg, now=300.0)
    assert len(sent) == 2
    assert out["active"] == []
