# ARI Emonio Viewer

Engineering viewer for Emonio P3 electrical measurements on Linux.

The trusted field baseline is **v0.4.14**.
The `testing` branch is **v0.4.33 Testing**. Tested device firmware: `3.0.79-release`.

v0.4.33 adds the ARI Electrical Visualization Standard across Dark, Light, and
Instrument themes: consistent quantity and active-power direction colors,
channel-based phase/Total identification without permanent red/green, neutral
Total history, amber reactive power for both signs, directional quadrant
summary coloring, and single-line exact-sample inspector values with units.
It retains animated U/I/P/Q/S/PF measurement bars with signed center-origin
P/Q/PF bars, explicit invalid/unavailable/stale states, and compact responsive
layout with unchanged precision. No physical device request is added;
acquisition and calculations are unchanged. Browser acceptance used
deterministic fixtures; long-duration memory profiling was not performed.

## Measurement architecture

- Modbus/TCP is read-only.
- One runtime owner controls each Modbus/TCP client.
- Canonical measurements are acquired for Phase A, B, C, and TOTAL.
- Canonical quantities are U, I, P, Q, S, PF, frequency, and energy.
- Signed P and Q preserve four-quadrant behavior.
- Canonical samples keep the exact cycle ID and `cycle_finished_utc`.
- Auxiliary Modbus evidence reads occur only at canonical cycle boundaries.
- Reset-on-read MIN/MAX register ranges are not read.
- Read-only evidence includes KWH IN/OUT, CONNECTED A/B/C, ERROR, and WARNING.
- CT configuration evidence uses a separate read-only Telnet path.
- SCOPE waveform acquisition is separate from canonical Modbus measurements.

## Scientific invariants

- No Modbus write path.
- No smoothing, averaging, interpolation, resampling, or gap filling.
- No synthetic samples or sign correction.
- No waveform reconstruction.
- Invalid or non-finite SCOPE captures fail closed.
- SCOPE-derived instantaneous power does not replace canonical Modbus P.
- Browser history is not the recording authority.
- Credentials are runtime-only and are not stored.

## Negative-Condition Monitor

v0.4.17 monitors Phase A/B/C for `P < 0` only. PF is canonical display, not a separate direction trigger; TOTAL is excluded. The threshold is exactly `0.0` with no epsilon, hysteresis, debounce, rounding, or inferred transitions.

```text
NEGATIVE_START: previous P >= 0 and current P <  0
NEGATIVE_END:   previous P <  0 and current P >= 0
```

The first active selected phase starts one recording; overlapping conditions share it. The monitor returns to `WAITING` after all selected phases clear. A continuity break prevents an exact crossing claim and records boundary evidence such as `NEGATIVE_PRESENT_AFTER_GAP` or `NEGATIVE_PRESENT_AFTER_RECONNECT`. Manual STOP during an active condition enters `WAITING_FOR_CLEAR` and suppresses automatic restart for the same event.

## History and P-Q Density

The browser stores up to 10 minutes of exact canonical history per Emonio. Display windows are 30 s, 1 min, 2 min, 5 min, and 10 min.

The P-Q Density view uses exact samples from the selected window and a deterministic 32 x 32 grid. Density occupancy is not quadrant authority.

The exact-sample Inspector displays four decimal places and keeps each value with its unit on one non-wrapping line. Its columns adapt responsively without reducing precision or splitting numbers. COPY keeps the exact stored numeric representation.

## SCOPE

SCOPE is independent from canonical Modbus measurements. Instantaneous phase power for visualization is:

```text
p[k] = u[k] * i[k]
```

This value is visualization evidence only.

## Requirements

- Python >= 3.10
- `aiohttp==3.14.3`
- `yarl==1.24.2`

## Install and start

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install -e '.[dev]'
./start-emonio-viewer.sh
```

Default server binding: `127.0.0.1`.

## Verification

```bash
./tools/ari-emonio-acceptance.sh
```

Focused local verification: **v0.4.33** (software-only).

```text
Version identity and release checks:  24 PASS
Versioned static namespace/header:     2 PASS
Affected frontend regression tests:  136 PASS
Playwright browser acceptance tests:   4 PASS
```

The testing acceptance workflow also verifies the protected Modbus, measurement, acquisition, RuntimeEventBus, RuntimeStore, and SCOPE paths against the trusted pre-monitor baseline.

## References

- [ARI_EMONIO_VIEWER_TECHNICAL_OVERVIEW.md](ARI_EMONIO_VIEWER_TECHNICAL_OVERVIEW.md)
- [ARI Electrical Visualization Standard](docs/ARI_ELECTRICAL_VISUALIZATION_STANDARD.md)
- [SECURITY.md](SECURITY.md)
- [CONTRIBUTING.md](CONTRIBUTING.md)
- Source-available software: [LICENSE](LICENSE)
