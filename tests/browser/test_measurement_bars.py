from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess


def _run_bars_module(expression: str) -> object:
    source = Path("frontend/js/measurement-bars.js").read_text(encoding="utf-8")
    encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
    program = f"""
const moduleUrl = 'data:text/javascript;base64,{encoded}';
const mod = await import(moduleUrl);
const result = await ({expression});
console.log(JSON.stringify(result));
"""
    completed = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_measurement_bar_fields_cover_only_primary_quantities() -> None:
    result = _run_bars_module("mod.BAR_FIELDS")
    assert result == ["vrms", "irms", "p", "q", "s", "pf"]
    source = Path("frontend/js/measurements.js").read_text(encoding="utf-8")
    assert 'const BAR_FIELDS = new Set(["vrms", "irms", "p", "q", "s", "pf"]);' in source
    for state_field in ("frequency", "energy"):
        assert state_field not in "".join(result)
    assert 'row.dataset.barField = field;' in source
    assert "measurementBars?.update(payload);" in source
    assert "measurementBars?.updateBackendStatus(device);" in source


def test_measurement_bar_reference_configuration_is_explicit() -> None:
    result = _run_bars_module("mod.BAR_FIELD_CONFIG")
    assert result["vrms"]["minScale"] == 250
    assert result["vrms"]["signed"] is False
    assert result["irms"]["minScale"] == 0.25
    assert result["irms"]["signed"] is False
    assert result["p"]["minScale"] == 50
    assert result["p"]["signed"] is True
    assert result["q"]["minScale"] == 50
    assert result["q"]["signed"] is True
    assert result["s"]["minScale"] == 50
    assert result["s"]["signed"] is False
    assert result["pf"]["fixedScale"] == 1
    assert result["pf"]["signed"] is True


def test_measurement_bar_transition_timing_matches_sofar_reference() -> None:
    result = _run_bars_module("mod.DEFAULTS")
    assert result == {
        "attackMs": 120,
        "decayMs": 1200,
        "trailMs": 2500,
        "peakHoldMs": 3000,
        "scaleDelayMs": 10000,
        "scaleHysteresis": 0.55,
        "settledEpsilon": 0.0005,
    }


def test_phase_bars_share_one_scale_and_total_scale_is_independent() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = (pValue, qValue, totalP) => [
        {group: 'phase.p', phase: 'A', value: pValue, signed: true, minScale: 50, unit: 'W'},
        {group: 'phase.p', phase: 'B', value: qValue, signed: true, minScale: 50, unit: 'W'},
        {group: 'phase.p', phase: 'C', value: totalP, signed: true, minScale: 50, unit: 'W'},
        {group: 'total.p', phase: 'TOTAL', value: 500, signed: true, minScale: 50, unit: 'W'},
      ];
      const views = p.update('d', entries(5, 10, 20), 0);
      const phaseScale = p.scaleFor('phase.p');
      const totalScale = p.scaleFor('total.p');
      return {
        phaseScale,
        totalScale,
        a: views.get('d|phase.p|A'),
        b: views.get('d|phase.p|B'),
        c: views.get('d|phase.p|C'),
        total: views.get('d|total.p|TOTAL'),
      };
    })()''')
    assert result["phaseScale"] == 50
    assert result["totalScale"] == 500
    assert result["a"]["pctPos"] == 5
    assert result["b"]["pctPos"] == 10
    assert result["c"]["pctPos"] == 20
    assert result["total"]["pctPos"] == 50
    assert result["b"]["pctPos"] == 2 * result["a"]["pctPos"]
    assert result["c"]["pctPos"] == 4 * result["a"]["pctPos"]


def test_total_scale_never_seeds_phase_scale_and_phase_scale_never_seeds_total() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entry = (group, phase, value) => ({
        group, phase, value, signed: true, minScale: 50, unit: 'W'});
      p.update('d', [
        entry('phase.p', 'A', 20), entry('phase.p', 'B', 20),
        entry('phase.p', 'C', 20), entry('total.p', 'TOTAL', 5000),
      ], 0);
      const first = {phase: p.scaleFor('phase.p'), total: p.scaleFor('total.p')};
      p.update('d', [
        entry('phase.p', 'A', 20), entry('phase.p', 'B', 20),
        entry('phase.p', 'C', 20), entry('total.p', 'TOTAL', 5000),
      ], 1000);
      return {first, second: {phase: p.scaleFor('phase.p'), total: p.scaleFor('total.p')}};
    })()''')
    assert result["first"] == {"phase": 50, "total": 5000}
    assert result["second"] == result["first"]


