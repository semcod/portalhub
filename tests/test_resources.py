"""Group release and per-application priorities (swap first)."""

from __future__ import annotations

import json

from portalhub import resources


def _runner(table):
    """Fake `systemctl` that answers MemorySwapCurrent/MemoryCurrent from `table`."""

    def run(args, timeout=5.0):
        if args[:4] == ["systemctl", "--user", "list-units", "--type=service"]:
            return "\n".join(name for name in table) + "\n"
        if args[:3] == ["systemctl", "--user", "show"]:
            names = [a for a in args[3:] if not a.startswith("-") and a not in {"Id", "MemorySwapCurrent", "MemoryCurrent"}]
            blocks = []
            for name in names:
                swap, mem = table.get(name, (0, 0))
                blocks.append(
                    f"Id={name}\nMemorySwapCurrent={int(swap * 1048576)}\nMemoryCurrent={int(mem * 1048576)}\n"
                )
            return "\n".join(blocks)
        return ""

    return run


class PriorityTests:
    pass


def test_priority_longest_pattern_wins():
    table = {"shs-*": "high", "shs-watchdog*": "critical", "*": "low"}
    assert resources.priority_for("shs-watchdog.service", table) == "critical"
    assert resources.priority_for("shs-repo-worker.service", table) == "high"
    assert resources.priority_for("unmatched.service", table) == "low"


def test_default_priorities_protect_the_console_and_the_ledger():
    assert resources.priority_for("portalhub.service") == "critical"
    assert resources.priority_for("urtlog-api.service") == "critical"
    assert resources.priority_for("shs-watchdog.service") == "high"
    assert resources.priority_for("ollama-gate.service") == "disposable"


def test_operator_overrides_round_trip(tmp_path):
    path = tmp_path / "priorities.json"
    resources.save_priorities({"my-app*": "disposable", "bad*": "nonsense"}, path)
    assert json.loads(path.read_text()) == {"my-app*": "disposable"}
    assert resources.load_priorities(path)["my-app*"] == "disposable"


def test_collect_orders_lowest_priority_first_and_biggest_swap_inside_it():
    table = {
        "portalhub.service": (100, 200),
        "c2004-koru.service": (1500, 100),
        "koru-lane.service": (900, 100),
        "ollama.service": (0, 500),
    }
    groups = resources.collect(priorities=resources.DEFAULT_PRIORITIES, run=_runner(table))
    assert [g["name"] for g in groups] == [
        "ollama.service", "c2004-koru.service", "koru-lane.service", "portalhub.service",
    ]
    assert groups[0]["priority"] == "disposable"
    assert groups[-1]["protected"] is True


def test_plan_stops_once_the_target_swap_is_reachable():
    groups = [
        {"id": "unit:a", "name": "a.service", "priority": "disposable", "weight": 4, "swapMiB": 600.0, "action": "systemctl --user stop a.service"},
        {"id": "unit:b", "name": "b.service", "priority": "low", "weight": 3, "swapMiB": 600.0, "action": "systemctl --user stop b.service"},
        {"id": "unit:c", "name": "c.service", "priority": "high", "weight": 1, "swapMiB": 900.0, "action": "systemctl --user stop c.service"},
    ]
    plan = resources.plan(groups, current_swap_percent=90.0, target_swap_percent=88.0, swap_total_gib=40.0)
    assert plan["neededSwapMiB"] == 819.2
    assert plan["plannedSwapMiB"] == 1200.0
    assert [step["name"] for step in plan["steps"]] == ["a.service", "b.service"]
    assert plan["dryRun"] is True


def test_plan_never_touches_critical_or_below_the_floor():
    groups = [
        {"id": "unit:portalhub.service", "name": "portalhub.service", "priority": "critical", "weight": 0, "swapMiB": 5000.0, "protected": True, "action": "systemctl --user stop portalhub.service"},
        {"id": "unit:high.service", "name": "high.service", "priority": "high", "weight": 1, "swapMiB": 5000.0, "action": "systemctl --user stop high.service"},
        {"id": "unit:low.service", "name": "low.service", "priority": "low", "weight": 3, "swapMiB": 100.0, "action": "systemctl --user stop low.service"},
    ]
    plan = resources.plan(groups, priority_floor="normal")
    assert [step["name"] for step in plan["steps"]] == ["low.service"]


