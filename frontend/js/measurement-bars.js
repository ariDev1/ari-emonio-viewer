// Presentation-only persistence and rendering for Emonio measurement bars.
//
// Adapted from ARI SOFAR Monitor v0.8.3.1 (ac-persistence.js and the meter
// renderer in measurements.js). This module never changes measurement values,
// timestamps, precision, or acquisition state. It only converts the current
// valid numeric value into a bar target.

export const DEFAULTS = Object.freeze({
  attackMs: 120,
  decayMs: 1200,
  trailMs: 2500,
  peakHoldMs: 3000,
  scaleDelayMs: 10000,
  scaleHysteresis: 0.55,
  settledEpsilon: 0.0005,
});

const MULTIPLIERS = [1, 2, 2.5, 5, 10];
const FRAME_MS = 1000 / 15;

// Reference ranges for the metered Emonio quantities.
//
// Phase A, Phase B, and Phase C share one scale per quantity (group
// "phase.<field>"). TOTAL has an independent scale per quantity (group
// "total.<field>"). The TOTAL voltage and power factor are not scaled as
// three-phase sums. Power factor uses a fixed dimensionless range [-1, +1].
export const BAR_FIELD_CONFIG = Object.freeze({
  vrms: Object.freeze({
    quantity: "voltage",
    signed: false,
    unit: "V",
    minScale: 250,
    pf: false,
    fixedScale: null,
  }),
  irms: Object.freeze({
    quantity: "current",
    signed: false,
    unit: "A",
    minScale: 0.25,
    pf: false,
    fixedScale: null,
  }),
  p: Object.freeze({
    quantity: "active",
    signed: true,
    unit: "W",
    minScale: 50,
    pf: false,
    fixedScale: null,
  }),
  q: Object.freeze({
    quantity: "reactive",
    signed: true,
    unit: "var",
    minScale: 50,
    pf: false,
    fixedScale: null,
  }),
  s: Object.freeze({
    quantity: "apparent",
    signed: false,
    unit: "VA",
    minScale: 50,
    pf: false,
    fixedScale: null,
  }),
  pf: Object.freeze({
    quantity: "pf",
    signed: true,
    unit: "",
    minScale: 1,
    pf: true,
    fixedScale: 1,
  }),
});

export const BAR_FIELDS = Object.freeze(Object.keys(BAR_FIELD_CONFIG));

const BAR_PANELS = Object.freeze([
  Object.freeze({ id: "phase-a", phase: "A", total: false }),
  Object.freeze({ id: "phase-b", phase: "B", total: false }),
  Object.freeze({ id: "phase-c", phase: "C", total: false }),
  Object.freeze({ id: "phase-total", phase: "TOTAL", total: true }),
]);

const METER_PARTS = Object.freeze([
  "meter-track",
  "meter-trail pos",
  "meter-trail neg",
  "meter-level pos",
  "meter-level neg",
  "meter-peak pos",
  "meter-peak neg",
  "meter-instant",
]);

const STALE_DEVICE_STATES = new Set(["STALE", "OFFLINE", "STOPPED", "STARTING", "CONNECTING"]);
const STALE_ACQUISITION_STATES = new Set([
  "CONNECTING",
  "DISCONNECTING",
  "DISCONNECTED",
  "ERROR",
]);

const SCALE_TITLE_MARKER = "; graphical bar scale ";

export function niceStep(value, minimum, steps = MULTIPLIERS) {
  const target = Math.max(Math.abs(value), minimum || 0);
  if (!Number.isFinite(target) || target <= 0) return minimum || 1;
  const power = 10 ** Math.floor(Math.log10(target));
  for (const multiplier of steps) {
    const candidate = multiplier * power;
    if (candidate >= target - 1e-9) return candidate;
  }
  return 10 * power;
}

export function formatBarScale(value) {
  if (!Number.isFinite(value)) return "—";
  if (Math.abs(value) >= 1) return String(Number(value.toFixed(2)));
  return String(Number(value.toFixed(4)));
}

function normalizedStatus(value) {
  return typeof value === "string" ? value.trim().toUpperCase() : "";
}

