"""Physics and DSP unit tests for 4-wire tetrapolar submental bio-impedance and IMU swallow/walking gating."""

from __future__ import annotations

import numpy as np
import pytest

from echointent.decoder.viseme_lattice import SubmentalPrototypeEncoder, VisemeCluster
from echointent.dsp.bioimpedance import (
    BioImpedanceConfig,
    LockInIQDemodulator,
    MotionSwallowGate,
    SubmentalPhantomSimulator,
)


def test_iec60601_current_safety_guard() -> None:
    """Reject excitation configurations exceeding 100 uA RMS safety bound or sub-10kHz nerve-stimulation band."""
    with pytest.raises(ValueError, match="IEC 60601-1"):
        BioImpedanceConfig(drive_current_ua_rms=120.0)

    with pytest.raises(ValueError, match="10 kHz"):
        BioImpedanceConfig(carrier_freq_hz=2_000.0)


def test_lock_in_iq_accuracy_under_mains_hum_and_noise() -> None:
    """Digital lock-in demodulator recovers exact R + jX despite massive +35 dB 50 Hz mains interference."""
    cfg = BioImpedanceConfig()
    demod = LockInIQDemodulator(cfg)
    rng = np.random.default_rng(123)

    target_z = np.array([[54.5 - 11.2j] * cfg.num_channels], dtype=np.complex128)
    n = np.arange(cfg.samples_per_slot, dtype=np.float64)
    phase = 2.0 * np.pi * cfg.carrier_freq_hz * n / cfg.sample_rate
    scale = cfg.amp_gain * cfg.drive_current_amp_peak

    carrier = scale * (
        target_z.real[:, :, None] * np.cos(phase)[None, None, :]
        - target_z.imag[:, :, None] * np.sin(phase)[None, None, :]
    )
    # Inject +35 dB 50 Hz power-line hum + realistic 10 uV input-referred wideband noise (* 20x gain = 0.2 mV)
    mains_hum = 50.0 * scale * 50.0 * np.sin(2.0 * np.pi * 50.0 * n / cfg.sample_rate)[None, None, :]
    noisy_slots = carrier + mains_hum + rng.normal(0.0, 0.0002, size=carrier.shape)

    recovered = demod.demodulate_slots(noisy_slots)
    assert np.max(np.abs(recovered.real - 54.5)) < 0.15
    assert np.max(np.abs(recovered.imag - (-11.2))) < 0.15


def test_four_wire_kelvin_sweat_immunity_vs_two_wire() -> None:
    """87.5% sweat drop in Z_skin (12 kOhm -> 1.5 kOhm) leaves 4-wire dZ intact (r > 0.985) while breaking 2-wire."""
    sim = SubmentalPhantomSimulator()
    demod = LockInIQDemodulator(sim.config)

    z_true, _, _ = sim.simulate_utterance(
        (VisemeCluster.ALVEOLAR, VisemeCluster.PALATAL, VisemeCluster.VELAR),
        frames_per_viseme=6,
        feature_noise_ohm=0.01,
        seed=42,
    )
    t_steps = z_true.shape[0]

    dry_slots, _ = sim.synthesize_raw_carrier_slots(
        z_true, skin_contact_ohm=12_000.0, noise_std_uv=4.0, seed=10
    )
    dry_4w = LockInIQDemodulator.extract_dynamic_features(demod.demodulate_slots(dry_slots))[:, :8]

    t_norm = np.linspace(0.0, 1.0, t_steps)[:, None]
    asym = np.array([[1.0, 0.82, 1.08, 0.76, 0.94, 0.79, 1.03, 0.72]])
    sweat_skin = (12_000.0 - 10_500.0 / (1.0 + np.exp(-12.0 * (t_norm - 0.5)))) * asym

    sweat_slots, sweat_2w = sim.synthesize_raw_carrier_slots(
        z_true, skin_contact_ohm=sweat_skin, noise_std_uv=4.0, seed=20
    )
    sweat_4w = LockInIQDemodulator.extract_dynamic_features(demod.demodulate_slots(sweat_slots))[:, :8]
    sweat_2w_dyn = sweat_2w - np.median(sweat_2w[:8], axis=0, keepdims=True)

    r_4wire = float(np.corrcoef(dry_4w.ravel(), sweat_4w.ravel())[0, 1])
    r_2wire = float(np.corrcoef(dry_4w.ravel(), sweat_2w_dyn.ravel())[0, 1])

    assert r_4wire > 0.985
    assert abs(r_2wire) < 0.35


