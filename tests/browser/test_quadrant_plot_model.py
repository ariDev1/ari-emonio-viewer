from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess


def _run_quadrant_module(expression: str) -> object:
    source = Path("frontend/js/quadrant.js").read_text(encoding="utf-8")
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


def test_plot_model_exposes_four_selectable_phase_views() -> None:
    result = _run_quadrant_module("mod.PHASE_PLOTS")
    assert [(item["label"], item["key"]) for item in result] == [
        ("A", "phase_a"),
        ("B", "phase_b"),
        ("C", "phase_c"),
        ("TOTAL", "total"),
    ]


def test_startup_selects_canonical_total_and_keeps_manual_phase_selection() -> None:
    result = _run_quadrant_module(r'''(() => {
      const nodes = new Map();
      function element() {
        return {
          attrs: {}, dataset: {}, children: [], textContent: "",
          classList: { toggle() {}, add() {} },
          setAttribute(key, value) { this.attrs[key] = value; },
          appendChild(child) { this.children.push(child); },
          replaceChildren(...children) { this.children = children; },
          addEventListener(key, callback) { this[key] = callback; },
        };
      }
      globalThis.document = {
        getElementById(id) {
          if (!nodes.has(id)) nodes.set(id, element());
          return nodes.get(id);
        },
        querySelector(selector) {
          if (!nodes.has(selector)) nodes.set(selector, element());
          return nodes.get(selector);
        },
        createElementNS() { return element(); },
        createElement() { return element(); },
      };
      const block = (p, q) => ({ p, q, s: Math.hypot(p, q), pf: 0.5 });
      const sample = {
        phase_a: block(100, 20), phase_b: block(20, 10),
        phase_c: block(30, 10), total: block(-200, 100),
      };
      mod.renderQuadrant(sample);
      const title = document.getElementById("quadrant-title").textContent;
      const initial = document.getElementById("pq-vectors").children[0];
      const totalP = document.getElementById("pq-details").children[0].children[1].textContent;
      const totalPressed = document.querySelector('#pq-legend [data-phase="T"]').attrs["aria-pressed"];
      document.querySelector('#pq-legend [data-phase="A"]').click();
      mod.renderQuadrant(sample);
      return {
        title, phase: initial.dataset.phase, totalP, totalPressed,
        manualTitle: document.getElementById("quadrant-title").textContent,
        manualPhase: document.getElementById("pq-vectors").children[0].dataset.phase,
      };
    })()''')
    assert result == {
        "title": "Total power vector",
        "phase": "T",
        "totalP": "-200.0000 W",
        "totalPressed": "true",
        "manualTitle": "Phase A power vector",
        "manualPhase": "A",
    }


def test_phase_detail_rows_show_p_q_s_phi_pf_and_quadrant() -> None:
    result = _run_quadrant_module(
        "mod.buildPowerDetailRows(mod.computePowerVectorDetails({p: 3, q: 4, s: 5, pf: 0.6}, false))"
    )
    assert [row["label"] for row in result] == ["P", "Q", "S (meter)", "|P+jQ|", "φPQ", "PF", "QUADRANT"]


def test_total_detail_rows_separate_sigma_s_from_resultant_vector() -> None:
    result = _run_quadrant_module(
        "mod.buildPowerDetailRows(mod.computePowerVectorDetails({p: -127.60646057128906, q: -1031.6353759765625, s: 1088.2021484375, pf: -0.117263562977314}, true))"
    )
    assert [row["label"] for row in result] == [
        "P",
        "Q",
        "S TOTAL (meter)",
        "|P+jQ|",
        "φPQ",
        "PF",
        "QUADRANT",
    ]


def test_near_vertical_label_layout_separates_components_from_resultant() -> None:
    result = _run_quadrant_module(
        "mod.computePowerLabelLayout(-174.1153, -7269.7627, 8200)"
    )
    assert result["orientation"] == "near-vertical"
    assert result["p"]["x"] < 215
    assert result["q"]["x"] < 215
    assert result["vector"]["x"] > 215
    assert result["angle"]["radius"] >= 58


def test_near_horizontal_label_layout_moves_q_and_angle_away_from_p_axis() -> None:
    result = _run_quadrant_module(
        "mod.computePowerLabelLayout(7200, 120, 8200)"
    )
    assert result["orientation"] == "near-horizontal"
    assert result["q"]["y"] < 225
    assert result["angle"]["radius"] >= 58
    assert result["p"]["y"] != result["q"]["y"]


def test_axis_state_uses_canonical_backend_quadrant_evidence() -> None:
    result = _run_quadrant_module(
        'mod.computePowerVectorDetails({p: 0, q: 4, s: 4, pf: 0, quadrant: "Q_AXIS_POSITIVE_Q"}, false)'
    )
    assert result["quadrant"] == "Q_AXIS_POSITIVE_Q"