def test_release_requires_confirm():
    result = resources.release([{"id": "x", "action": "systemctl --user stop a.service"}], confirm=False)
    assert result["ok"] is False and "confirm" in result["error"]


def test_release_refuses_a_protected_unit_and_stops_the_rest():
    called = []

    def run(args, timeout=5.0):
        called.append(args)
        return ""

    result = resources.release(
        [
            {"id": "unit:urtlog-api.service", "action": "systemctl --user stop urtlog-api.service"},
            {"id": "unit:ollama.service", "action": "systemctl --user stop ollama.service"},
        ],
        confirm=True,
        run=run,
    )
    assert [item["ok"] for item in result["released"]] == [False, True]
    assert called == [["systemctl", "--user", "stop", "ollama.service"]]
    assert result["count"] == 2


def test_importance_keeps_working_apps_and_frees_idle_low_priority_ones():
    assert resources.importance({"protected": True}, None)[0] == "keep"
    active = {"cpuMs": 120.0, "elapsedS": 5.0, "cpuPercent": 9.0, "active": True}
    level, reason = resources.importance({"priority": "disposable"}, active)
    assert level == "keep" and "pracuje" in reason
    idle = {"cpuMs": 0.0, "elapsedS": 12.0, "cpuPercent": 0.0, "active": False}
    assert resources.importance({"priority": "disposable"}, idle)[0] == "release-first"
    ticking = {"cpuMs": 120.0, "elapsedS": 16.0, "cpuPercent": 0.75, "active": False, "ticking": True}
    level, reason = resources.importance({"priority": "normal", "swapMiB": 4200.0}, ticking)
    assert level == "optional" and "4200 MiB" in reason
    assert resources.importance({"priority": "high"}, idle)[0] == "optional"
    assert resources.importance({"priority": "low"}, None)[0] == "unknown"


def test_plan_skips_a_group_that_is_working_right_now():
    groups = [
        {"id": "unit:busy", "name": "busy.service", "priority": "disposable", "weight": 4,
         "swapMiB": 900.0, "importance": "keep", "action": "systemctl --user stop busy.service"},
        {"id": "unit:idle", "name": "idle.service", "priority": "disposable", "weight": 4,
         "swapMiB": 300.0, "importance": "release-first", "action": "systemctl --user stop idle.service"},
    ]
    plan = resources.plan(groups, current_swap_percent=90.0, target_swap_percent=85.0, swap_total_gib=40.0)
    assert [step["name"] for step in plan["steps"]] == ["idle.service"]
    assert plan["steps"][0]["importance"] == "release-first"


def test_index_html_script_parses():
    """A real newline inside a JS string blanked the whole page once."""
    import re

    from portalhub import server

    scripts = re.findall(r"<script>(.*?)</script>", server.INDEX_HTML, re.S)
    assert scripts, "index page has no script block"
    for script in scripts:
        # A single-quoted JS string may never be split across lines: one stray
        # newline broke the whole script and the page rendered blank.
        for number, line in enumerate(script.splitlines(), 1):
            assert line.count("'") % 2 == 0, (
                f"unterminated single quote at script line {number}: {line[:80]}"
            )
        # the features themselves must be present, not just syntactically valid
        for marker in ("function drawChart(", "function enhanceTables(", "function sortBy("):
            assert marker in script, f"missing {marker}"


