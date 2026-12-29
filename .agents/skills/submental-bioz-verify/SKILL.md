---
name: submental-bioz-verify
description: >-
  Use this skill whenever modifying submental 4-wire bio-impedance DSP,
  tetrapolar electrode pairings, cross-session shift calibration, IMU walking/swallow
  gating, ESP32-S3 EIT firmware, or hardware wiring documentation.
---

# Submental Bio-Impedance Verification & Sync Runbook

Follow these verification steps before finalizing any changes to DSP, electrode geometry, firmware, or wiring docs.

## 1. Check Lead-Field Reciprocity & Conditioning
When modifying `DEFAULT_ELECTRODE_COORDS_MM`, `DEFAULT_TETRAPOLAR_PAIRS`, or `SpatialShiftAdapter`:
1. Inspect the singular value spectrum of the shifted sensitivity matrix `J_shift` across non-SIL articulatory clusters.
2. Watch for **Geselowitz reciprocity duplicates**: swapping drive `(A, B)` and sense `(C, D)` to `(C, D)` and `(A, B)` yields identical sensitivity rows (`singular value -> 0`), wasting a time-division slot and amplifying noise under ridge inversion `||I + W_res||_2`.
3. Prefer shared spatial `C x C` linear operators across `[dR, dX]` for `< 10 s` few-shot calibration; avoid high-dimensional nonlinear basis + bias expansions on `<= 5` calibration phrases, which overfit noise.

## 2. Check Adaptive IMU Filter Decoupling & Spectral Resonance
When modifying `MotionSwallowGate` or walking simulation tests:
1. Ensure swallow surges (`cm_amp`, 25th-percentile channel floor, and sign coherence) are masked **before** updating adaptive filter weights.
2. Update RLS weights on **causal high-pass (zero-mean AC)** IMU and Bio-Z streams so positive-mean speech activations (`+2..5 Ω`) do not cross-correlate with step-phase DC baseline offsets, while applying learned weights to baseline-referenced IMU taps.
3. Verify test utterance sequences are **aperiodic**: never repeat fixed-length syllable loops whose fundamental period matches walking cadence (`1.5–2.2 Hz`) within `< 1 / T_utterance` (Rayleigh resolution limit).

## 3. Cross-Check Firmware & Wiring Documentation Sync
Whenever changing hardware modules (e.g., internal ESP32-S3 LEDC carrier vs. external `AD9833` SPI DDS, or mux addressing) or packet structs:
1. Verify GPIO pin numbers in `docs/hardware_bom_and_wiring.md` match `#define PIN_*` in `firmware/esp32s3_submental_eit/main/submental_eit_node.c` (or document distinct build modes explicitly).
2. Verify `submental_eit_packet_t` byte layout (`54` bytes, `<HBBI16h6hH`, `CRC16-CCITT`) matches `PACKET_FORMAT` in `tools/phase0_submental_bench.py`.

## 4. Run Full Test & Ablation Suite
Execute both validation commands from the repository root:
```bash
.venv/bin/pytest -v
.venv/bin/python tools/phase0_submental_bench.py --simulate
```
Confirm all unit tests pass and verify printed ablation metrics match `docs/algorithm_and_ablation_spec.md`.
