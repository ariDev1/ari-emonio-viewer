from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BASE_CSS = ROOT / "frontend" / "css" / "base.css"


def _run_js_module(relative_path: str, expression: str) -> object:
    source = (ROOT / relative_path).read_text(encoding="utf-8")
    encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
    program = f"""
const moduleUrl = 'data:text/javascript;base64,{encoded}';
const mod = await import(moduleUrl);
const result = {expression};
console.log(JSON.stringify(result));
"""
    completed = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def _theme_tokens() -> dict[str, dict[str, str]]:
    css = BASE_CSS.read_text(encoding="utf-8")
    dark = css[css.index(":root {"):css.index(':root[data-theme="light"]')]
    light = css[css.index(':root[data-theme="light"]'):css.index(':root[data-theme="instrument"]')]
    instrument = css[css.index(':root[data-theme="instrument"]'):]
    result = {}
    for name, block in (("dark", dark), ("light", light), ("instrument", instrument)):
        raw = dict(re.findall(r"--([a-z0-9-]+)\s*:\s*([^;]+);", block))
        tokens = {key: value.strip() for key, value in raw.items()}
        for _ in range(4):
            for key, value in list(tokens.items()):
                match = re.fullmatch(r"var\(--([a-z0-9-]+)\)", value)
                if match and match.group(1) in tokens:
                    tokens[key] = tokens[match.group(1)]
        result[name] = tokens
    return result


def test_electrical_tokens_are_defined_in_all_three_themes() -> None:
    required = (
        "electrical-voltage",
        "electrical-current",
        "electrical-active-forward",
        "electrical-active-reverse",
        "electrical-active-zero",
        "electrical-reactive",
        "electrical-apparent",
        "electrical-pf",
        "electrical-frequency",
        "electrical-unavailable",
        "phase-a",
        "phase-b",
        "phase-c",
        "phase-t",
        "plot-p",
        "plot-q",
        "plot-angle",
    )
    for theme, tokens in _theme_tokens().items():
        for token in required:
            assert token in tokens, (theme, token)


def test_theme_palettes_preserve_semantic_distinction_and_no_phase_direction_conflict() -> None:
    for theme, tokens in _theme_tokens().items():
        forward = tokens["electrical-active-forward"]
        reverse = tokens["electrical-active-reverse"]
        reactive = tokens["electrical-reactive"]
        voltage = tokens["electrical-voltage"]
        current = tokens["electrical-current"]
        assert len({forward, reverse, reactive, voltage, current}) == 5, theme
        assert tokens["plot-p"] == forward, theme
        assert tokens["plot-q"] == reactive, theme
        assert tokens["plot-angle"] == tokens["electrical-apparent"], theme
        for phase in ("phase-a", "phase-b", "phase-c", "phase-t"):
            assert tokens[phase] not in {forward, reverse}, (theme, phase)
        assert tokens["phase-t"] != tokens["phase-b"]
        assert tokens["electrical-apparent"] == tokens["electrical-pf"]
        assert tokens["electrical-pf"] == tokens["electrical-frequency"]


def test_active_zero_sign_and_rounded_zero_are_classified_from_raw_value() -> None:
    result = _run_js_module(
        "frontend/js/measurements.js",
        """["p", "q"].map(field => [
          mod.measurementValueState(field, 1.25),
          mod.measurementValueState(field, -1.25),
          mod.measurementValueState(field, 0),
          mod.measurementValueState(field, 1e-9),
          mod.measurementValueState(field, -1e-9),
          mod.measurementValueState(field, null),
          mod.measurementValueState(field, Number.NaN),
          mod.measurementValueState(field, Number.POSITIVE_INFINITY),
        ])""",
    )
    expected = ["positive", "negative", "zero", "positive", "negative", "unavailable", "unavailable", "unavailable"]
    assert result == [expected, expected]
    assert _run_js_module(
        "frontend/js/measurements.js",
        "[mod.powerDirectionState(1e-9), mod.powerDirectionState(-1e-9), mod.powerDirectionState(0), mod.powerDirectionState(null)]",
    ) == ["positive", "negative", "neutral", "neutral"]


def test_flow_presentation_maps_canonical_flow_without_rewriting_values() -> None:
    result = _run_js_module(
        "frontend/js/measurements.js",
        "['POSITIVE_FLOW', 'NEGATIVE_FLOW', 'ZERO_ACTIVE_POWER', 'UNKNOWN', null].map(mod.flowPresentationState)",
    )
    assert result == ["positive", "negative", "zero", "neutral", "unavailable"]