def test_operations_layer_names_action_uris_and_rest_capsules():
    from portalhub import server

    payload = server.resources_operations()
    assert payload["schema"] == "wellmanifest.portalhub/operations/v1"
    uris = {op["uri"]: op for op in payload["operations"]}
    assert "uri://portalhub/resources/list" in uris
    release = uris["uri://portalhub/resources/release"]
    assert release["method"] == "POST" and release["effect"] == "mutate"
    assert release["arguments"]["confirm"]["required"] is True
    for op in payload["operations"]:
        assert op["uri"].startswith("uri://portalhub/")
        assert op["rest"].startswith("/api/")


def test_openapi_document_covers_the_release_operation():
    from portalhub import server

    document = server.openapi_document("127.0.0.1", 18880)
    assert document["openapi"].startswith("3.")
    assert document["servers"][0]["url"] == "http://127.0.0.1:18880"
    body = document["paths"]["/api/resources/release"]["post"]
    assert body["operationId"] == "portalhub_resources_release"
    assert body["requestBody"]["content"]["application/json"]["schema"]["required"] == ["ids", "confirm"]


def test_terminal_scopes_are_named_by_their_leader_and_protected_by_priority():
    assert resources.priority_for("vte-spawn-abc.scope") == "high"
    tab = "vte-spawn-abc.scope"
    assert resources._label_from_cmd("bash -ic cline -i --id 1796935", tab) == "terminal: cline"
    assert resources._label_from_cmd("bash", tab) == "terminal: shell"
    assert resources._label_from_cmd("/usr/bin/htop", tab) == "terminal: htop"
    assert resources._label_from_cmd("") == ""
    # an app scope keeps its own name: snap.opencode is not somebody's terminal
    assert resources._label_from_cmd("opencode -s ses_x", "snap.opencode.opencode-1.scope") == "opencode"


def test_current_cgroup_parser_handles_the_leading_colon():
    assert resources._current_cgroup().startswith("/")


def test_metrics_history_is_bounded_to_the_window():
    from portalhub import server

    server._METRICS.clear()
    server._METRICS.append(server.sample_metrics(now=1.0))
    server._METRICS.append(server.sample_metrics())
    history = server.metrics_history()
    assert history["schema"] == "wellmanifest.portalhub/metrics-history/v1"
    assert history["windowSeconds"] == 180
    assert history["intervalSeconds"] == 10
    assert [s["t"] for s in history["samples"]] != []
    assert all(set("t cpu ram swap".split()) <= set(s) for s in history["samples"])
    # a sample from long ago is filtered out, not returned
    assert len(history["samples"]) == 1


def test_thumbnail_cache_is_local_only_and_ttl_bounded():
    from portalhub import server

    # an egress probe would make PortalHub a proxy: only local hosts may be thumbnailed
    assert server._thumb_allowed("http://127.0.0.1:18880/") is True
    assert server._thumb_allowed("http://192.168.1.10:3000/") is True
    assert server._thumb_allowed("https://example.com/") is False
    assert server._thumb_allowed("file:///etc/passwd") is False
    assert server._thumb_allowed("") is False

    assert server.THUMB_TTL == 600
    key = server.thumb_key("http://127.0.0.1:18880/")
    assert len(key) == 16 and all(c in "0123456789abcdef" for c in key)
    assert server.thumb_key("http://127.0.0.1:18880/") == key  # stable cache key
    status = server.thumb_status("http://127.0.0.1:18880/")
    assert status["state"] in {"fresh", "stale", "missing", "disabled"}
    assert status["ttlSeconds"] == 600


def test_thumbnail_snapshot_never_blocks_and_skips_remote_urls():
    from portalhub import server

    snapshot = server.thumbs_snapshot(urls=["https://example.com/", ""], capture=True)
    assert snapshot["schema"] == "wellmanifest.portalhub/thumbs/v1"
    assert snapshot["items"] == []  # nothing to capture: no egress
    assert snapshot["started"] == 0


def test_portal_rows_expose_a_thumbnail_descriptor():
    from portalhub import server

    for row in server.portal_rows():
        thumb = row.get("thumb")
        assert thumb is None or {"key", "url", "status"} <= set(thumb)