def test_closed_mouth_internal_tongue_separability() -> None:
    """Closed-mouth internal tongue clusters (ALVEOLAR, PALATAL, VELAR) are cleanly resolved (> 95%)."""
    sim = SubmentalPhantomSimulator()
    centroids = {c: sim.cluster_delta_z(c) for c in VisemeCluster}
    encoder = SubmentalPrototypeEncoder.from_canonical_centroids(centroids)

    targets = (VisemeCluster.ALVEOLAR, VisemeCluster.PALATAL, VisemeCluster.VELAR) * 5
    z_mat, _, labels = sim.simulate_utterance(targets, frames_per_viseme=5, feature_noise_ohm=0.20, seed=55)
    feats = LockInIQDemodulator.extract_dynamic_features(z_mat)
    lattice = encoder.predict_lattice(feats)

    active = labels != int(VisemeCluster.SIL)
    preds = np.argmax(lattice[active], axis=1)
    acc = float(np.mean(preds == labels[active]))
    assert acc > 0.95


def test_imu_walking_suppression_and_swallow_veto() -> None:
    """MotionSwallowGate suppresses 1.8 Hz walking interference and vetoes mid-utterance swallowing."""
    sim = SubmentalPhantomSimulator()
    gate = MotionSwallowGate()
    rng = np.random.default_rng(42)
    non_sil = list(VisemeCluster)[1:]
    seq = tuple(
        VisemeCluster(int(x))
        for _ in range(4)
        for x in rng.permutation(non_sil)
    )

    z_clean, _, _ = sim.simulate_utterance(seq, frames_per_viseme=5, feature_noise_ohm=0.05, seed=99)
    z_corrupt, imu_walk, _ = sim.simulate_utterance(
        seq,
        frames_per_viseme=5,
        walking_cadence_hz=1.8,
        inject_swallow_at_frame=35,
        feature_noise_ohm=0.05,
        seed=99,
    )

    h_ref = LockInIQDemodulator.extract_dynamic_features(z_clean)
    h_corrupt = LockInIQDemodulator.extract_dynamic_features(z_corrupt)
    gated = gate.process(h_corrupt, imu_frames=imu_walk)

    # Swallow surge around frame 35 must be flagged and zeroed out
    assert bool(gated.swallow_mask[35]) is True
    assert np.allclose(gated.clean_features[35], 0.0)
    # Non-swallow frames after 1.5 gait cycles of causal RLS convergence (t >= 90) must cut walking RMSE >50%
    eval_slice = slice(90, h_ref.shape[0])
    assert not np.any(gated.swallow_mask[eval_slice])
    raw_rmse = float(np.sqrt(np.mean((h_corrupt[eval_slice] - h_ref[eval_slice]) ** 2)))
    clean_rmse = float(np.sqrt(np.mean((gated.clean_features[eval_slice] - h_ref[eval_slice]) ** 2)))
    assert clean_rmse < 0.50 * raw_rmse


def test_lead_off_open_electrode_detection() -> None:
    """Detached electrode exceeding 65 kOhm loop impedance is flagged immediately."""
    cfg = BioImpedanceConfig(drive_current_ua_rms=40.0, lead_off_max_loop_ohm=65_000.0)
    demod = LockInIQDemodulator(cfg)
    # 40 uA * 18 kOhm = 0.72 V (normal); 40 uA * 85 kOhm = 3.40 V (open lead / compliance rail)
    loop_v = np.array([[0.72, 0.68, 3.40, 0.75, 0.70, 0.71, 0.74, 3.30]])
    flags = demod.detect_lead_off(loop_v)
    expected = np.array([[False, False, True, False, False, False, False, True]])
    assert np.array_equal(flags, expected)
