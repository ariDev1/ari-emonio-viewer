"""Optional browser acceptance for Emonio measurement bars.

This test uses Playwright when it is available. It starts a deterministic
local mock API and never contacts a physical Emonio device.
"""
from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _block(vrms, irms, p, q, s, pf):
    return {
        "vrms": vrms, "irms": irms, "p": p, "q": q, "s": s,
        "frequency": 50.0, "energy": 1.0, "pf": pf,
        "quadrant": "AXIS", "flow": "ZERO_FLOW",
        "acquired_utc": "2026-12-14T10:00:00+00:00",
    }


def _payload(device_id, phases, total, cycle_id=1):
    return {
        "schema_version": 1,
        "event": "measurement",
        "device_id": device_id,
        "device_name": f"Device {device_id[-1].upper()}",
        "device_ip": "192.0.2.10",
        "firmware_version": "3.0.79-release",
        "transport": "MODBUS_TCP",
        "state": "ONLINE",
        "acquisition_state": "RUNNING",
        "sample_age_s": 0.1,
        "quality": "VALID",
        "warnings": [],
        "sample": {
            "cycle_id": cycle_id,
            "cycle_started_utc": "2026-12-14T10:00:00+00:00",
            "cycle_finished_utc": f"2026-12-14T10:00:{cycle_id % 60:02d}+00:00",
            "cycle_span_ms": 100.0,
            "schedule_lag_ms": 0.5,
            "phase_a": phases[0],
            "phase_b": phases[1],
            "phase_c": phases[2],
            "total": total,
            "derived": {
                "sum_p": sum(p["p"] for p in phases),
                "sum_q": sum(q["q"] for q in phases),
                "sum_s": sum(s["s"] for s in phases),
                "delta_p": total["p"] - sum(p["p"] for p in phases),
                "delta_q": total["q"] - sum(q["q"] for q in phases),
                "delta_s": total["s"] - sum(s["s"] for s in phases),
            },
        },
    }


BASE_A = _payload(
    "dev-a",
    [_block(230.0, 5.0, 1000.0, 200.0, 1020.0, 0.98),
     _block(231.0, 5.1, 1010.0, 205.0, 1030.0, 0.98),
     _block(229.0, 4.9, 990.0, 195.0, 1010.0, 0.98)],
    _block(230.0, 15.0, 3000.0, 600.0, 3060.0, 0.98),
)
BASE_B = _payload(
    "dev-b",
    [_block(400.0, 80.0, -20000.0, -5000.0, 20600.0, -0.97),
     _block(401.0, 90.0, -22000.0, -6000.0, 22800.0, -0.96),
     _block(399.0, 70.0, -18000.0, -4000.0, 18400.0, -0.97)],
    _block(400.0, 240.0, -60000.0, -15000.0, 61800.0, -0.97),
)