def test_index_emits_every_dataset_section():
    from portalhub import server

    html = server.INDEX_HTML
    # one catalog table replaced the four overlapping portal tables
    assert "dsRender('svc','Katalog usług" in html
    for gone in ("'pui'", "'papi'", "'pctl'"):
        assert gone not in html, gone
    for key in ("vms", "prob", "svc", "sub", "timers", "top", "res", "found", "notify", "uribus"):
        assert "dsRender('%s'" % key in html, key
    for marker in ("dsMode(", "dsClose(", "dsRestore(", "dsFreeze(", 'class="mtab'):
        assert marker in html, marker


def test_page_searches_and_groups_all_data_locally():
    from portalhub import server

    html = server.INDEX_HTML
    # one search box for every dataset, with a categorized result section and hit counter
    for marker in ("function hit(", "function hl(", "<mark>", "found-list", 'id="qcount"'):
        assert marker in html, marker
    assert "id=\"q\"" in html and "Szukaj we wszystkich danych" in html
    # a filtered category with no match is hidden, so the page stays categorized
    # one table, so a filtered-out category is hidden through its row filter only
    assert "(q&&!svcRows.length)?''" in html
    for cat in ("Usługi", "VMs", "Problemy", "Subdomeny", "Timery", "Top procesy", "Grupy zasobów"):
        assert cat in html, cat


def test_sections_refresh_independently_and_can_be_frozen():
    from portalhub import server

    html = server.INDEX_HTML
    # per-section diffing: an unchanged section is never rewritten
    assert "function mount(key,html)" in html
    assert "if(el&&!ALLOW[key]&&(LAST[key]===html||sectionFrozen(key))){app.appendChild(el);return}" in html
    assert "function renderInto(id,html)" in html
    assert "function resortAll(root)" in html
    # sorting survives a refresh because it is re-applied to the new body
    assert "resortAll(el);enhanceTables(el,key)" in html
    # a 10 s full-page rebuild is gone: render must not assign innerHTML on #app
    assert "app.innerHTML=" not in html
    # global pause + per-section freeze
    assert "function setPaused(" in html and "PAUSED" in html
    assert 'id="pause"' in html and "zamrożona" in html


def test_index_wires_thumbnails_from_the_local_cache():
    from portalhub import server

    for marker in ('img.thumb', 'thumbAsk(', 'thumbRefresh(', '/api/thumbs/capture', '/thumb/'):
        assert marker in server.INDEX_HTML, marker
    # the preview must come from the server cache, never from a live cross-origin embed
    assert '<iframe' not in server.INDEX_HTML


def test_chart_is_svg_and_status_badge_is_not_a_filled_pill():
    import re

    from portalhub import server

    html = server.INDEX_HTML
    assert '<svg viewBox="0 0 ${W} ${H}"' in html
    assert "<canvas" not in html
    # a global .bad background painted the badge text invisible on its own fill
    assert not re.search(r"(^|[},])\.bad\{background", html)
    assert ".dot.bad{background:var(--bad)}" in html


def test_page_signals_alerts_with_voice_and_email_controls():
    from portalhub import server

    html = server.INDEX_HTML
    # browser-side voice (Web Speech + beep) works without any server dependency
    for marker in ("speechSynthesis", "SpeechSynthesisUtterance", "AudioContext",
                   "function checkVoice(", "function toggleVoice(", "function beep("):
        assert marker in html, marker
    # server-side channels are driven from the page too
    for marker in ("/api/alerts/test", "/api/alerts/check", "/api/alerts/config",
                   "Zapisz adres e-mail", "Włącz dźwięk w tej karcie",
                   "alert-email"):
        assert marker in html, marker
    assert "ph.voice" in html  # the sound preference survives a reload