def test_history_value_state_and_inspector_precision_preserve_rounded_zero_semantics() -> None:
    result = _run_js_module(
        "frontend/js/history.js",
        """[
          mod.historyValueState(0.000012345),
          mod.historyValueState(-0.000012345),
          mod.historyValueState(0),
          mod.historyValueState(null),
          mod.formatHistoryInspectorValue(0.000012345),
          mod.formatHistoryInspectorValue(-0.000012345),
          mod.formatHistoryInspectorValue(null),
          mod.formatHistoryInspectorFieldValue("vrms", 230.123456),
          mod.formatHistoryInspectorFieldValue("p", -123.456789012),
          mod.formatHistoryInspectorFieldValue("q", 0.000012345),
          mod.formatHistoryInspectorFieldValue("pf", 0.95),
          mod.formatHistoryInspectorFieldValue("frequency", 49.98765),
          mod.formatHistoryInspectorFieldValue("p", null),
          mod.formatCanonicalHistoryValue(0.000012345),
        ]""",
    )
    assert result == [
        "positive", "negative", "zero", "unavailable",
        "0.0000", "-0.0000", "—",
        "230.1235 V", "-123.4568 W", "0.0000 var", "0.9500", "49.9877 Hz", "—",
        "0.000012345",
    ]


def test_quadrant_power_sign_state_and_semantic_attributes() -> None:
    result = _run_js_module(
        "frontend/js/quadrant.js",
        "[mod.powerSignState(1), mod.powerSignState(-1), mod.powerSignState(0), mod.powerSignState(Number.NaN)]",
    )
    assert result == ["positive", "negative", "zero", "neutral"]
    source = (ROOT / "frontend/js/quadrant.js").read_text(encoding="utf-8")
    assert 'group.dataset.pSign = powerSignState(details.p);' in source
    assert 'group.dataset.qSign = powerSignState(details.q);' in source


def test_phase_panel_css_encodes_quantity_and_direction_without_reactive_red_green() -> None:
    css = (ROOT / "frontend/css/phase-panels.css").read_text(encoding="utf-8")
    for token in (
        '--electrical-voltage',
        '--electrical-current',
        '--electrical-active-forward',
        '--electrical-active-reverse',
        '--electrical-active-zero',
        '--electrical-reactive',
        '--electrical-apparent',
        '--electrical-pf',
        '--electrical-frequency',
        '--electrical-unavailable',
        'data-measurement-state="unavailable"',
        'data-power-flow="positive"',
        'data-power-flow="negative"',
        'data-power-flow="zero"',
        'data-bars-state="invalid"',
        'data-bars-stale="true"',
    ):
        assert token in css, token
    reactive_start = css.index('[data-quantity="reactive"]')
    reactive_css = css[reactive_start:]
    assert "var(--electrical-reactive)" in reactive_css
    assert "var(--electrical-active-forward)" not in reactive_css
    assert "var(--electrical-active-reverse)" not in reactive_css
    assert "var(--good)" not in reactive_css
    assert "var(--warning)" not in reactive_css


def test_quadrant_css_uses_p_sign_and_amber_q_semantics() -> None:
    css = (ROOT / "frontend/css/quadrant.css").read_text(encoding="utf-8")
    assert '.plot-vector-group[data-p-sign="positive"] { --plot-p-color: var(--electrical-active-forward); }' in css
    assert '.plot-vector-group[data-p-sign="negative"] { --plot-p-color: var(--electrical-active-reverse); }' in css
    assert '--plot-q-color: var(--electrical-reactive);' in css
    assert 'stroke: var(--plot-p-color);' in css
    assert 'stroke: var(--plot-q-color);' in css
    vector_group = css[css.index(".plot-vector-group {"):css.index(".plot-vector {")]
    assert "var(--good)" not in vector_group
    assert "var(--danger)" not in vector_group
    assert "var(--warning)" not in vector_group


def test_quadrant_numerical_summary_uses_quantity_and_direction_colors() -> None:
    css = (ROOT / "frontend/css/quadrant.css").read_text(encoding="utf-8")
    source = (ROOT / "frontend/js/quadrant.js").read_text(encoding="utf-8")
    for token in (
        'data-plot-detail="p"][data-value-state="positive"] { color: var(--electrical-active-forward); }',
        'data-plot-detail="p"][data-value-state="negative"] { color: var(--electrical-active-reverse); }',
        'data-plot-detail="q"] { color: var(--electrical-reactive); }',
        'data-plot-detail="s"',
        'data-plot-detail="resultant"',
        'data-plot-detail="pf"] { color: var(--electrical-pf); }',
        'data-value-state="unavailable"] { color: var(--electrical-unavailable); }',
    ):
        assert token in css, token
    assert 'value.dataset.plotDetail = row.key ?? "";' in source
    assert 'value.dataset.valueState = detailValueState(row);' in source
    assert 'if (row.key === "p") return powerSignState(row.value);' in source
    assert 'if (row.key === "q") return "reactive";' in source


