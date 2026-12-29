"""Unit tests for cross-session submental electrode-shift residual calibration."""

from __future__ import annotations

import numpy as np

from echointent.calibration.shift_adapter import SpatialShiftAdapter
from echointent.context.snapshot import WorkspaceContext
from echointent.decoder.viseme_lattice import (
    CandidateIntent,
    ContextConditionedLatticeDecoder,
    SubmentalPrototypeEncoder,
    VisemeCluster,
)
from echointent.dsp.bioimpedance import LockInIQDemodulator, SubmentalPhantomSimulator


def test_bilateral_symmetry_balancing_corrects_unilateral_tilt() -> None:
    """Zero-shot bilateral balancing equalizes unilateral adhesive pressure tilt across mirror pairs."""
    rng = np.random.default_rng(7)
    base = rng.normal(0.0, 2.0, size=(60, 16))
    # Enforce symmetric ground-truth RMS on (CH0, CH1), then attenuate left side by 0.65 and boost right by 1.35
    base[:, 1] = base[:, 0] * 0.98
    tilted = base.copy()
    tilted[:, 0] *= 0.65
    tilted[:, 1] *= 1.35

    adapter = SpatialShiftAdapter()
    balanced = adapter.balance_bilateral_symmetry(tilted)
    rms_l = float(np.sqrt(np.mean(balanced[:, 0] ** 2)))
    rms_r = float(np.sqrt(np.mean(balanced[:, 1] ** 2)))
    assert abs(rms_l - rms_r) / max(rms_l, rms_r) < 0.05


def test_five_shot_residual_shift_recovery_and_end_to_end_decoding() -> None:
    """5-phrase (< 10 s) residual calibration cuts shift MSE >75%, recovers >=82% frame accuracy, and decodes 100% target intent."""
    sim = SubmentalPhantomSimulator()
    centroids = {c: sim.cluster_delta_z(c) for c in VisemeCluster}
    frozen_encoder = SubmentalPrototypeEncoder.from_canonical_centroids(centroids)

    shift_params = {"dx_mm": 4.5, "dy_mm": -3.0, "theta_deg": 8.0}
    calib_Anchors = [
        (VisemeCluster.BILABIAL, VisemeCluster.OPEN_VOWEL),
        (VisemeCluster.ALVEOLAR, VisemeCluster.SPREAD_VOWEL),
        (VisemeCluster.PALATAL, VisemeCluster.SPREAD_VOWEL),
        (VisemeCluster.VELAR, VisemeCluster.ROUND_VOWEL),
        (VisemeCluster.LABIODENTAL, VisemeCluster.SIBILANT),
    ]

    canon_utts: list[np.ndarray] = []
    shift_utts: list[np.ndarray] = []
    for i, seq in enumerate(calib_Anchors):
        zc, _, _ = sim.simulate_utterance(seq, frames_per_viseme=5, seed=10 + i)
        zs, _, _ = sim.simulate_utterance(seq, frames_per_viseme=6, seed=30 + i, **shift_params)
        canon_utts.append(LockInIQDemodulator.extract_dynamic_features(zc))
        shift_utts.append(LockInIQDemodulator.extract_dynamic_features(zs))

    adapter = SpatialShiftAdapter()
    report = adapter.fit_few_shot_utterances(shift_utts, canon_utts)
    assert report.num_calibration_utterances == 5
    assert report.mse_reduction_ratio > 0.75

    # Held-out utterance decoding under shifted electrode geometry
    target_cmd = CandidateIntent(
        text="把 timeout 改掉",
        romanized="ba timeout gai diao",
        action_type="refactor_symbol",
        target_symbol="DEFAULT_TIMEOUT_MS",
    )
    distractor_cmd = CandidateIntent(
        text="晚上八点买牛奶",
        romanized="wan shang ba dian mai niu nai",
        action_type="reminder_add",
    )

    z_held_shift, _, y_held = sim.simulate_utterance(
        target_cmd.visemes, frames_per_viseme=5, seed=555, **shift_params
    )
    h_raw_shift = LockInIQDemodulator.extract_dynamic_features(z_held_shift)
    h_aligned = adapter.transform(h_raw_shift)

    active = y_held != int(VisemeCluster.SIL)
    acc_raw = float(
        np.mean(np.argmax(frozen_encoder.predict_lattice(h_raw_shift)[active], axis=1) == y_held[active])
    )
    acc_aligned = float(
        np.mean(np.argmax(frozen_encoder.predict_lattice(h_aligned)[active], axis=1) == y_held[active])
    )

    assert acc_aligned > acc_raw + 0.10
    assert acc_aligned >= 0.82

    decoder = ContextConditionedLatticeDecoder()
    ctx = WorkspaceContext(symbols=("DEFAULT_TIMEOUT_MS", "timeout"))
    ranked = decoder.decode(
        frozen_encoder.predict_lattice(h_aligned), [target_cmd, distractor_cmd], ctx
    )
    assert ranked[0].candidate.text == "把 timeout 改掉"
    assert ranked[0].context_vetoed is False