def test_thumbnail_gallery_is_a_two_column_grid_with_one_line_meta():
    from portalhub import server

    html = server.INDEX_HTML
    # opening a thumbnail shows a grid gallery, two columns on wide screens
    assert 'id="lb"' in html and 'id="lb-grid"' in html
    assert ".lb-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))" in html
    assert "function openGallery(" in html and "function closeGallery(" in html
    assert 'onclick="openGallery(${r.port})"' in html  # clicking a thumbnail opens it by port
    assert 'id="gallery"' in html  # and there is a header entry point
    # one single line of information per thumbnail, with icon glyphs
    assert "function lbLine(" in html and 'class="lb-line"' in html
    assert "white-space:nowrap" in html
    assert "func" in html and "fmtAge" in html
    # clicking a tile enlarges it to the full width of the grid
    assert "function lbZoom(" in html and ".lb-card.wide{grid-column:1/-1}" in html


def test_gallery_cards_carry_a_name_and_action_bar_with_svg_icons():
    from portalhub import server

    html = server.INDEX_HTML
    # the cards are built from the service catalog, so they know their actions
    assert "((state&&state.services&&state.services.rows)||[])" in html
    assert "function lbBar(p)" in html and 'class="lb-bar"' in html
    assert 'class="lb-name"' in html and 'class="lb-acts"' in html
    # icons are real SVG symbols, not unicode glyphs
    assert '<symbol id="i-restart"' in html and '<symbol id="i-stop"' in html
    assert '<symbol id="i-check"' in html and '<symbol id="i-lock"' in html
    assert 'const icon=(name,cls)=>`<svg class="ic' in html
    assert '<use href="#i-${name}"/>' in html
    # a row that cannot be stopped says so instead of offering a checkbox
    assert "function lbSelectable(p)" in html
    assert "nie można zaznaczyć — brak jednostki systemd i kontenera" in html
    assert "function lbToggle(port)" in html and 'id="lb-sel"' in html
    assert "function lbStopSelected()" in html


def test_grid_view_and_focused_card_live_in_the_url():
    from portalhub import server

    html = server.INDEX_HTML
    assert "const GRID={open:false,focus:null}" in html
    assert "put('view',GRID.open?'grid':'');put('grid',GRID.focus?String(GRID.focus):'')" in html
    assert "if(view==='grid'||TRACE.act==='gallery'){GRID.open=true}" in html
    assert "if(grid)GRID.focus=grid" in html
    # a pasted grid link reopens the grid after the first state load
    assert "load().then(()=>{if(GRID.open)openGallery('')})" in html
    # the header says which grid you are in, and every card names itself on hover
    assert "const gridLabel=()=>" in html
    assert "title.textContent=(q?`„${q}” · `:'')+gridLabel()" in html
    assert 'class="lb-port"' in html and ".lb-card:hover .lb-port{opacity:1}" in html


def test_every_action_leaves_a_debug_trace_in_the_url():
    from portalhub import server

    html = server.INDEX_HTML
    assert "const TRACE={act:'',arg:'',at:'',n:0}" in html
    assert "function trace(act,arg)" in html
    assert "put('act',TRACE.act);put('arg',TRACE.arg)" in html
    assert "TRACE.act=prm.get('act')||''" in html  # a pasted link replays the breadcrumb
    assert 'id="trace"' in html
    for act in ("'mode'", "'freeze'", "'filter'", "'group'", "'search'", "'gallery'",
                "'svc:'+action", "'select'", "'pause'", "'refresh'"):
        assert act in html, act


def test_catalog_rows_can_be_grouped_by_category_family_or_status():
    from portalhub import server

    html = server.INDEX_HTML
    assert "function dsGroup(key,group)" in html
    assert "onchange=\"dsGroup('svc',this.value)\"" in html
    for option in ("['category','kategoria']", "['family','rodzina produktu']", "['status','status']"):
        assert option in html, option
    assert "DS.svc&&DS.svc.group" in html


def test_escape_closes_the_gallery_before_clearing_the_filter():
    from portalhub import server

    html = server.INDEX_HTML
    # one document-level handler: gallery first, then the global filter
    assert "if(lb&&lb.classList.contains('on')){closeGallery();return}" in html
    assert "Esc clears the global filter too, not only while the search box has focus" in html
    assert "qEl.dispatchEvent(new Event('input'))" in html