def test_signed_power_and_reactive_power_keep_sign_and_side() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = (pValue, qValue) => [
        {group: 'phase.p', phase: 'A', value: pValue, signed: true, minScale: 50, unit: 'W'},
        {group: 'phase.q', phase: 'A', value: qValue, signed: true, minScale: 50, unit: 'var'},
      ];
      const views = p.update('d', entries(100, -100), 0);
      const pView = views.get('d|phase.p|A');
      const qView = views.get('d|phase.q|A');
      const opposite = p.update('d', entries(-100, 100), 1000);
      return {
        p: {value: pView.value, pos: pView.pctPos, neg: pView.pctNeg, instant: pView.instPct},
        q: {value: qView.value, pos: qView.pctPos, neg: qView.pctNeg},
        pOpposite: opposite.get('d|phase.p|A').value,
        qOpposite: opposite.get('d|phase.q|A').value,
      };
    })()''')
    assert result["p"]["value"] == 100
    assert result["p"]["pos"] == 50
    assert result["p"]["neg"] == 0
    assert result["p"]["instant"] == 50
    assert result["q"]["value"] == -100
    assert result["q"]["pos"] == 0
    assert result["q"]["neg"] == 50
    assert result["pOpposite"] == -100
    assert result["qOpposite"] == 100


def test_zero_value_is_valid_and_unavailable_value_is_not_zero() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = value => [
        {group: 'phase.p', phase: 'A', value, signed: true, minScale: 50, unit: 'W'}];
      const zero = p.update('d', entries(0), 0).get('d|phase.p|A');
      const unavailable = p.update('d', entries(null), 1000).get('d|phase.p|A');
      const nan = p.update('d', entries(Number.NaN), 2000).get('d|phase.p|A');
      const infinite = p.update('d', entries(Number.POSITIVE_INFINITY), 3000).get('d|phase.p|A');
      return {
        zero: {valid: zero.valid, unavailable: zero.unavailable, value: zero.value,
               pctPos: zero.pctPos, pctNeg: zero.pctNeg},
        unavailable: {valid: unavailable.valid, unavailable: unavailable.unavailable,
                      value: unavailable.value, displayPos: unavailable.displayPos,
                      displayNeg: unavailable.displayNeg, peakPos: unavailable.peakPos},
        nan: {valid: nan.valid, pctPos: nan.pctPos},
        infinite: {valid: infinite.valid, pctPos: infinite.pctPos},
      };
    })()''')
    assert result["zero"] == {
        "valid": True, "unavailable": False, "value": 0, "pctPos": 0, "pctNeg": 0}
    assert result["unavailable"] == {
        "valid": False, "unavailable": True, "value": 0,
        "displayPos": 0, "displayNeg": 0, "peakPos": 0}
    assert result["nan"] == {"valid": False, "pctPos": 0}
    assert result["infinite"] == {"valid": False, "pctPos": 0}


def test_non_finite_helpers_reject_non_finite_payload_values() -> None:
    result = _run_bars_module(r'''({
      zero: mod.finiteBarValue(0),
      negative: mod.finiteBarValue(-12.5),
      missing: mod.finiteBarValue(null),
      undefinedValue: mod.finiteBarValue(undefined),
      text: mod.finiteBarValue("12.5"),
      nan: mod.finiteBarValue(Number.NaN),
      infinite: mod.finiteBarValue(Number.POSITIVE_INFINITY),
    })''')
    assert result == {
        "zero": 0, "negative": -12.5, "missing": None, "undefinedValue": None,
        "text": None, "nan": None, "infinite": None,
    }


def test_power_factor_uses_fixed_range_and_clamps_out_of_range_values() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entry = (value) => [{
        group: 'phase.pf', phase: 'A', value, signed: true, minScale: 1,
        pf: true, fixedScale: 1, unit: ''}];
      const normal = p.update('d', entry(0.5), 0);
      const negativePersistence = new mod.AcPersistence();
      const negative = negativePersistence.update('d', entry(-0.5), 0);
      const overPersistence = new mod.AcPersistence();
      const over = overPersistence.update('d', entry(1.4), 0);
      return {
        normalScale: p.scaleFor('phase.pf'),
        negativeScale: negativePersistence.scaleFor('phase.pf'),
        overScale: overPersistence.scaleFor('phase.pf'),
        normal: normal.get('d|phase.pf|A'),
        negative: negative.get('d|phase.pf|A'),
        over: over.get('d|phase.pf|A'),
      };
    })()''')
    assert result["normalScale"] == 1
    assert result["negativeScale"] == 1
    assert result["overScale"] == 1
    assert result["normal"]["value"] == 0.5
    assert result["normal"]["pctPos"] == 25
    assert result["normal"]["overRange"] is False
    assert result["negative"]["value"] == -0.5
    assert result["negative"]["pctNeg"] == 25
    assert result["over"]["scale"] == 1
    assert result["over"]["overRange"] is True
    assert result["over"]["pctPos"] == 50
    assert result["over"]["instPct"] == 50


def test_scale_expands_immediately_and_shrinks_with_hysteresis() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const amps = value => [{group: 'phase.irms', phase: 'A', value,
        signed: false, minScale: 0.25, unit: 'A'}];
      p.update('d', amps(1), 0);
      const first = p.scaleFor('phase.irms');
      p.update('d', amps(10), 1000);
      const expanded = p.scaleFor('phase.irms');
      p.update('d', amps(0.1), 2000);
      const beforeDelay = p.scaleFor('phase.irms');
      p.update('d', amps(0.1), 12001);
      const afterDelay = p.scaleFor('phase.irms');
      return {first, expanded, beforeDelay, afterDelay};
    })()''')
    assert result["first"] == 1
    assert result["expanded"] == 10
    assert result["beforeDelay"] == 10
    assert result["afterDelay"] < 10
    assert result["afterDelay"] >= 0.25