def test_sample_inspector_keeps_values_and_units_on_one_line() -> None:
    css = (ROOT / "frontend/css/history.css").read_text(encoding="utf-8")
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    assert "grid-template-columns: repeat(auto-fit, minmax(min(100%, 118px), 1fr));" in css
    assert "white-space: nowrap;" in css
    assert "overflow-wrap: normal;" in css
    assert "word-break: normal;" in css
    assert "grid-template-columns: max-content minmax(max-content, 1fr);" in css
    assert "@media (max-width: 420px)" in css
    assert '<dt>U</dt><dd data-history-field="vrms">—</dd>' in html
    assert '<dt>P</dt><dd data-history-field="p">—</dd>' in html
    assert "<dt>U / V</dt>" not in html


def test_history_series_identifies_phase_with_shape_and_total_with_neutral_color() -> None:
    source = (ROOT / "frontend/js/history.js").read_text(encoding="utf-8")
    css = (ROOT / "frontend/css/history.css").read_text(encoding="utf-8")
    assert 'if (phaseLabel === "B") return "square";' in source
    assert 'if (phaseLabel === "C") return "diamond";' in source
    assert 'node.setAttribute("data-marker", markerName);' in source
    assert 'data-history-inspector-phase="A"] h4 { color: var(--phase-a); }' in css
    assert 'data-history-inspector-phase="B"] h4 { color: var(--phase-b); }' in css
    assert 'data-history-inspector-phase="C"] h4 { color: var(--phase-c); }' in css
    assert 'data-history-inspector-phase="TOTAL"] h4 { color: var(--phase-t); }' in css
    for field, token in (
        ("vrms", "electrical-voltage"),
        ("irms", "electrical-current"),
        ("p", "electrical-active-forward"),
        ("q", "electrical-reactive"),
        ("s", "electrical-apparent"),
        ("pf", "electrical-pf"),
        ("frequency", "electrical-frequency"),
        ("unavailable", "electrical-unavailable"),
    ):
        assert token in css, field
    assert 'data-history-field="p"][data-value-state="positive"] { color: var(--electrical-active-forward); }' in css
    assert 'data-history-field="p"][data-value-state="negative"] { color: var(--electrical-active-reverse); }' in css


def test_scope_encodes_quantity_by_color_and_phase_by_line_style() -> None:
    css = (ROOT / "frontend/css/scope.css").read_text(encoding="utf-8")
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    assert ".scope-signal-u { stroke: var(--electrical-voltage); }" in css
    assert ".scope-signal-i { stroke: var(--electrical-current); }" in css
    assert ".scope-signal-p { stroke: var(--electrical-apparent); }" in css
    assert ".scope-phase-a { stroke-dasharray: none; }" in css
    assert ".scope-phase-b { stroke-dasharray: 9 4; }" in css
    assert ".scope-phase-c { stroke-dasharray: 2 4; }" in css
    assert "stroke: var(--phase-a)" not in css
    for phase in ("a", "b", "c"):
        assert f'scope-legend-line-phase-{phase}' in html
        assert f"scope-legend-signal" in html


def test_direction_indicators_and_control_p_history_use_direction_tokens() -> None:
    layout = (ROOT / "frontend/css/layout.css").read_text(encoding="utf-8")
    measurement_source = (ROOT / "frontend/js/measurements.js").read_text(encoding="utf-8")
    control_css = (ROOT / "frontend/css/load-control/control-history.css").read_text(encoding="utf-8")
    control_ui = (ROOT / "frontend/js/load-control-stage4c-history-ui.js").read_text(encoding="utf-8")
    assert ".power-direction-indicator.is-positive { background: var(--electrical-active-forward); }" in layout
    assert ".power-direction-indicator.is-negative { background: var(--electrical-active-reverse); }" in layout
    assert ".power-direction-indicator.is-neutral { background: var(--electrical-active-zero); }" in layout
    assert "node.textContent = powerDirectionSymbol(state);" in measurement_source
    assert "returned toward the reference source" in measurement_source
    assert ".control-history-p-point.is-positive { fill: var(--electrical-active-forward); }" in control_css
    assert ".control-history-p-point.is-negative { fill: var(--electrical-active-reverse); }" in control_css
    assert ".control-history-p-point.is-zero { fill: var(--electrical-active-zero); }" in control_css
    assert "controlPowerSignClass(item.pW)" in control_ui


def test_plot_notes_state_reference_source_convention_and_reactive_semantics() -> None:
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    assert "red +P supplied by reference source" in html
    assert "green −P returned" in html
    assert "amber Q either sign" in html
    assert "not a measured U/I phase angle" in html


def test_density_phase_uses_same_channel_identification_tokens() -> None:
    css = (ROOT / "frontend/css/density.css").read_text(encoding="utf-8")
    source = (ROOT / "frontend/js/density-view.js").read_text(encoding="utf-8")
    assert 'svg.dataset.densityPhase = model.phaseKey;' in source
    for phase in ("phase_a", "phase_b", "phase_c", "total"):
        assert f'[data-density-phase="{phase}"] .density-cell' in css
    assert 'delete svg.dataset.densityPhase;' in (ROOT / "frontend/js/history.js").read_text(encoding="utf-8")