def test_thumbnails_and_alerts_reach_a_lan_browser_but_control_does_not():
    import inspect

    from portalhub import server

    src = inspect.getsource(server.Handler)
    # a page opened as http://<lan-ip>:18880/ must still be able to preview and alert
    assert "def _local_client(self) -> bool:" in src
    assert "startswith(LOCAL_PREFIXES)" in src
    for route in ('"/api/thumbs/capture"', '"/api/alerts/test"', '"/api/alerts/check"'):
        idx = src.index("startswith(%s)" % route)
        assert "_local_client()" in src[idx:idx + 220], route
    # destructive actions stay on loopback
    for route in ('"/api/services/action"', '"/api/resources/release"'):
        idx = src.index("startswith(%s)" % route)
        assert "_control_allowed()" in src[idx:idx + 260], route


def test_missing_thumbnails_do_not_flood_the_console_with_404s():
    from portalhub import server

    html = server.INDEX_HTML
    # the image is only rendered once the cache actually has it
    assert "const thumbKnown=r=>" in html
    assert "(thumbKnown(r)?`<img class=\"thumb\"" in html
    assert "▣ podgląd</button>`" in html


def test_pause_is_visible_immediately():
    from portalhub import server

    html = server.INDEX_HTML
    assert "if(st)st.textContent='wstrzymane (❚❚ Pauza)'" in html
    assert "auto-odświeżanie wstrzymane" in html


def test_text_input_style_does_not_stretch_checkboxes():
    from portalhub import server

    html = server.INDEX_HTML
    assert "input:not([type=checkbox]):not([type=radio]){" in html
    assert "input[type=checkbox],input[type=radio]{width:15px" in html
    # the old blanket rule would make every checkbox 240 px wide
    assert "min-width:240px}" in html and "\ninput{background:#0f1620" not in html


def test_catalog_can_show_only_problem_rows():
    from portalhub import server

    html = server.INDEX_HTML
    assert "{id:'problems',label:'tylko problemy'" in html
    assert "const svcProblem=r=>['warn','bad'].includes(dot(r.probe||{}))" in html
    assert "svcSel==='problems'?svcProblem(r)" in html


def test_filters_are_deep_linkable():
    from portalhub import server

    html = server.INDEX_HTML
    assert "function readUrl()" in html and "function syncUrl()" in html
    assert "put('q',q);put('cat'" in html
    assert "u.searchParams.set(k,v)" in html
    # read on boot, write on every filter change
    assert "readUrl();\n" in html
    assert "dsSave();LAST[key]=null;syncUrl();render()" in html


def test_polling_stops_while_the_tab_is_hidden():
    from portalhub import server

    html = server.INDEX_HTML
    assert "document.addEventListener('visibilitychange'" in html
    assert "VISIBLE=!document.hidden" in html
    assert "karta w tle — odświeżanie wstrzymane" in html
    assert "if((PAUSED||!VISIBLE)&&!force)" in html


def test_page_knows_what_the_browser_may_do():
    from portalhub import server

    html = server.INDEX_HTML
    assert "async function loadCaps()" in html and "'/api/whoami'" in html
    assert "const canAct=(r,a)=>" in html
    # a system unit is shown locked instead of failing with a bare 403
    assert "jednostka systemowa: uruchom z hosta 127.0.0.1:18880 lub ustaw PORTALHUB_TOKEN" in html
    assert "PORTALHUB-CONTROL-001" in html  # the denial explains itself
    assert "X-Portalhub-Token" in html