def test_signed_persistence_attack_decay_peak_and_settle_are_bounded() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = value => [{group: 'g', phase: 'A', value,
        signed: false, minScale: 50, unit: 'W'}];
      p.update('d', entries(0), 0);
      p.update('d', entries(1000), 10);
      p.step(10); p.step(70);
      const attack = p.views().get('d|g|A').displayPos;
      p.step(2000);
      const atTarget = p.views().get('d|g|A').displayPos;
      p.update('d', entries(0), 2000);
      p.step(2010); p.step(2060);
      const slowDecay = p.views().get('d|g|A').displayPos;
      const trail = p.views().get('d|g|A').trailPos;
      p.step(12000);
      const decayed = p.views().get('d|g|A').displayPos;
      const peak = new mod.AcPersistence();
      peak.update('d', entries(1000), 0);
      peak.update('d', entries(0), 1000);
      peak.step(2000);
      const held = peak.views().get('d|g|A').peakPos;
      peak.step(4500);
      const expiring = peak.views().get('d|g|A').peakPos;
      peak.step(9000);
      const expired = peak.views().get('d|g|A').peakPos;
      return {attack, atTarget, slowDecay, trail, decayed, held, expiring, expired};
    })()''')
    assert 300 < result["attack"] < 480
    assert result["atTarget"] > 990
    assert result["slowDecay"] > 900
    assert result["trail"] > result["slowDecay"]
    assert result["decayed"] < 5
    assert result["held"] == 1000
    assert 0 < result["expiring"] < 1000
    assert result["expired"] < 10


def test_stale_state_freezes_and_resumes_without_old_animation_state() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = value => [{group: 'g', phase: 'A', value,
        signed: false, minScale: 50, unit: 'W'}];
      p.update('d', entries(100), 0);
      p.markStale(1000);
      const frozen = p.update('d', entries(200), 2000).get('d|g|A').displayPos;
      p.markValid(2000);
      const shortGap = p.update('d', entries(200), 2000).get('d|g|A').value;
      p.markStale(3000);
      const longGap = p.markValid(9000);
      const resumed = p.update('d', entries(300), 9000).get('d|g|A').displayPos;
      return {frozen, shortGap, longGap, resumed};
    })()''')
    assert result["frozen"] == 100
    assert result["shortGap"] == 200
    assert result["longGap"] is True
    assert result["resumed"] == 300


def test_device_switch_resets_animation_and_scale_state() -> None:
    result = _run_bars_module(r'''(() => {
      const p = new mod.AcPersistence();
      const entries = (group, value, minScale) => [{group, phase: 'A', value,
        signed: true, minScale, unit: 'W'}];
      p.update('device-a', entries('phase.p', 100, 50), 0);
      const before = {scale: p.scaleFor('phase.p'), value: p.views().get('device-a|phase.p|A').value};
      const views = p.update('device-b', entries('phase.p', 10, 50), 1000);
      return {
        before,
        device: p.deviceId,
        after: {scale: p.scaleFor('phase.p'), value: views.get('device-b|phase.p|A').value,
                display: views.get('device-b|phase.p|A').displayPos},
        oldStatePresent: views.has('device-a|phase.p|A'),
      };
    })()''')
    assert result["before"] == {"scale": 100, "value": 100}
    assert result["device"] == "device-b"
    assert result["after"] == {"scale": 50, "value": 10, "display": 10}
    assert result["oldStatePresent"] is False