export function classifyMeasurementState(payload) {
  if (!payload) return "na";
  const quality = normalizedStatus(payload.quality);
  if (quality === "INVALID") return "invalid";
  const state = normalizedStatus(payload.state);
  const acquisition = normalizedStatus(payload.acquisition_state);
  if (quality === "STALE" ||
      STALE_DEVICE_STATES.has(state) ||
      STALE_ACQUISITION_STATES.has(acquisition)) return "stale";
  return "live";
}

export function finiteBarValue(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function barScaleTitle(config, { phase = "A", scale, overRange = false } = {}) {
  if (!Number.isFinite(scale)) return "";
  const scaleText = config.fixedScale != null ? scale.toFixed(2) : formatBarScale(scale);
  const unit = config.unit;
  const range = `${config.signed ? "±" : "0–"}${scaleText}${unit ? ` ${unit}` : ""}`;
  const scope = phase === "TOTAL" ? "TOTAL reference" : "shared A/B/C";
  const basis = config.fixedScale != null ? "fixed reference" : "dynamic reference";
  const overflow = overRange ? " · above reference (bar clamped)" : "";
  return `${SCALE_TITLE_MARKER}${range} · ${scope} · ${basis}${overflow}`;
}

function approach(current, target, dtSeconds, rise, fall) {
  const tau = Math.abs(target) > Math.abs(current) ? rise : fall;
  if (tau <= 0) return target;
  return target + (current - target) * Math.exp(-dtSeconds / tau);
}

function emptyState() {
  return {
    valid: false, unavailable: true, signed: false, group: null,
    value: 0, displayPos: 0, displayNeg: 0,
    trailPos: 0, trailNeg: 0, peakPos: 0, peakNeg: 0,
    peakUntilPos: 0, peakUntilNeg: 0, lastTargetAt: 0,
    initialized: false,
  };
}

function targetMagnitudes(state) {
  if (!state.valid) return { pos: 0, neg: 0 };
  if (!state.signed) return { pos: Math.abs(state.value), neg: 0 };
  return {
    pos: state.value > 0 ? state.value : 0,
    neg: state.value < 0 ? -state.value : 0,
  };
}

export class AcPersistence {
  constructor(options = {}) {
    this.options = { ...DEFAULTS, ...options };
    this.deviceId = null;
    this.states = new Map();
    this.scales = new Map();
    this.lastStep = 0;
    this.staleSince = null;
    this.initialized = false;
  }

  key(deviceId, group, phase) {
    return `${deviceId}|${group}|${phase}`;
  }

  reset() {
    this.states.clear();
    this.scales.clear();
    this.lastStep = 0;
    this.staleSince = null;
    this.initialized = false;
    this.deviceId = null;
  }

  setDevice(deviceId, now = 0) {
    if (this.deviceId === deviceId) return false;
    this.reset();
    this.deviceId = deviceId;
    this.initialized = true;
    this.lastStep = now;
    return true;
  }

  hasStates() {
    return this.states.size > 0;
  }

  markStale(now = 0) {
    if (this.staleSince == null) this.staleSince = now;
  }

  markValid(now = 0) {
    if (this.staleSince == null) return false;
    const interrupted = now - this.staleSince > 5000;
    this.staleSince = null;
    if (interrupted) this.resetForResume();
    return interrupted;
  }

  resetForResume() {
    // After a significant interruption, reinitialize from the next valid
    // values instead of animating from pre-failure levels.
    this.states.clear();
    this.scales.clear();
  }

  settle(now = 0) {
    // Used for reduced motion and for a hidden tab that becomes visible:
    // start at rest for the values currently held.
    for (const state of this.states.values()) {
      if (!state.valid) continue;
      const { pos, neg } = targetMagnitudes(state);
      state.displayPos = pos;
      state.displayNeg = neg;
      state.trailPos = pos;
      state.trailNeg = neg;
      state.peakPos = pos;
      state.peakNeg = neg;
      state.peakUntilPos = pos > 0 ? now + this.options.peakHoldMs : 0;
      state.peakUntilNeg = neg > 0 ? now + this.options.peakHoldMs : 0;
    }
    this.lastStep = now;
  }

  /**
   * Submit one frame of authoritative values.
   *
   * entries: [{group, phase, value, signed, unit, minScale, pf, fixedScale}]
   * value: a finite number, or null when the measurement is unavailable.
   * Returns a Map key -> view for DOM rendering.
   */
  update(deviceId, entries, now) {
    this.setDevice(deviceId, now);
    // Start each update's elapsed-time animation from this update, not from
    // the last animation frame before an idle period.
    this.lastStep = now;
    if (this.staleSince != null) {
      // While stale, keep the last graphical state frozen; do not imply a new
      // valid acquisition.
      return this.views();
    }
    const groups = new Map();
    for (const entry of entries) {
      const key = this.key(deviceId, entry.group, entry.phase);
      let state = this.states.get(key);
      if (!state) {
        state = emptyState();
        this.states.set(key, state);
      }
      state.signed = Boolean(entry.signed);
      state.group = entry.group;
      const value = entry.value;
      if (value == null || !Number.isFinite(value)) {
        // Unavailable values never animate toward zero and never leave a
        // misleading peak behind.
        state.valid = false;
        state.unavailable = true;
        state.value = 0;
        state.displayPos = state.displayNeg = 0;
        state.trailPos = state.trailNeg = 0;
        state.peakPos = state.peakNeg = 0;
        state.peakUntilPos = state.peakUntilNeg = 0;
        state.lastTargetAt = now;
        continue;
      }
      state.valid = true;
      state.unavailable = false;
      state.value = value;
      state.lastTargetAt = now;
      if (!state.initialized) {
        state.initialized = true;
        const { pos, neg } = targetMagnitudes(state);
        state.displayPos = pos;
        state.displayNeg = neg;
        state.trailPos = pos;
        state.trailNeg = neg;
        state.peakPos = pos;
        state.peakNeg = neg;
        state.peakUntilPos = pos > 0 ? now + this.options.peakHoldMs : 0;
        state.peakUntilNeg = neg > 0 ? now + this.options.peakHoldMs : 0;
        state.lastTargetAt = now;
      }
      if (!groups.has(entry.group)) {
        groups.set(entry.group, {
          minScale: entry.minScale || 0,
          pf: Boolean(entry.pf),
          fixedScale: Number.isFinite(entry.fixedScale) ? entry.fixedScale : null,
          unit: entry.unit || "",
          values: [],
        });
      }
      groups.get(entry.group).values.push(Math.abs(value));
    }
    this.refreshScales(groups, now);
    return this.views();
  }

  refreshScales(groups, now) {
    for (const [group, config] of groups) {
      let scale = this.scales.get(group);
      if (config.fixedScale != null) {
        if (!scale) {
          scale = { value: config.fixedScale, lowSince: null, lastChange: now, unit: config.unit };
          this.scales.set(group, scale);
        } else {
          scale.value = config.fixedScale;
          scale.lowSince = null;
          scale.unit = config.unit;
        }
        continue;
      }
      let required = config.minScale || 0;
      for (const value of config.values) required = Math.max(required, value);
      const steps = config.pf ? [1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 10] : MULTIPLIERS;
      if (!scale) {
        scale = {
          value: niceStep(required, config.minScale, steps),
          lowSince: null,
          lastChange: now,
          unit: config.unit,
        };
        this.scales.set(group, scale);
      }
      if (required > scale.value + 1e-9) {
        scale.value = niceStep(required, config.minScale, steps);
        scale.lowSince = null;
        scale.lastChange = now;
      } else if (required < scale.value * this.options.scaleHysteresis) {
        if (scale.lowSince == null) scale.lowSince = now;
        if (now - scale.lowSince >= this.options.scaleDelayMs) {
          const next = niceStep(Math.max(required * 1.2, config.minScale), config.minScale, steps);
          if (next < scale.value) {
            scale.value = next;
            scale.lastChange = now;
          }
          scale.lowSince = null;
        }
      } else {
        scale.lowSince = null;
      }
      scale.unit = config.unit;
    }
  }

  scaleFor(group) {
    return this.scales.get(group)?.value ?? null;
  }

  step(now) {
    if (!this.lastStep) this.lastStep = now;
    const dt = Math.max(0, (now - this.lastStep) / 1000);
    this.lastStep = now;
    if (dt === 0) return this.views();
    const { attackMs, decayMs, trailMs, peakHoldMs } = this.options;
    for (const state of this.states.values()) {
      if (!state.valid) continue;
      const { pos: targetPos, neg: targetNeg } = targetMagnitudes(state);
      // Independent positive/negative contributions: a sign change moves the
      // instantaneous marker at once and lets the old side decay naturally.
      state.displayPos = approach(state.displayPos, targetPos, dt, attackMs / 1000, decayMs / 1000);
      state.displayNeg = approach(state.displayNeg, targetNeg, dt, attackMs / 1000, decayMs / 1000);
      state.trailPos = approach(state.trailPos, targetPos, dt, attackMs / 1000, trailMs / 1000);
      state.trailNeg = approach(state.trailNeg, targetNeg, dt, attackMs / 1000, trailMs / 1000);
      for (const side of ["Pos", "Neg"]) {
        const magnitude = side === "Pos" ? targetPos : targetNeg;
        const peakKey = `peak${side}`;
        const untilKey = `peakUntil${side}`;
        if (magnitude >= state[peakKey] - 1e-12) {
          state[peakKey] = magnitude;
          state[untilKey] = now + peakHoldMs;
        } else if (now > state[untilKey]) {
          state[peakKey] = approach(state[peakKey], magnitude, dt,
            decayMs / 1000, decayMs / 1000);
        }
      }
      if (state.displayPos < 1e-9) state.displayPos = 0;
      if (state.displayNeg < 1e-9) state.displayNeg = 0;
      if (state.trailPos < 1e-9) state.trailPos = 0;
      if (state.trailNeg < 1e-9) state.trailNeg = 0;
      if (state.peakPos < 1e-9) state.peakPos = 0;
      if (state.peakNeg < 1e-9) state.peakNeg = 0;
    }
    return this.views();
  }

  settled(now) {
    const eps = this.options.settledEpsilon;
    for (const state of this.states.values()) {
      if (!state.valid) continue;
      const { pos: targetPos, neg: targetNeg } = targetMagnitudes(state);
      if (Math.abs(state.displayPos - targetPos) > eps ||
          Math.abs(state.displayNeg - targetNeg) > eps ||
          Math.abs(state.trailPos - targetPos) > eps ||
          Math.abs(state.trailNeg - targetNeg) > eps) return false;
      if (Math.abs(state.peakPos - targetPos) > eps) return false;
      if (Math.abs(state.peakNeg - targetNeg) > eps) return false;
    }
    return true;
  }

  views() {
    const result = new Map();
    for (const [key, state] of this.states) {
      const group = state.group ?? key.split("|").slice(1, -1).join("|");
      const scale = this.scaleFor(group);
      const signed = state.signed;
      const positiveRange = signed ? 50 : 100;
      result.set(key, {
        ...state,
        scale,
        pctPos: scale ? Math.min(positiveRange, state.displayPos / scale * positiveRange) : 0,
        pctNeg: scale ? Math.min(50, state.displayNeg / scale * 50) : 0,
        trailPctPos: scale ? Math.min(positiveRange, state.trailPos / scale * positiveRange) : 0,
        trailPctNeg: scale ? Math.min(50, state.trailNeg / scale * 50) : 0,
        instPct: scale ? Math.min(positiveRange, Math.abs(state.value) / scale * positiveRange) : 0,
        peakPctPos: scale ? Math.min(positiveRange, state.peakPos / scale * positiveRange) : 0,
        peakPctNeg: scale ? Math.min(50, state.peakNeg / scale * 50) : 0,
        overRange: scale ? Math.abs(state.value) > scale * 1.0001 : false,
      });
    }
    return result;
  }
}

function meterParts(meter) {
  const part = selector => meter.querySelector(selector);
  return {
    track: part(".meter-track"),
    levelPos: part(".meter-level.pos"),
    levelNeg: part(".meter-level.neg"),
    trailPos: part(".meter-trail.pos"),
    trailNeg: part(".meter-trail.neg"),
    peakPos: part(".meter-peak.pos"),
    peakNeg: part(".meter-peak.neg"),
    instant: part(".meter-instant"),
  };
}

function setScale(part, percent, base) {
  if (!part) return;
  const value = `scaleX(${Math.max(0, Math.min(1, percent / base)).toFixed(4)})`;
  const key = "_ariBarScale";
  if (part[key] === value) return;
  part[key] = value;
  part.style.transform = value;
}

function setMeasure(part, property, value) {
  if (!part) return;
  const key = `_ariBar${property}`;
  if (part[key] === value) return;
  part[key] = value;
  part.style[property] = value;
}

function createMeterElement(document) {
  const meter = document.createElement("span");
  meter.className = "cell-meter";
  meter.setAttribute("aria-hidden", "true");
  meter.hidden = true;
  for (const part of METER_PARTS) {
    const span = document.createElement("span");
    span.className = part;
    meter.append(span);
  }
  return meter;
}

export class MeasurementBars {
  constructor(options = {}) {
    this.window = options.window ??
      (typeof window !== "undefined" ? window : null);
    this.document = options.document ??
      (typeof document !== "undefined" ? document : null);
    this.persistence = options.persistence instanceof AcPersistence ?
      options.persistence : new AcPersistence(options.persistenceOptions);
    this.items = [];
    this.deviceId = null;
    this.frame = null;
    this.bound = false;
    this.visible = true;
    this.observer = null;
    this.mediaQuery = null;
    this.reducedMotion = false;
    this.onFrame = this.onFrame.bind(this);
  }

  now() {
    return this.window?.performance?.now?.() ?? Date.now();
  }

  requestFrame(callback) {
    if (!this.window?.requestAnimationFrame) return null;
    return this.window.requestAnimationFrame(callback);
  }

  cancelFrame(id) {
    if (id == null) return;
    this.window?.cancelAnimationFrame?.(id);
  }

  clearAnimation() {
    if (this.frame != null) {
      this.cancelFrame(this.frame);
      this.frame = null;
    }
  }

  attach() {
    if (!this.document) return this;
    if (!this.items.length) this.buildItems();
    if (!this.bound) {
      this.bound = true;
      this.bindEnvironment();
    }
    return this;
  }

  buildItems() {
    this.items = [];
    for (const panel of BAR_PANELS) {
      const element = this.document.getElementById(panel.id);
      if (!element) continue;
      for (const row of element.querySelectorAll(".measurement-row[data-bar-field]")) {
        const field = row.dataset.barField;
        const config = BAR_FIELD_CONFIG[field];
        if (!config) continue;
        row.classList.add("metered");
        row.dataset.quantity = config.quantity;
        row.dataset.meter = config.signed ? "signed" : "unsigned";
        if (!row.dataset.meterState) row.dataset.meterState = "na";
        let meter = row.querySelector(".cell-meter");
        if (!meter) {
          meter = createMeterElement(this.document);
          row.append(meter);
        }
        const strong = row.querySelector(`[data-field="${field}"]`);
        const group = `${panel.total ? "total" : "phase"}.${field}`;
        this.items.push({
          row, strong, meter, field, phase: panel.phase, total: panel.total,
          group, config, parts: null,
        });
      }
    }
  }

  bindEnvironment() {
    const grid = this.document.querySelector(".phase-grid");
    if (this.window && "IntersectionObserver" in this.window && grid) {
      this.observer = new this.window.IntersectionObserver(entries => {
        this.visible = entries.some(entry => entry.isIntersecting);
        if (!this.visible) {
          this.clearAnimation();
        } else {
          this.schedule();
        }
      }, { threshold: 0 });
      this.observer.observe(grid);
    }
    this.document.addEventListener("visibilitychange", () => {
      if (this.document.visibilityState === "hidden") {
        this.clearAnimation();
        return;
      }
      const now = this.now();
      this.persistence.settle(now);
      this.applyViews();
      this.schedule();
    });
    if (this.window?.matchMedia) {
      this.mediaQuery = this.window.matchMedia("(prefers-reduced-motion: reduce)");
      this.reducedMotion = Boolean(this.mediaQuery.matches);
      const onChange = event => {
        this.reducedMotion = Boolean(event.matches);
        if (this.reducedMotion) {
          this.clearAnimation();
          const now = this.now();
          this.persistence.settle(now);
          this.applyViews();
        } else {
          this.schedule();
        }
      };
      if (typeof this.mediaQuery.addEventListener === "function") {
        this.mediaQuery.addEventListener("change", onChange);
      }
    }
  }

  destroy() {
    this.clearAnimation();
    this.observer?.disconnect?.();
    this.observer = null;
  }

  setGridState(state, quality = "") {
    const grid = this.document?.querySelector(".phase-grid");
    if (!grid) return;
    const stale = state === "stale" ? "true" : "false";
    if (grid.dataset.barsState !== state) grid.dataset.barsState = state;
    if (grid.dataset.barsStale !== stale) grid.dataset.barsStale = stale;
    if (quality) {
      if (grid.dataset.barsQuality !== quality) grid.dataset.barsQuality = quality;
    } else if ("barsQuality" in grid.dataset) {
      delete grid.dataset.barsQuality;
    }
  }

  entriesForSample(sample) {
    const blocks = {
      A: sample?.phase_a,
      B: sample?.phase_b,
      C: sample?.phase_c,
      TOTAL: sample?.total,
    };
    return this.items.map(item => ({
      group: item.group,
      phase: item.phase,
      value: finiteBarValue(blocks[item.phase]?.[item.field]),
      signed: item.config.signed,
      unit: item.config.unit,
      minScale: item.config.minScale,
      pf: Boolean(item.config.pf),
      fixedScale: item.config.fixedScale,
    }));
  }

  update(payload) {
    this.attach();
    if (!payload) {
      this.reset();
      return;
    }
    const deviceId = payload.device_id ?? null;
    const now = this.now();
    const quality = normalizedStatus(payload.quality);
    const mode = classifyMeasurementState(payload);
    if (deviceId !== this.deviceId) {
      this.reset();
      this.deviceId = deviceId;
    }
    if (mode === "invalid") {
      this.clearAnimation();
      this.persistence.reset();
      if (deviceId != null) this.persistence.setDevice(deviceId, now);
      this.setGridState("invalid", quality);
      for (const item of this.items) this.applyMeter(item, null);
      return;
    }
    const entries = this.entriesForSample(payload.sample);
    if (mode === "stale") {
      this.clearAnimation();
      const existing = this.persistence.deviceId === deviceId &&
        this.persistence.hasStates();
      if (!existing) {
        this.persistence.reset();
        if (deviceId != null) this.persistence.setDevice(deviceId, now);
        this.persistence.update(deviceId, entries, now);
        this.persistence.settle(now);
        this.persistence.markStale(now);
      } else {
        this.persistence.markStale(now);
      }
      this.setGridState("stale", quality);
      this.applyViews();
      return;
    }
    this.setGridState("live", quality);
    this.persistence.markValid(now);
    const views = this.persistence.update(deviceId, entries, now);
    if (this.reducedMotion) {
      this.persistence.settle(now);
      this.clearAnimation();
      this.applyViews();
      return;
    }
    this.applyViews(views);
    this.schedule();
  }

  updateBackendStatus(device) {
    this.attach();
    if (!device) return;
    const deviceId = device.device_id ?? device.id ?? null;
    const quality = normalizedStatus(device.quality);
    const noSample = !quality || quality === "NO SAMPLE";
    if (deviceId != null && deviceId !== this.deviceId) {
      this.reset();
      return;
    }
    if (noSample) {
      this.clearAnimation();
      this.persistence.reset();
      if (deviceId != null) this.persistence.setDevice(deviceId, this.now());
      this.setGridState("na", "");
      for (const item of this.items) this.applyMeter(item, null);
      this.clearReadout();
      return;
    }
    const mode = classifyMeasurementState(device);
    if (mode === "invalid") {
      this.clearAnimation();
      this.persistence.reset();
      if (deviceId != null) this.persistence.setDevice(deviceId, this.now());
      this.setGridState("invalid", quality);
      for (const item of this.items) this.applyMeter(item, null);
      return;
    }
    if (mode === "stale") {
      this.clearAnimation();
      this.persistence.markStale(this.now());
      this.setGridState("stale", quality);
      this.applyViews();
    }
  }

  reset() {
    this.clearAnimation();
    this.persistence.reset();
    this.deviceId = null;
    this.setGridState("na", "");
    for (const item of this.items) this.applyMeter(item, null);
  }

  clearReadout() {
    if (!this.document) return;
    for (const value of this.document.querySelectorAll(".phase-panel .measurement-value")) {
      if (value.textContent !== "—") value.textContent = "—";
      value.classList.remove("signed-positive", "signed-negative");
      value.dataset.measurementState = "unavailable";
      delete value.dataset.powerFlow;
      if (value.title) value.removeAttribute("title");
    }
    for (const id of [
      "derived-sum-p", "derived-delta-p",
      "derived-sum-q", "derived-delta-q",
      "derived-sum-s", "derived-delta-s",
    ]) {
      const node = this.document.getElementById(id);
      if (node && node.textContent !== "—") node.textContent = "—";
    }
  }

  applyViews(views = null) {
    if (this.deviceId == null) return;
    const map = views ?? this.persistence.views();
    for (const item of this.items) {
      const key = this.persistence.key(this.deviceId, item.group, item.phase);
      this.applyMeter(item, map.get(key));
    }
  }

  // Keep the public DOM method name explicit for tests and future callers.
  applyMeter(item, view) {
    const meter = item.meter;
    if (!meter) return;
    const strong = item.strong;
    if (!view || !view.valid) {
      if (!meter.hidden) meter.hidden = true;
      if (item.row.dataset.meterState !== "na") item.row.dataset.meterState = "na";
      if ("overRange" in item.row.dataset) delete item.row.dataset.overRange;
      if ("sign" in item.row.dataset) delete item.row.dataset.sign;
      if (strong) this.clearScaleTitle(strong);
      return;
    }
    if (meter.hidden) meter.hidden = false;
    if (!item.parts) item.parts = meterParts(meter);
    const parts = item.parts;
    const state = view.value === 0 ? "zero" : "set";
    if (item.row.dataset.meterState !== state) item.row.dataset.meterState = state;
    if (item.config.signed) {
      const sign = view.value > 0 ? "positive" : view.value < 0 ? "negative" : "zero";
      if (item.row.dataset.sign !== sign) item.row.dataset.sign = sign;
    } else if ("sign" in item.row.dataset) {
      delete item.row.dataset.sign;
    }
    const base = item.config.signed ? 50 : 100;
    setScale(parts.levelPos, view.pctPos, base);
    setScale(parts.levelNeg, view.pctNeg, base);
    setScale(parts.trailPos, view.trailPctPos, base);
    setScale(parts.trailNeg, view.trailPctNeg, base);
    if (item.config.signed) {
      setMeasure(parts.peakPos, "left", `${(50 + view.peakPctPos).toFixed(2)}%`);
      setMeasure(parts.peakNeg, "left", `${(50 - view.peakPctNeg).toFixed(2)}%`);
    } else {
      setMeasure(parts.peakPos, "left", `${view.peakPctPos.toFixed(2)}%`);
    }
    if (parts.instant) {
      const left = item.config.signed ?
        (view.value < 0 ? `calc(50% - ${view.instPct.toFixed(2)}%)` :
          `calc(50% + ${view.instPct.toFixed(2)}%)`) :
        `${view.instPct.toFixed(2)}%`;
      setMeasure(parts.instant, "left", left);
    }
    const over = view.overRange ? "true" : "false";
    if (item.row.dataset.overRange !== over) {
      item.row.dataset.overRange = over;
    }
    if (strong) {
      const baseTitle = (strong.title || "").split(SCALE_TITLE_MARKER)[0];
      const scaleTitle = barScaleTitle(item.config, {
        phase: item.phase,
        scale: view.scale,
        overRange: view.overRange,
      });
      if (scaleTitle) {
        const desired = `${baseTitle}${scaleTitle}`;
        if (strong.title !== desired) strong.title = desired;
      }
    }
  }

  clearScaleTitle(strong) {
    if (!strong || !strong.title?.includes(SCALE_TITLE_MARKER)) return;
    const base = strong.title.split(SCALE_TITLE_MARKER)[0];
    if (base) strong.title = base;
    else strong.removeAttribute("title");
  }

  schedule() {
    if (this.frame != null) return;
    if (this.reducedMotion) return;
    if (this.persistence.staleSince != null) return;
    if (this.document?.visibilityState === "hidden") return;
    if (!this.visible) return;
    if (this.persistence.settled(this.now())) return;
    this.frame = this.requestFrame(this.onFrame);
  }

  onFrame(timestamp) {
    this.frame = null;
    if (this.reducedMotion || this.persistence.staleSince != null) return;
    if (this.document?.visibilityState === "hidden" || !this.visible) return;
    if (timestamp - (this.lastFrame ?? 0) < FRAME_MS - 1) {
      this.schedule();
      return;
    }
    this.lastFrame = timestamp;
    const views = this.persistence.step(timestamp);
    this.applyViews(views);
    if (!this.persistence.settled(timestamp)) this.schedule();
  }
}

export function initializeMeasurementBars(options = {}) {
  return new MeasurementBars(options);
}