def _make_app(frontend_dir: Path, state: dict):
    from aiohttp import web

    async def index(request):
        return web.FileResponse(frontend_dir / "index.html")

    async def static_file(request):
        path = (frontend_dir / request.match_info["path"]).resolve()
        if not str(path).startswith(str(frontend_dir.resolve())) or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def config_runtime(request):
        return web.json_response({
            "default_device": "dev-a",
            "recording_default_interval_s": 10,
            "devices": [
                {"id": "dev-a", "name": "Device A", "host": "192.0.2.10",
                 "poll_interval_s": 2.0, "firmware_version": "3.0.79-release", "enabled": True},
                {"id": "dev-b", "name": "Device B", "host": "192.0.2.11",
                 "poll_interval_s": 2.0, "firmware_version": "3.0.79-release", "enabled": True},
                {"id": "dev-c", "name": "Device C", "host": "192.0.2.12",
                 "poll_interval_s": 2.0, "firmware_version": "3.0.79-release", "enabled": True},
            ],
        })

    async def devices(request):
        return web.json_response([
            {"device_id": "dev-a", "state": "ONLINE", "acquisition_state": "RUNNING",
             "sample_age_s": 0.1, "transport": "MODBUS_TCP", "quality": "VALID"},
            {"device_id": "dev-b", "state": "ONLINE", "acquisition_state": "RUNNING",
             "sample_age_s": 0.1, "transport": "MODBUS_TCP", "quality": "VALID"},
            {"device_id": "dev-c", "state": "OFFLINE", "acquisition_state": "DISCONNECTED",
             "sample_age_s": None, "transport": None, "quality": None},
        ])

    async def device(request):
        device_id = request.match_info["device_id"]
        sample = state["payloads"].get(device_id)
        if sample is None:
            return web.json_response({
                "device_id": device_id, "state": "OFFLINE",
                "acquisition_state": "DISCONNECTED", "sample": None})
        return web.json_response(sample)

    async def diagnostics(request):
        device_id = request.match_info["device_id"]
        return web.json_response({
            "device_id": device_id, "state": "ONLINE", "acquisition_state": "RUNNING",
            "sample_age_s": 0.1, "firmware_version": "3.0.79-release",
            "register_map_id": "P3-3.0.79-verified", "cycles_total": 1,
            "valid_cycles": 1, "invalid_cycles": 0, "timeouts": 0,
            "protocol_errors": 0, "decode_errors": 0, "reconnects": 0,
            "event_deliveries_dropped": 0,
        })

    async def empty_status(request):
        return web.json_response({"device_id": request.match_info.get("device_id"),
                                  "state": "DISCONNECTED", "active": [], "errors": [],
                                  "active_sessions": [], "capture": None,
                                  "status": "NOT_READ", "evidence": None})

    async def websocket(request):
        ws = web.WebSocketResponse(heartbeat=20.0)
        await ws.prepare(request)
        async for _ in ws:
            pass
        return ws

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/static/{path:.*}", static_file)
    app.router.add_get("/api/v1/config/runtime", config_runtime)
    app.router.add_get("/api/v1/devices", devices)
    app.router.add_get("/api/v1/devices/{device_id}", device)
    app.router.add_get("/api/v1/diagnostics/{device_id}", diagnostics)
    app.router.add_get("/api/v1/recording/status", empty_status)
    app.router.add_get("/api/v1/devices/{device_id}/scope", empty_status)
    app.router.add_get("/api/v1/devices/{device_id}/ct-config", empty_status)
    app.router.add_get("/api/v1/devices/{device_id}/modbus-evidence", empty_status)
    app.router.add_get("/ws/v1/measurements", websocket)
    return app


@pytest.fixture
def bar_service():
    pytest.importorskip("playwright.sync_api")
    from aiohttp import web

    state = {"payloads": {"dev-a": BASE_A, "dev-b": BASE_B, "dev-c": None}}
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    result = {}

    def run():
        asyncio.set_event_loop(loop)
        async def start():
            app = _make_app(ROOT / "frontend", state)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            result["runner"] = runner
            result["port"] = site._server.sockets[0].getsockname()[1]
        loop.run_until_complete(start())
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(10)
    yield f"http://127.0.0.1:{result['port']}/"
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)
    loop.run_until_complete(result["runner"].cleanup())
    loop.close()


def _open(browser, url, *, reduced_motion="no-preference"):
    context = browser.new_context(
        viewport={"width": 1366, "height": 900},
        reduced_motion=reduced_motion,
    )
    page = context.new_page()
    page.route("**/*", lambda route: route.abort()
               if ("fonts.googleapis.com" in route.request.url or
                   "fonts.gstatic.com" in route.request.url) else route.continue_())
    page.goto(url)
    page.wait_for_function(
        "document.querySelector('#device-name')?.textContent === 'Device A' && "
        "document.querySelector('#phase-a [data-bar-field=p] strong')?.textContent !== '—'")
    page.wait_for_timeout(200)
    return context, page


def _render(page, payload):
    page.evaluate(
        "async payload => { const m = await import('/static/js/measurements.js');"
        " m.renderMeasurementPayload(payload); }", payload)
    page.wait_for_timeout(60)