def test_measurement_state_classification_follows_existing_quality_and_state() -> None:
    result = _run_bars_module(r'''(() => {
      const check = values => mod.classifyMeasurementState(values);
      return {
        valid: check({quality: 'VALID', state: 'ONLINE', acquisition_state: 'RUNNING'}),
        degraded: check({quality: 'DEGRADED', state: 'DEGRADED', acquisition_state: 'RUNNING'}),
        staleQuality: check({quality: 'STALE', state: 'ONLINE', acquisition_state: 'RUNNING'}),
        staleState: check({quality: 'VALID', state: 'STALE', acquisition_state: 'RUNNING'}),
        offline: check({quality: 'VALID', state: 'OFFLINE', acquisition_state: 'RUNNING'}),
        disconnected: check({quality: 'VALID', state: 'ONLINE', acquisition_state: 'DISCONNECTED'}),
        connecting: check({quality: 'VALID', state: 'ONLINE', acquisition_state: 'CONNECTING'}),
        invalidQuality: check({quality: 'INVALID', state: 'ONLINE', acquisition_state: 'RUNNING'}),
        missing: check(null),
      };
    })()''')
    assert result == {
        "valid": "live", "degraded": "live", "staleQuality": "stale",
        "staleState": "stale", "offline": "stale", "disconnected": "stale",
        "connecting": "stale", "invalidQuality": "invalid", "missing": "na",
    }


def test_scale_transparency_titles_name_scope_basis_and_clamping() -> None:
    result = _run_bars_module(r'''(() => {
      const p = mod.BAR_FIELD_CONFIG.p;
      const pf = mod.BAR_FIELD_CONFIG.pf;
      return {
        phase: mod.barScaleTitle(p, {phase: 'A', scale: 250, overRange: false}),
        total: mod.barScaleTitle(p, {phase: 'TOTAL', scale: 2500, overRange: false}),
        pf: mod.barScaleTitle(pf, {phase: 'A', scale: 1, overRange: true}),
        scaleText: [mod.formatBarScale(250), mod.formatBarScale(0.25),
                    mod.formatBarScale(2000), mod.formatBarScale(2.5)],
      };
    })()''')
    assert result["phase"] == (
        "; graphical bar scale ±250 W · shared A/B/C · dynamic reference")
    assert result["total"] == (
        "; graphical bar scale ±2500 W · TOTAL reference · dynamic reference")
    assert result["pf"] == (
        "; graphical bar scale ±1.00 · shared A/B/C · fixed reference"
        " · above reference (bar clamped)")
    assert result["scaleText"] == ["250", "0.25", "2000", "2.5"]


def test_measurement_bar_css_preserves_density_colors_and_states() -> None:
    css = Path("frontend/css/phase-panels.css").read_text(encoding="utf-8")
    for token in (
        ".measurement-row.metered",
        ".cell-meter",
        ".meter-track",
        ".meter-level",
        ".meter-trail",
        ".meter-peak",
        ".meter-instant",
        ".measurement-row[data-meter=\"signed\"]",
        ".measurement-row[data-meter=\"unsigned\"]",
        ".measurement-row[data-meter-state=\"na\"] .cell-meter",
        ".phase-grid[data-bars-state=\"invalid\"] .cell-meter",
        ".phase-grid[data-bars-stale=\"true\"] .cell-meter",
        "background: var(--electrical-voltage);",
        "background: var(--electrical-current);",
        "background: var(--electrical-apparent);",
        "background: var(--electrical-pf);",
        "background: var(--electrical-active-forward);",
        "background: var(--electrical-active-reverse);",
        "background: var(--electrical-active-zero);",
        "background: var(--electrical-reactive);",
    ):
        assert token in css
    assert "transition:" not in css
    assert "gradient" not in css
    # Reactive power never uses the active-power red/green direction pair.
    reactive_block = css[css.index('[data-quantity="reactive"]'):]
    assert "var(--electrical-active-forward)" not in reactive_block
    assert "var(--electrical-active-reverse)" not in reactive_block
    assert "var(--electrical-reactive)" in reactive_block


def test_measurement_bar_module_never_acquires_measurements_or_adds_timers() -> None:
    source = Path("frontend/js/measurement-bars.js").read_text(encoding="utf-8")
    for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "setInterval",
                      "setTimeout", "sendBeacon", "navigator"):
        assert forbidden not in source
    assert "requestAnimationFrame" in source
    assert "prefers-reduced-motion: reduce" in source
    assert "visibilitychange" in source
    assert "setAttribute(\"aria-hidden\", \"true\")" in source


def test_app_wires_measurement_bars_without_new_polling_or_device_requests() -> None:
    app = Path("frontend/js/app.js").read_text(encoding="utf-8")
    app_source = app
    assert 'import { initializeMeasurementBars } from "./measurement-bars.js";' in app_source
    assert "measurementBars = initializeMeasurementBars();" in app_source
    assert "initializeMeasurementPanels(measurementBars);" in app_source
    assert "measurementBars?.reset();" in app_source
    assert "measurementBars?.clearReadout();" in app_source
    assert "setInterval(" in app_source  # existing status polling only
    bars_related = app_source[app_source.index("measurementBars?.reset"):]
    assert "fetch(" not in bars_related[:500]
