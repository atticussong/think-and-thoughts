"""Physics and signal-processing unit tests for FMCW ultrasonic mouth-echo sensing."""

from __future__ import annotations

import numpy as np
import pytest

from echointent.dsp.fmcw import FMCWConfig, FMCWProcessor, simulate_mouth_echo_stream


def test_nyquist_guardrail_rejects_16khz_bluetooth_voice_rate() -> None:
    """Ensure accidental 16 kHz hands-free audio rate fails loudly instead of aliasing."""
    with pytest.raises(ValueError, match="Nyquist"):
        FMCWConfig(sample_rate=16000, f_start=18000.0, f_end=22000.0)


def test_hanning_chirp_spectrum_confined_to_ultrasonic_band() -> None:
    """Verify TX chirp leaks negligible audible (<15 kHz) energy so it produces no clicks."""
    cfg = FMCWConfig(sample_rate=48000, f_start=18000.0, f_end=22000.0, chirp_duration=0.010)
    proc = FMCWProcessor(cfg)

    stream = proc.generate_tx_stream(num_frames=20, amplitude=0.5)
    freqs = np.fft.rfftfreq(stream.size, d=1.0 / cfg.sample_rate)
    power = np.abs(np.fft.rfft(stream)) ** 2

    audible_power = float(np.sum(power[freqs < 15000.0]))
    ultrasonic_power = float(np.sum(power[(freqs >= 17500.0) & (freqs <= 22500.0)]))
    leakage_ratio_db = 10.0 * np.log10((audible_power + 1e-18) / ultrasonic_power)
    assert leakage_ratio_db < -45.0


def test_range_tracking_and_40db_audible_noise_immunity() -> None:
    """Verify differential echo profile stays >0.98 correlated under +40 dB loud <4kHz noise."""
    cfg = FMCWConfig(sample_rate=48000, f_start=18000.0, f_end=22000.0)
    proc = FMCWProcessor(cfg)

    num_frames = 60
    t = np.arange(num_frames) * cfg.chirp_duration
    lip_ranges = 0.055 + 0.018 * np.sin(2.0 * np.pi * 2.5 * t) ** 2  # 5.5 cm -> 7.3 cm

    clean_sim = simulate_mouth_echo_stream(
        proc, lip_ranges_m=lip_ranges, ambient_noise_snr_db=None, static_clutter_gain=6.0
    )
    noisy_sim = simulate_mouth_echo_stream(
        proc, lip_ranges_m=lip_ranges, ambient_noise_snr_db=-40.0, static_clutter_gain=6.0
    )

    diff_clean = proc.compute_mti_profile(clean_sim["rx_clean"])
    diff_noisy = proc.compute_mti_profile(noisy_sim["rx_noisy"])

    corr = float(np.corrcoef(diff_clean[2:].ravel(), diff_noisy[2:].ravel())[0, 1])
    assert corr > 0.98

    # Verify coherent MTI range-bin peak tracks active lip movement within < 8 mm
    peak_frame = int(np.argmax(np.max(diff_noisy[5:], axis=1))) + 5
    detected_range_m = float(proc.range_axis_m[int(np.argmax(diff_noisy[peak_frame]))])
    assert abs(detected_range_m - float(lip_ranges[peak_frame])) < 0.008


def test_differential_profile_cancels_static_nose_slippage() -> None:
    """Verify static clutter and post-slippage steady offset vanish in 1st-order difference."""
    proc = FMCWProcessor(FMCWConfig(sample_rate=48000))
    stationary_lips = np.full(50, 0.062, dtype=np.float64)

    sim = simulate_mouth_echo_stream(
        proc,
        lip_ranges_m=stationary_lips,
        ambient_noise_snr_db=None,
        static_clutter_gain=10.0,
        slip_at_frame=25,
        slip_offset_m=0.004,
    )

    echo = proc.compute_echo_profile(sim["rx_clean"])
    diff = np.abs(proc.compute_differential_profile(echo))

    # Well after the frame-25 slip transient settles, differential clutter returns near zero
    steady_post_slip_max = float(np.max(diff[30:]))
    raw_echo_max = float(np.max(echo[30:]))
    assert steady_post_slip_max < 0.01 * raw_echo_max