def _geometry(page):
    return page.evaluate(r"""() => {
      const panels = ['phase-a', 'phase-b', 'phase-c', 'phase-total'];
      const fields = ['vrms', 'irms', 'p', 'q', 's', 'pf'];
      const out = {};
      for (const panel of panels) {
        out[panel] = {};
        for (const field of fields) {
          const row = document.querySelector(`#${panel} [data-bar-field=${field}]`);
          const meter = row.querySelector('.cell-meter');
          const track = row.querySelector('.meter-track');
          const pos = row.querySelector('.meter-level.pos');
          const neg = row.querySelector('.meter-level.neg');
          const value = row.querySelector('strong');
          const width = el => el.getBoundingClientRect().width;
          out[panel][field] = {
            text: value.textContent,
            state: row.dataset.meterState || null,
            sign: row.dataset.sign || null,
            hidden: meter.hidden,
            meterWidth: width(meter),
            trackWidth: width(track),
            posWidth: width(pos),
            negWidth: width(neg),
            posColor: getComputedStyle(pos).backgroundColor,
            negColor: getComputedStyle(neg).backgroundColor,
            title: value.title,
          };
        }
      }
      return out;
    }""")


def _ratio(part_width, track_width):
    return part_width / track_width if track_width > 0 else 0.0


def test_browser_bars_render_scale_signs_invalid_stale_and_device_switch(bar_service):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch()
        context, page = _open(browser, bar_service, reduced_motion="reduce")
        try:
            geo = _geometry(page)
            for panel in ("phase-a", "phase-b", "phase-c", "phase-total"):
                for field in ("vrms", "irms", "p", "q", "s", "pf"):
                    assert geo[panel][field]["hidden"] is False, (panel, field)
            assert geo["phase-a"]["p"]["text"] == "+1000.0000"
            assert geo["phase-a"]["vrms"]["text"] == "230.0000"
            assert "graphical bar scale" in geo["phase-a"]["p"]["title"]
            assert "TOTAL reference" in geo["phase-total"]["p"]["title"]

            # Shared phase scale: 5 A, 10 A, 20 A give 1:2:4 bar lengths.
            asymmetric = copy.deepcopy(BASE_A)
            asymmetric["sample"]["cycle_id"] = 2
            asymmetric["sample"]["phase_a"]["irms"] = 5.0
            asymmetric["sample"]["phase_b"]["irms"] = 10.0
            asymmetric["sample"]["phase_c"]["irms"] = 20.0
            _render(page, asymmetric)
            geo = _geometry(page)
            ratios = [_ratio(geo[p]["irms"]["posWidth"], geo[p]["irms"]["trackWidth"])
                      for p in ("phase-a", "phase-b", "phase-c")]
            assert abs(ratios[1] / ratios[0] - 2.0) < 0.05
            assert abs(ratios[2] / ratios[0] - 4.0) < 0.08

            # Signed P and Q: one negative phase and one zero phase.
            signed = copy.deepcopy(BASE_A)
            signed["sample"]["cycle_id"] = 3
            signed["sample"]["phase_a"]["p"] = 1000.0
            signed["sample"]["phase_b"]["p"] = -1000.0
            signed["sample"]["phase_c"]["p"] = 0.0
            signed["sample"]["phase_a"]["q"] = -100.0
            signed["sample"]["phase_b"]["q"] = -200.0
            signed["sample"]["phase_c"]["q"] = -400.0
            _render(page, signed)
            geo = _geometry(page)
            assert geo["phase-a"]["p"]["sign"] == "positive"
            assert geo["phase-b"]["p"]["sign"] == "negative"
            assert geo["phase-c"]["p"]["sign"] == "zero"
            assert geo["phase-a"]["p"]["posWidth"] > 0
            assert geo["phase-b"]["p"]["negWidth"] > 0
            assert geo["phase-c"]["p"]["posWidth"] < 0.1
            assert geo["phase-b"]["p"]["text"] == "-1000.0000"
            assert [geo[p]["q"]["sign"] for p in ("phase-a", "phase-b", "phase-c")] == [
                "negative", "negative", "negative"]
            qratios = [_ratio(geo[p]["q"]["negWidth"], geo[p]["q"]["trackWidth"])
                       for p in ("phase-a", "phase-b", "phase-c")]
            assert abs(qratios[1] / qratios[0] - 2.0) < 0.05
            assert abs(qratios[2] / qratios[0] - 4.0) < 0.08

            # Unavailable, non-finite, invalid, and stale values.
            missing = copy.deepcopy(BASE_A)
            missing["sample"]["cycle_id"] = 4
            missing["sample"]["phase_a"]["p"] = None
            missing["sample"]["phase_b"]["irms"] = float("nan")
            _render(page, missing)
            geo = _geometry(page)
            assert geo["phase-a"]["p"]["hidden"] is True
            assert geo["phase-a"]["p"]["state"] == "na"
            assert geo["phase-a"]["p"]["text"] == "INVALID"
            assert geo["phase-b"]["irms"]["hidden"] is True

            invalid = copy.deepcopy(BASE_A)
            invalid["sample"]["cycle_id"] = 5
            invalid["quality"] = "INVALID"
            _render(page, invalid)
            geo = _geometry(page)
            assert all(geo[p][f]["hidden"] for p in geo for f in geo[p])
            assert page.locator(".phase-grid").get_attribute("data-bars-state") == "invalid"

            stale = copy.deepcopy(BASE_A)
            stale["sample"]["cycle_id"] = 6
            stale["quality"] = "STALE"
            _render(page, stale)
            geo = _geometry(page)
            assert page.locator(".phase-grid").get_attribute("data-bars-stale") == "true"
            assert geo["phase-a"]["p"]["text"] == "+1000.0000"
            fresh = copy.deepcopy(BASE_A)
            fresh["sample"]["cycle_id"] = 7
            _render(page, fresh)
            assert page.locator(".phase-grid").get_attribute("data-bars-stale") == "false"

            # Device switch to a device with different ranges, then a no-sample device.
            page.select_option("#device-selector", "dev-b")
            page.wait_for_function(
                "document.querySelector('#device-name')?.textContent === 'Device B' && "
                "document.querySelector('#phase-a [data-bar-field=p] strong').textContent === '-20000.0000'")
            page.wait_for_timeout(150)
            geo = _geometry(page)
            assert geo["phase-a"]["p"]["sign"] == "negative"
            assert geo["phase-a"]["vrms"]["text"] == "400.0000"
            page.select_option("#device-selector", "dev-c")
            page.wait_for_function(
                "document.querySelector('#device-name')?.textContent === 'Device C'")
            page.wait_for_timeout(250)
            geo = _geometry(page)
            assert all(geo[p][f]["hidden"] for p in geo for f in geo[p])
            assert all(geo[p][f]["text"] == "—" for p in geo for f in geo[p])
        finally:
            context.close()
            browser.close()


