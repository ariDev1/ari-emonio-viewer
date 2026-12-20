# ARI Electrical Visualization Standard

This document defines the shared presentation rules for electrical measurements
in ARI measurement applications. It applies to the ARI Emonio Viewer reference
implementation and is intended for reuse by ARI SOFAR Monitor and future ARI
instruments.

The standard affects presentation only. It does not change device
communication, decoding, acquisition, electrical calculations, recordings,
databases, triggers, control functions, or public API contracts.

## 1. Reference source and power direction

Active power direction is defined relative to the instrument's defined
reference source and assumes verified measurement semantics and correct meter
orientation.

| Active power state | Meaning | Color role |
|---|---|---|
| Positive `P > 0` | Active energy is supplied by the defined reference source. | Red |
| Negative `P < 0` | Active energy is returned toward the defined reference source. | Green |
| Zero `P = 0` | Active power is zero. | Neutral |
| Unavailable or invalid | No valid active-power measurement is present. | Muted neutral |

At a verified grid point of common coupling (PCC), this convention corresponds
to import and export direction. It is not a billing statement. Actual billing
depends on the metering arrangement and tariff. Do not infer electricity costs
from internal electrical measurements.

Do not display a missing value as zero. Do not treat a displayed rounded zero
as proof of physical zero: sign state and classification must use the original
raw value.

## 2. Electrical color semantics

| Quantity | Semantic token | Color |
|---|---|---|
| Voltage `U` | `--electrical-voltage` | Cyan / light blue |
| Current `I` | `--electrical-current` | Turquoise |
| Forward active power `P` | `--electrical-active-forward` | Red |
| Reverse active power `P` | `--electrical-active-reverse` | Green |
| Zero active power `P` | `--electrical-active-zero` | Neutral |
| Reactive power `Q` | `--electrical-reactive` | Amber / yellow |
| Apparent power `S` | `--electrical-apparent` | Neutral silver / gray |
| Power factor `PF` | `--electrical-pf` | Neutral |
| Frequency `f` | `--electrical-frequency` | Neutral |
| Unavailable measurement | `--electrical-unavailable` | Muted neutral |

Reactive power never uses the active-power red/green convention. Positive and
negative reactive power both remain amber/yellow. The signed numeric value,
the signed center-origin bar direction, and the axis labels preserve the
electrical polarity.

## 3. Theme token definitions

The Emonio Viewer implements the standard as CSS custom properties in
`frontend/css/base.css`. All three themes define the same token names; only
the values change to preserve contrast and instrument appearance.

- Dark theme: `:root`
- Light theme: `:root[data-theme="light"]`
- Instrument theme: `:root[data-theme="instrument"]`

Required tokens:

```text
--electrical-voltage
--electrical-current
--electrical-active-forward
--electrical-active-reverse
--electrical-active-zero
--electrical-reactive
--electrical-apparent
--electrical-pf
--electrical-frequency
--electrical-unavailable
--phase-a
--phase-b
--phase-c
--phase-t
--plot-p
--plot-q
--plot-angle
```

`--plot-p` and `--plot-q` are presentation aliases that resolve to the
electrical semantic tokens. `--plot-angle` uses the neutral derived-value
color. Operational state tokens (`--good`, `--warning`, `--danger`,
`--accent`) keep their established meaning for status areas, diagnostics,
recording state, and user-interface actions. Do not use them as substitutes
for electrical quantity tokens.

## 4. Phase and Total identification

Measurement channels use distinct identification colors that are separate from
directional active-power colors. Red and green are not permanent phase or
Total identification colors.

| Channel | Color family | History marker |
|---|---|---|
| Phase A | Cyan / blue | Circle |
| Phase B | Violet | Square |
| Phase C | Pink / magenta | Diamond |
| Total | Neutral white / silver / gray | Larger ring |

Channel identity is also carried by text labels (`A`, `B`, `C`, `TOTAL`) and
markers or line styles where applicable. In SCOPE waveforms, quantity is
encoded by color (`U` voltage, `I` current, `P` derived neutral) and phase
identity by line style (A solid, B dashed, C dotted). This keeps channel
identity and directional power coloring separate.

The zero-centered signed active-power axis remains unchanged. Directional
indicators in the status header include a textual symbol (`+`, `−`, `·`) and
an accessible label in addition to color. Accessible labels name the reference
source convention explicitly.

## 5. Signed numerical presentation

- Preserve the original measured sign and exact canonical value.
- Preserve the established measurement precision and units.
- Format positive active and reactive values with an explicit `+` prefix.
- Keep the signed center-origin layout for signed P, Q, PF bars.
- Use direction colors for `P` values: red for positive, green for negative,
  neutral for exact zero.
- Use amber/yellow for both positive and negative `Q` values.
- Use muted neutral for missing, non-finite, invalid, or stale indications.
- Do not silently invert, normalize, round into zero, or reinterpret values.

The exact stored sample inspector displays the existing four-decimal
presentation together with the unit on a single non-wrapping line while
clipboard export keeps the original canonical value. The inspector changes its
column layout responsively instead of reducing precision or splitting numbers.
Missing samples remain `—` or `INVALID` according to the existing contract and
are never converted to `0`.

The numerical power-vector summary below the four-quadrant diagram uses the
same established colors: active power `P` is directional red/green/neutral,
reactive power `Q` is amber for either sign, apparent power and derived
magnitude/angle use neutral tones, `PF` is neutral, and unavailable values use
muted neutral.

## 6. Charts, vector diagrams, and status areas

- Active and reactive history plots keep the signed zero-centered axis and
  discrete exact sample points. Series color identifies the channel; sign and
  direction are shown by position, signed values, and axis labels.
- Total history is neutral. Phase A/B/C remain distinguishable by color and
  marker shape.
- The four-quadrant power vector diagram keeps equal axis scales, original
  signs, and canonical quadrant definitions. The horizontal active-power
  component uses directional red/green/neutral colors. The vertical reactive
  component remains amber/yellow for both signs. The resultant vector uses the
  selected channel color; the angle annotation uses the neutral derived color.
- The P-Q density view preserves exact occupancy counts and signed P/Q axes.
  Cells use the selected channel color.
- Operational status, diagnostics, recording state, and control alarms may
  retain status colors in their own clearly separated areas. They must not be
  mixed into electrical measurement value encoding.

## 7. Measurement quality and availability

Maintain explicit distinction between:

- finite measured values, including exact zero;
- missing, non-finite, or invalid values;
- stale measurements, which retain the last value but are visibly marked;
- unavailable samples.

Bars are hidden for unavailable, missing, and invalid states and dimmed while
stale. Numeric values keep their text but use muted neutral presentation for
unavailable, invalid, or stale quality states. Status and quality fields keep
their existing canonical meaning.

## 8. Rules for avoiding conflicting color meanings

1. Red and green mean active-power direction only in electrical contexts.
2. Never use red/green as permanent phase or Total identification colors.
3. Never use red/green for reactive power.
4. Keep operational status colors in separate status areas.
5. Always pair color with a text label, sign, marker, or line style.
6. A channel color must not be presented as an electrical quantity color.
7. A derived or calculated quantity must remain visibly distinct from a
   measured canonical quantity.
8. Do not infer tariffs, costs, or billing from internal measurements.
