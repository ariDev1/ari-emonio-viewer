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