def test_grid_lists_every_service_not_only_the_ones_with_a_preview():
    from portalhub import server

    html = server.INDEX_HTML
    # a stopped container has no thumbnail: it must still get a card, or the grid cannot show it
    assert "function lbRank(p){if(!p.thumb||!p.thumb.key)return 3;" in html
    assert "const items=rows.filter(r=>!q||hit(r.name" in html
    assert "kontener zatrzymany" in html
    assert "usługa bez podglądu WWW" in html
    # the grid follows the same category filter as the catalog, so the URL fully describes it
    assert "(cat==='problems'?['warn','bad'].includes(dot(r.probe||{})):r.category===cat)" in html


def test_a_grid_link_names_a_card_the_grid_cannot_show():
    from portalhub import server

    html = server.INDEX_HTML
    # the grid must say why a pasted card is absent instead of rendering nothing
    assert "GRID.missing=focusNow&&!items.some(p=>String(p.port)===focusNow)?focusNow:null" in html
    assert "karta #${esc(GRID.missing)} nie występuje w tej siatce" in html
    assert "pokaż wszystkie usługi" in html


def test_actions_run_immediately_with_a_five_second_undo():
    from portalhub import server

    html = server.INDEX_HTML
    # a single service action no longer asks: the click is the confirmation
    assert "if(action!=='open'){const verb=names[action]||action;" not in html
    assert "Czy ' + verb" not in html
    # a toast with a five second undo is the safety net instead
    assert 'id="toast"' in html and 'class="toast"' in html
    assert "const UNDO={inverse:{" in html
    assert "UNDO.deadline=Date.now()+5000" in html
    assert "cofnij ${esc(opts.undo.action)} (5)" in html
    assert "async function toastUndo()" in html
    for pair in ("stop:'start'", "start:'stop'", "'docker-stop':'docker-start'", "'docker-start':'docker-stop'"):
        assert pair in html, pair
    # bulk stop is one toast with a bulk undo, also without a dialog
    assert "toast(`zatrzymano ${done.length} z ${sel.length}`" in html
    assert "undo:done.length?{list:done,action:'stop'}:null" in html
    # VM buttons report through the toast too
    assert "toast('vm '+action+' '+id" in html


def test_only_the_irreversible_bulk_release_still_asks():
    from portalhub import server

    html = server.INDEX_HTML
    dialogs = [line for line in html.splitlines() if 'confirm(' in line]
    assert len(dialogs) == 1, dialogs
    assert 'Zatrzymać ' in dialogs[0] and 'grup' in dialogs[0]


def test_catalog_shows_cpu_ram_io_and_gpu_per_service():
    from portalhub import server

    html = server.INDEX_HTML
    assert "function usageLine(r)" in html
    # a dedicated column in the table, and the same line on every gallery card
    assert "{key:'usage',label:'Zużycie CPU / RAM / IO / GPU'" in html
    assert 'class="lb-usage"' in html and '${usageLine(p)}' in html
    # real SVG icons, not emoji
    for symbol in ('i-cpu', 'i-ram', 'i-gpu', 'i-io'):
        assert '<symbol id="%s"' % symbol in html, symbol
    # the line names the metric, and says so when nothing could be measured
    for label in ('CPU tego procesu', 'RAM procesu (RSS)', 'dysk: odczyt / zapis', 'pamiec GPU procesu'):
        assert label in html, label
    assert 'brak pomiaru — proces innego użytkownika' in html


def test_page_has_a_uribus_view_with_the_last_two_hundred_events():
    from portalhub import server

    html = server.INDEX_HTML
    assert "'/api/uribus?limit=200'" in html
    assert "function ubHtml()" in html and "function loadUribus()" in html
    assert "Urubus — ${rows.length} z ${all.length} ostatnich zdarzeń" in html
    for column in ("'Czas'", "'Aktor'", "'Typ'", "'Status'", "'Cel'", "'Repozytorium'", "'Podsumowanie'"):
        assert column in html, column
    # status chips filter the same table, and a down bus is named, not faked
    assert "function dsStatus(key,st)" in html
    assert "brak połączenia z uribus" in html and 'heyasa-uribus-dispatcher' in html
    # the global search reaches the bus events as their own category
    assert "'Urubus (zdarzenia)'" in html
