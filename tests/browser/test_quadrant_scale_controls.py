from test_quadrant_plot_model import _run_quadrant_module


DOM_SETUP = r'''
const nodes = new Map();
function element() {
  return {
    attrs: {}, dataset: {}, children: [], textContent: "", value: "selected",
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
  phase_a: block(10, -20), phase_b: block(100, 20),
  phase_c: block(30, 10), total: block(1000, -200),
};
const choosePhase = (token) => document.querySelector(`#pq-legend [data-phase="${token}"]`).click();
const chooseMode = (value) => {
  const node = document.getElementById("pq-scale-mode");
  node.value = value;
  node.change();
};
const scale = () => document.getElementById("pq-scale").textContent;
'''


def test_selected_scale_fits_phase_shared_scale_includes_total_and_lock_holds() -> None:
    result = _run_quadrant_module("(() => {" + DOM_SETUP + r'''
      mod.renderQuadrant(sample);
      choosePhase("A");
      const selected = scale();
      chooseMode("shared");
      const shared = scale();
      chooseMode("locked");
      const locked = scale();
      mod.renderQuadrant({ ...sample, phase_a: block(-5000, 2000) });
      return { selected, shared, locked, after: scale(), warning: document.getElementById("pq-range-warning").textContent };
    })()''')
    assert "±23.00" in result["selected"]
    assert "±1200" in result["shared"]
    assert result["locked"] == result["after"]
    assert "OUTSIDE LOCKED RANGE" in result["warning"]


def test_phase_switch_does_not_change_locked_scale_and_device_reset_clears_it() -> None:
    result = _run_quadrant_module("(() => {" + DOM_SETUP + r'''
      mod.renderQuadrant(sample);
      choosePhase("A");
      chooseMode("locked");
      const before = scale();
      choosePhase("T");
      const after = scale();
      mod.resetQuadrantScale();
      const reset = { scale: scale(), values: document.getElementById("pq-details").children.length,
        grid: document.getElementById("pq-grid").children.length, mode: document.getElementById("pq-scale-mode").value };
      mod.renderQuadrant(sample);
      return { before, after, reset, next: scale() };
    })()''')
    assert result["before"] == result["after"]
    assert result["reset"] == {"scale": "SCALE waiting for data", "values": 0, "grid": 0, "mode": "selected"}
    assert "±1200" in result["next"]


def test_numeric_grid_preserves_equal_axis_scaling_and_readout_is_external() -> None:
    result = _run_quadrant_module("(() => {" + DOM_SETUP + r'''
      mod.renderQuadrant(sample);
      const grid = document.getElementById("pq-grid").children;
      const vector = document.getElementById("pq-vectors").children[0];
      const rows = document.getElementById("pq-details").children;
      return {
        ticks: grid.filter(n => n.attrs.class === "plot-tick-label").map(n => n.textContent),
        svgDetails: vector.children.filter(n => n.attrs.class === "plot-detail-value").length,
        values: rows.map(n => n.children[1].textContent),
        components: vector.children.filter(n => ["plot-p-component", "plot-q-component"].includes(n.attrs.class)).map(n => n.attrs),
        raw: JSON.stringify(sample),
      };
    })()''')
    assert result["ticks"].count("−1200") == 2
    assert result["ticks"].count("600") == 2
    assert result["svgDetails"] == 0
    assert result["values"][:2] == ["1000.0000 W", "-200.0000 var"]
    p, q = result["components"]
    p_pixels_per_watt = (float(p["x2"]) - float(p["x1"])) / 1000
    q_pixels_per_var = (float(q["y2"]) - float(q["y1"])) / 200
    assert abs(p_pixels_per_watt - q_pixels_per_var) < 1e-12
    assert '"q":-200' in result["raw"]


def test_locked_overflow_keeps_exact_readout_and_unclamped_vector_coordinates() -> None:
    result = _run_quadrant_module("(() => {" + DOM_SETUP + r'''
      mod.renderQuadrant(sample);
      choosePhase("A");
      chooseMode("locked");
      const next = { ...sample, phase_a: block(-46, 46) };
      const original = JSON.stringify(next);
      mod.renderQuadrant(next);
      const children = document.getElementById("pq-vectors").children[0].children;
      const tip = children.find(n => n.attrs.class === "plot-vector-tip");
      return {
        x: Number(tip.attrs.cx), y: Number(tip.attrs.cy),
        values: document.getElementById("pq-details").children.slice(0, 2).map(n => n.children[1].textContent),
        unchanged: JSON.stringify(next) === original,
      };
    })()''')
    assert result["x"] < 45
    assert result["y"] < 55
    assert result["values"] == ["-46.0000 W", "46.0000 var"]
    assert result["unchanged"]


def test_all_quadrants_keep_signs_and_equal_scale() -> None:
    result = _run_quadrant_module("(() => {" + DOM_SETUP + r'''
      mod.renderQuadrant(sample);
      return [[3, 4], [-3, 4], [-3, -4], [3, -4], [0, 0]].map(([p, q]) => {
        mod.renderQuadrant({ ...sample, total: block(p, q) });
        const tip = document.getElementById("pq-vectors").children[0].children.find(n => n.attrs.class === "plot-vector-tip");
        return [Math.sign(Number(tip.attrs.cx) - 215), Math.sign(225 - Number(tip.attrs.cy))];
      });
    })()''')
    assert result == [[1, 1], [-1, 1], [-1, -1], [1, -1], [0, 0]]
