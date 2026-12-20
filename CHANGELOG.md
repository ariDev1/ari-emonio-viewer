# Changelog

## [0.4.33] - 2026-12-20

### Added

- Added and applied the ARI Electrical Visualization Standard across Dark, Light, and Instrument themes.
- Added reusable electrical quantity, active-power direction, phase, and unavailable-measurement theme tokens.
- Added channel marker shapes for phase and Total history series.
- Added the reusable visualization standard document at `docs/ARI_ELECTRICAL_VISUALIZATION_STANDARD.md`.

### Changed

- Applied consistent quantity colors to measurement panels, animated bars, numeric values, power-flow text, quadrant vectors, quadrant numerical summaries, history inspector values, dense P-Q cells, SCOPE traces, and control-history P(t) points.
- Replaced permanent red/green phase and Total identification colors with non-directional channel colors and a neutral Total series.
- Kept reactive power amber/yellow for both positive and negative values while preserving signed values and electrical interpretation.
- Added explicit direction symbols and reference-source wording to active-power direction indicators.
- Updated SCOPE encoding so quantity uses color and phase identity uses line style.
- Updated the exact sample inspector to keep each numerical value and unit on one non-wrapping line with a responsive column layout and no reduction in precision.
- Updated the viewer version to `0.4.33` and aligned package, version API, Viewer header, static asset namespace, and launcher cache-busting query.

### Preserved

- Canonical measurement values, signs, precision, units, quadrant definitions, and energy semantics.
- Device communication, Modbus registers and decoding, acquisition scheduling, backend calculations, databases, recordings, triggers, control functions, and public APIs.
- Four-decimal inspector display and exact canonical clipboard export.
- Existing invalid, stale, unavailable, reduced-motion, and responsive behavior.