def test_browser_bars_theme_responsive_dom_stability_and_reduced_motion(bar_service):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch()
        context, page = _open(browser, bar_service, reduced_motion="reduce")
        try:
            colors = {}
            for theme in ("dark", "light", "instrument"):
                page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
                page.wait_for_timeout(40)
                colors[theme] = _geometry(page)["phase-a"]["p"]["posColor"]
            assert len(set(colors.values())) >= 2

            for width, height in ((1920, 1080), (1366, 900), (1024, 900),
                                  (768, 1024), (560, 900)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                overflow = page.evaluate(
                    "() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - "
                    "Math.max(document.documentElement.clientWidth, document.body.clientWidth)")
                assert overflow <= 1, width
            page.set_viewport_size({"width": 1366, "height": 900})

            before = page.evaluate("""() => ({
              meters: document.querySelectorAll('.cell-meter').length,
              parts: document.querySelectorAll('.cell-meter > span').length,
              rows: document.querySelectorAll('.measurement-row[data-bar-field]').length,
            })""")
            sequence = []
            for index in range(1, 121):
                item = copy.deepcopy(BASE_A)
                item["sample"]["cycle_id"] = 100 + index
                value = (index % 41) - 20
                item["sample"]["phase_a"]["p"] = value * 50.0
                item["sample"]["phase_b"]["p"] = -value * 30.0
                item["sample"]["phase_a"]["q"] = value * 12.5
                sequence.append(item)
            page.evaluate("""async sequence => {
              const m = await import('/static/js/measurements.js');
              for (const item of sequence) m.renderMeasurementPayload(item);
            }""", sequence)
            page.wait_for_timeout(100)
            after = page.evaluate("""() => ({
              meters: document.querySelectorAll('.cell-meter').length,
              parts: document.querySelectorAll('.cell-meter > span').length,
              rows: document.querySelectorAll('.measurement-row[data-bar-field]').length,
            })""")
            assert after == before

            jump = copy.deepcopy(BASE_A)
            jump["sample"]["cycle_id"] = 500
            jump["sample"]["phase_a"]["p"] = 5000.0
            _render(page, jump)
            geo = _geometry(page)
            assert _ratio(geo["phase-a"]["p"]["posWidth"],
                          geo["phase-a"]["p"]["trackWidth"]) > 0.45
        finally:
            context.close()
            browser.close()


def test_browser_electrical_semantics_hold_across_themes_and_all_views(bar_service):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch()
        context, page = _open(browser, bar_service, reduced_motion="reduce")
        try:
            mixed = copy.deepcopy(BASE_A)
            mixed["sample"]["cycle_id"] = 41
            mixed["sample"]["phase_a"].update({"p": 1000.0, "q": 200.0})
            mixed["sample"]["phase_b"].update({"p": -1000.0, "q": -300.0})
            mixed["sample"]["phase_c"].update({"p": 0.0, "q": 0.0})
            mixed["sample"]["total"].update({"p": 500.0, "q": 400.0})
            mixed["sample"]["phase_a"]["flow"] = "POSITIVE_FLOW"
            mixed["sample"]["phase_b"]["flow"] = "NEGATIVE_FLOW"
            mixed["sample"]["phase_c"]["flow"] = "ZERO_ACTIVE_POWER"
            _render(page, mixed)

            history_payloads = []
            for index in range(8):
                item = copy.deepcopy(mixed)
                item["sample"]["cycle_id"] = 200 + index
                item["sample"]["cycle_finished_utc"] = f"2026-12-14T10:00:{index:02d}+00:00"
                item["sample"]["cycle_started_utc"] = item["sample"]["cycle_finished_utc"]
                item["sample"]["phase_a"]["p"] = 1000.0 if index % 2 else -600.0
                item["sample"]["phase_b"]["p"] = -500.0 if index % 2 else 400.0
                item["sample"]["total"]["p"] = 500.0
                history_payloads.append(item)
            page.evaluate(
                """async samples => {
                  const hist = await import('/static/js/history.js');
                  const quad = await import('/static/js/quadrant.js');
                  for (const sample of samples) hist.appendHistoryPayload(sample);
                  hist.renderMeasurementHistory('dev-a');
                  quad.renderQuadrant(samples.at(-1).sample);
                }""",
                history_payloads,
            )
            page.wait_for_timeout(80)

            for theme in ("dark", "light", "instrument"):
                page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
                page.wait_for_timeout(50)
                snapshot = page.evaluate(r"""() => {
                  const root = getComputedStyle(document.documentElement);
                  const token = name => root.getPropertyValue(name).trim();
                  const normalize = value => {
                    const probe = document.createElement('span');
                    probe.style.color = value;
                    document.body.appendChild(probe);
                    const color = getComputedStyle(probe).color;
                    probe.remove();
                    return color;
                  };
                  const value = selector => document.querySelector(selector);
                  const color = selector => getComputedStyle(value(selector)).color;
                  const bg = selector => getComputedStyle(value(selector)).backgroundColor;
                  const stroke = selector => getComputedStyle(value(selector)).stroke;
                  const toRgb = name => normalize(token(name));
                  const series = phase => document.querySelector(`.history-series[data-phase="${phase}"]`);
                  return {
                    tokens: {
                      voltage: toRgb('--electrical-voltage'),
                      current: toRgb('--electrical-current'),
                      forward: toRgb('--electrical-active-forward'),
                      reverse: toRgb('--electrical-active-reverse'),
                      zero: toRgb('--electrical-active-zero'),
                      reactive: toRgb('--electrical-reactive'),
                      apparent: toRgb('--electrical-apparent'),
                      pf: toRgb('--electrical-pf'),
                      frequency: toRgb('--electrical-frequency'),
                      unavailable: toRgb('--electrical-unavailable'),
                      phaseA: toRgb('--phase-a'),
                      phaseB: toRgb('--phase-b'),
                      phaseC: toRgb('--phase-c'),
                      phaseT: toRgb('--phase-t'),
                    },
                    pPositive: color('#phase-a [data-field=p]'),
                    pNegative: color('#phase-b [data-field=p]'),
                    pZero: color('#phase-c [data-field=p]'),
                    qPositive: color('#phase-a [data-field=q]'),
                    qNegative: color('#phase-b [data-field=q]'),
                    qZero: color('#phase-c [data-field=q]'),
                    voltage: color('#phase-a [data-field=vrms]'),
                    current: color('#phase-a [data-field=irms]'),
                    apparent: color('#phase-a [data-field=s]'),
                    pf: color('#phase-a [data-field=pf]'),
                    frequency: color('#phase-a [data-field=frequency]'),
                    pBarPos: bg('#phase-a [data-bar-field=p] .meter-level.pos'),
                    pBarNeg: bg('#phase-b [data-bar-field=p] .meter-level.neg'),
                    qBarPos: bg('#phase-a [data-bar-field=q] .meter-level.pos'),
                    qBarNeg: bg('#phase-b [data-bar-field=q] .meter-level.neg'),
                    flowPositive: color('#phase-a [data-field=flow]'),
                    flowNegative: color('#phase-b [data-field=flow]'),
                    flowZero: color('#phase-c [data-field=flow]'),
                    headingA: color('#phase-a h2'),
                    headingB: color('#phase-b h2'),
                    headingC: color('#phase-c h2'),
                    headingTotal: color('#phase-total h2'),
                    directionPositive: bg('#power-direction-a'),
                    directionNegative: bg('#power-direction-b'),
                    directionNeutral: bg('#power-direction-c'),
                    seriesA: getComputedStyle(series('A')).color,
                    seriesB: getComputedStyle(series('B')).color,
                    seriesC: getComputedStyle(series('C')).color,
                    seriesT: getComputedStyle(series('T')).color,
                    markerA: series('A').firstElementChild.tagName,
                    markerB: series('B').firstElementChild.tagName,
                    markerC: series('C').firstElementChild.tagName,
                    markerT: series('T').firstElementChild.tagName,
                    vectorPhase: document.querySelector('.plot-vector-group').dataset.phase,
                    pSign: document.querySelector('.plot-vector-group').dataset.pSign,
                    qSign: document.querySelector('.plot-vector-group').dataset.qSign,
                    pStroke: stroke('.plot-p-component'),
                    qStroke: stroke('.plot-q-component'),
                    vectorStroke: stroke('.plot-resultant-vector'),
                    vectorColor: normalize(getComputedStyle(document.querySelector('.plot-vector-group')).getPropertyValue('--plot-phase-color').trim()),
                    detailP: color('.plot-details [data-plot-detail=p]'),
                    detailQ: color('.plot-details [data-plot-detail=q]'),
                    detailS: color('.plot-details [data-plot-detail=s]'),
                    detailResultant: color('.plot-details [data-plot-detail=resultant]'),
                    detailAngle: color('.plot-details [data-plot-detail=angle]'),
                    detailPf: color('.plot-details [data-plot-detail=pf]'),
                    detailQuadrant: color('.plot-details [data-plot-detail=quadrant]'),
                  };
                }""")
                t = snapshot["tokens"]
                assert snapshot["pPositive"] == t["forward"], theme
                assert snapshot["pNegative"] == t["reverse"], theme
                assert snapshot["pZero"] == t["zero"], theme
                assert snapshot["qPositive"] == t["reactive"], theme
                assert snapshot["qNegative"] == t["reactive"], theme
                assert snapshot["qPositive"] == snapshot["qNegative"], theme
                assert snapshot["voltage"] == t["voltage"], theme
                assert snapshot["current"] == t["current"], theme
                assert snapshot["apparent"] == t["apparent"], theme
                assert snapshot["pf"] == t["pf"], theme
                assert snapshot["frequency"] == t["frequency"], theme
                assert snapshot["pBarPos"] == t["forward"], theme
                assert snapshot["pBarNeg"] == t["reverse"], theme
                assert snapshot["qBarPos"] == t["reactive"], theme
                assert snapshot["qBarNeg"] == t["reactive"], theme
                assert snapshot["flowPositive"] == t["forward"], theme
                assert snapshot["flowNegative"] == t["reverse"], theme
                assert snapshot["flowZero"] == t["zero"], theme
                assert snapshot["headingA"] == t["phaseA"], theme
                assert snapshot["headingB"] == t["phaseB"], theme
                assert snapshot["headingC"] == t["phaseC"], theme
                assert snapshot["headingTotal"] == t["phaseT"], theme
                assert snapshot["directionPositive"] == t["forward"], theme
                assert snapshot["directionNegative"] == t["reverse"], theme
                assert snapshot["directionNeutral"] == t["zero"], theme
                assert snapshot["seriesA"] == t["phaseA"], theme
                assert snapshot["seriesB"] == t["phaseB"], theme
                assert snapshot["seriesC"] == t["phaseC"], theme
                assert snapshot["seriesT"] == t["phaseT"], theme
                assert snapshot["seriesT"] not in {t["forward"], t["reverse"]}, theme
                assert snapshot["markerA"] == "circle"
                assert snapshot["markerB"] == "rect"
                assert snapshot["markerC"] == "rect"
                assert snapshot["markerT"] == "circle"
                assert snapshot["vectorPhase"] == "T"
                assert snapshot["pSign"] == "positive"
                assert snapshot["pStroke"] == t["forward"], theme
                assert snapshot["qStroke"] == t["reactive"], theme
                assert snapshot["vectorColor"] == t["phaseT"], theme
                assert snapshot["vectorStroke"] == t["phaseT"], theme
                assert snapshot["detailP"] == t["forward"], theme
                assert snapshot["detailQ"] == t["reactive"], theme
                assert snapshot["detailS"] == t["apparent"], theme
                assert snapshot["detailResultant"] == t["apparent"], theme
                assert snapshot["detailAngle"] == t["apparent"], theme
                assert snapshot["detailPf"] == t["pf"], theme
                assert snapshot["detailQuadrant"] == t["apparent"], theme

            page.click('#pq-legend [data-phase="B"]')
            page.wait_for_timeout(40)
            negative_vector = page.evaluate(
                "() => ({sign: document.querySelector('.plot-vector-group').dataset.pSign,"
                " p: getComputedStyle(document.querySelector('.plot-p-component')).stroke,"
                " q: getComputedStyle(document.querySelector('.plot-q-component')).stroke,"
                " detailP: getComputedStyle(document.querySelector('.plot-details [data-plot-detail=p]')).color,"
                " detailQ: getComputedStyle(document.querySelector('.plot-details [data-plot-detail=q]')).color})")
            assert negative_vector["sign"] == "negative"
            assert negative_vector["p"] == snapshot["tokens"]["reverse"]
            assert negative_vector["q"] == snapshot["tokens"]["reactive"]
            assert negative_vector["detailP"] == snapshot["tokens"]["reverse"]
            assert negative_vector["detailQ"] == snapshot["tokens"]["reactive"]

            missing = copy.deepcopy(mixed)
            missing["sample"]["cycle_id"] = 42
            missing["sample"]["phase_a"]["p"] = None
            _render(page, missing)
            missing_state = page.evaluate("""() => {
              const node = document.querySelector('#phase-a [data-field=p]');
              return {text: node.textContent, state: node.dataset.measurementState,
                      color: getComputedStyle(node).color};
            }""")
            assert missing_state["text"] == "INVALID"
            assert missing_state["state"] == "unavailable"
            assert missing_state["color"] == snapshot["tokens"]["unavailable"]

            stale = copy.deepcopy(mixed)
            stale["sample"]["cycle_id"] = 43
            stale["quality"] = "STALE"
            _render(page, stale)
            stale_state = page.evaluate("""() => {
              const node = document.querySelector('#phase-a [data-field=p]');
              const grid = document.querySelector('.phase-grid');
              return {text: node.textContent, stale: grid.dataset.barsStale,
                      color: getComputedStyle(node).color};
            }""")
            assert stale_state["text"] == "+1000.0000"
            assert stale_state["stale"] == "true"
            assert stale_state["color"] == snapshot["tokens"]["unavailable"]

            invalid = copy.deepcopy(mixed)
            invalid["sample"]["cycle_id"] = 44
            invalid["quality"] = "INVALID"
            _render(page, invalid)
            invalid_state = page.evaluate("""() => {
              const node = document.querySelector('#phase-a [data-field=p]');
              const grid = document.querySelector('.phase-grid');
              return {state: grid.dataset.barsState, color: getComputedStyle(node).color};
            }""")
            assert invalid_state["state"] == "invalid"
            assert invalid_state["color"] == snapshot["tokens"]["unavailable"]

            for theme in ("dark", "light", "instrument"):
                page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
                page.set_viewport_size({"width": 560, "height": 900})
                page.wait_for_timeout(60)
                overflow = page.evaluate(
                    "() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - "
                    "Math.max(document.documentElement.clientWidth, document.body.clientWidth)")
                assert overflow <= 1, theme
            page.set_viewport_size({"width": 1366, "height": 900})
            start_theme = page.evaluate("() => document.documentElement.dataset.theme")
            page.click("#theme-toggle")
            page.wait_for_timeout(40)
            next_theme = page.evaluate("() => document.documentElement.dataset.theme")
            assert next_theme != start_theme
        finally:
            context.close()
            browser.close()


def test_browser_sample_inspector_keeps_values_and_units_single_line(bar_service):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch()
        context, page = _open(browser, bar_service, reduced_motion="reduce")
        try:
            detailed = copy.deepcopy(BASE_A)
            detailed["sample"]["cycle_id"] = 70
            detailed["sample"]["cycle_finished_utc"] = "2026-12-14T10:05:00+00:00"
            detailed["sample"]["cycle_started_utc"] = detailed["sample"]["cycle_finished_utc"]
            detailed["sample"]["phase_a"].update({
                "vrms": 230.123456,
                "irms": 12.345678,
                "p": -123456.789012,
                "q": 12345.678901,
                "s": 123456.789012,
                "pf": -0.987654,
                "frequency": 49.987654,
            })
            _render(page, detailed)
            page.evaluate(
                """async sample => {
                  const hist = await import('/static/js/history.js');
                  hist.appendHistoryPayload(sample);
                  hist.renderMeasurementHistory('dev-a');
                }""",
                detailed,
            )
            page.wait_for_timeout(80)
            box = page.locator("#history-active-plot").bounding_box()
            page.mouse.click(box["x"] + box["width"] * 0.92, box["y"] + box["height"] * 0.5)
            page.wait_for_timeout(80)
            assert page.locator("#history-inspector-cycle").text_content() == "70"
            values = page.evaluate(
                """() => [...document.querySelectorAll(
                  '[data-history-inspector-phase="A"] [data-history-field]'
                )].map(node => [node.dataset.historyField, node.textContent])"""
            )
            assert values == [
                ["vrms", "230.1235 V"],
                ["irms", "12.3457 A"],
                ["p", "-123456.7890 W"],
                ["q", "12345.6789 var"],
                ["s", "123456.7890 VA"],
                ["pf", "-0.9877"],
                ["frequency", "49.9877 Hz"],
            ]
            for theme in ("dark", "light", "instrument"):
                page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
                for width, height in ((1920, 1080), (1366, 900), (1024, 900),
                                      (768, 1024), (560, 900), (420, 900), (320, 900)):
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(60)
                    layout = page.evaluate(
                        """() => {
                          const cells = [...document.querySelectorAll(
                            '.history-inspector-values dd'
                          )];
                          const cards = [...document.querySelectorAll(
                            '.history-inspector-phase-card'
                          )];
                          return {
                            overflow: Math.max(
                              document.documentElement.scrollWidth,
                              document.body.scrollWidth
                            ) - Math.max(
                              document.documentElement.clientWidth,
                              document.body.clientWidth
                            ),
                            whiteSpace: [...new Set(
                              cells.map(cell => getComputedStyle(cell).whiteSpace)
                            )],
                            cardOverflow: cards.map(
                              card => card.scrollWidth - card.clientWidth
                            ),
                            newlines: cells.filter(cell => cell.textContent.includes('\\n')).length,
                          };
                        }"""
                    )
                    assert layout["overflow"] <= 1, (theme, width, layout)
                    assert layout["whiteSpace"] == ["nowrap"], (theme, width, layout)
                    assert all(overflow <= 1 for overflow in layout["cardOverflow"]), (theme, width, layout)
                    assert layout["newlines"] == 0, (theme, width, layout)
        finally:
            context.close()
            browser.close()
