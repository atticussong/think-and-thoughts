"""Active ultrasonic FMCW transceiver, high-pass noise rejection, and differential echo profiling.

Designed to work identically on:
1. Phase-0 Windows/macOS/Linux laptop soundcards at 48 kHz (WASAPI / CoreAudio / ALSA)
2. Phase-1 Seeed XIAO ESP32S3 clock-locked full-duplex I2S streams at 50 kHz
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np
from scipy import signal


@dataclass(frozen=True)
class FMCWConfig:
    """Physical parameters for near-field eyewear-to-mouth FMCW ultrasonic sensing."""

    sample_rate: int = 48000
    f_start: float = 18000.0
    f_end: float = 22000.0
    chirp_duration: float = 0.010  # 10 ms per chirp -> 100 fps mouth kinematics
    highpass_cutoff: float = 17200.0
    filter_order: int = 8
    min_range_m: float = 0.020  # 2.0 cm (below lower glasses rim)
    max_range_m: float = 0.180  # 18.0 cm (covers upper lip, oral aperture, lower jaw)
    speed_of_sound: float = 343.0

    def __post_init__(self) -> None:
        nyquist = 0.5 * self.sample_rate
        if self.f_end >= nyquist:
            raise ValueError(
                f"f_end ({self.f_end} Hz) must be strictly below Nyquist ({nyquist} Hz). "
                "Ensure audio device is running at >= 48 kHz (disable 16 kHz hands-free mode)."
            )
        if self.highpass_cutoff >= self.f_start:
            raise ValueError("highpass_cutoff must be below f_start.")

    @property
    def frame_samples(self) -> int:
        return int(round(self.sample_rate * self.chirp_duration))

    @property
    def bandwidth(self) -> float:
        return self.f_end - self.f_start


class FMCWProcessor:
    """Analytic matched-filter FMCW sonar processor with 1st-order differential clutter removal."""

    def __init__(self, config: FMCWConfig | None = None) -> None:
        self.config = config or FMCWConfig()
        self._sos = signal.butter(
            self.config.filter_order,
            self.config.highpass_cutoff,
            btype="highpass",
            fs=self.config.sample_rate,
            output="sos",
        )
        self._stream_zi = signal.sosfilt_zi(self._sos) * 0.0

        self.tx_chirp_real, self._analytic_ref_conj_fft = self._build_reference_chirp()
        self.roi_bins, self.range_axis_m = self._compute_roi_bins()
        self._prev_echo_frame: np.ndarray | None = None

    def _build_reference_chirp(self) -> tuple[np.ndarray, np.ndarray]:
        """Build Hanning-tapered real TX chirp and complex analytic FFT template.

        Using a complex analytic reference exp(j * phi(t)) yields a smooth Hilbert
        range envelope without 20 kHz carrier fringes while eliminating audible
        frame-boundary clicks.
        """
        n = self.config.frame_samples
        t = np.arange(n, dtype=np.float64) / self.config.sample_rate
        k_slope = self.config.bandwidth / (2.0 * self.config.chirp_duration)
        phase = 2.0 * np.pi * (self.config.f_start * t + k_slope * (t**2))
        window = np.hanning(n)

        tx_real = (window * np.cos(phase)).astype(np.float64)
        analytic_ref = window * np.exp(1j * phase)
        analytic_ref_conj_fft = np.conj(np.fft.fft(analytic_ref))
        return tx_real, analytic_ref_conj_fft

    def _compute_roi_bins(self) -> tuple[np.ndarray, np.ndarray]:
        """Map sample lag indices to one-way acoustic reflection range d = c * tau / 2."""
        n = self.config.frame_samples
        lags = np.arange(n, dtype=np.float64)
        ranges_m = (lags * self.config.speed_of_sound) / (2.0 * self.config.sample_rate)
        mask = (ranges_m >= self.config.min_range_m) & (ranges_m <= self.config.max_range_m)
        bins = np.nonzero(mask)[0]
        return bins, ranges_m[bins]

    def generate_tx_stream(self, num_frames: int, amplitude: float = 0.35) -> np.ndarray:
        """Tile periodic Hanning-windowed FMCW chirps for continuous clutch-held transmission."""
        if not 0.0 < amplitude <= 1.0:
            raise ValueError("amplitude must be in (0.0, 1.0].")
        return np.tile(self.tx_chirp_real * amplitude, num_frames)

    def reset_stream_state(self) -> None:
        """Reset streaming IIR filter state and previous echo frame on clutch release."""
        self._stream_zi = signal.sosfilt_zi(self._sos) * 0.0
        self._prev_echo_frame = None

    def highpass_filter(self, rx_signal: np.ndarray, streaming: bool = False) -> np.ndarray:
        """Reject <17.2 kHz human speech, music, subway rumble, and breathing noise."""
        x = np.asarray(rx_signal, dtype=np.float64)
        if streaming:
            filtered, self._stream_zi = signal.sosfilt(self._sos, x, zi=self._stream_zi)
            return filtered
        if x.shape[-1] > 3 * (self.config.filter_order + 1):
            return signal.sosfiltfilt(self._sos, x, axis=-1)
        return signal.sosfilt(self._sos, x, axis=-1)

    def compute_complex_echo_profile(
        self, rx_signal: np.ndarray, streaming: bool = False
    ) -> np.ndarray:
        """Compute complex pulse-compressed range profile [num_frames, num_roi_bins]."""
        n = self.config.frame_samples
        filtered = self.highpass_filter(rx_signal, streaming=streaming)
        usable = (filtered.size // n) * n
        if usable == 0:
            raise ValueError(f"rx_signal shorter than one chirp frame ({n} samples).")
        frames = filtered[:usable].reshape(-1, n)

        rx_fft = np.fft.fft(frames, axis=1)
        compressed = np.fft.ifft(rx_fft * self._analytic_ref_conj_fft[None, :], axis=1)
        return compressed[:, self.roi_bins]

    def compute_echo_profile(
        self, rx_signal: np.ndarray, streaming: bool = False
    ) -> np.ndarray:
        """Compute magnitude range profile E(t, d) in shape [num_frames, num_roi_bins]."""
        return np.abs(self.compute_complex_echo_profile(rx_signal, streaming=streaming))

    def compute_differential_profile(
        self, echo_profile: np.ndarray, stateful: bool = False
    ) -> np.ndarray:
        """Compute 1st-order temporal difference dE(t, d) = E(t, d) - E(t-1, d).

        When passed a complex echo profile C(t, d) from `compute_complex_echo_profile`,
        this performs Coherent MTI (Moving Target Indicator) subtraction, returning the
        complex difference whose magnitude peaks directly at the true moving lip range
        while cancelling 100% of static zero-Doppler frame/facial clutter.
        """
        e = np.asarray(echo_profile)
        if e.ndim != 2:
            raise ValueError("echo_profile must have shape [num_frames, num_roi_bins].")

        diff = np.zeros_like(e)
        if stateful:
            prev = self._prev_echo_frame if self._prev_echo_frame is not None else e[0]
            diff[0] = e[0] - prev
            if e.shape[0] > 1:
                diff[1:] = e[1:] - e[:-1]
            self._prev_echo_frame = e[-1].copy()
        else:
            if e.shape[0] > 1:
                diff[1:] = e[1:] - e[:-1]
        return diff

    def compute_mti_profile(
        self, rx_signal: np.ndarray, streaming: bool = False
    ) -> np.ndarray:
        """Compute coherent complex MTI magnitude |C(t, d) - C(t-1, d)| [num_frames, num_roi_bins]."""
        complex_echo = self.compute_complex_echo_profile(rx_signal, streaming=streaming)
        return np.abs(self.compute_differential_profile(complex_echo, stateful=streaming))


def _fractional_delay(x: np.ndarray, delay_samples: np.ndarray) -> np.ndarray:
    """Apply time-varying fractional sample delay via linear interpolation for sonar simulation."""
    idx = np.arange(x.size, dtype=np.float64) - delay_samples
    valid = (idx >= 0.0) & (idx < x.size - 1)
    idx_clipped = np.clip(idx, 0.0, x.size - 2.0)
    i0 = idx_clipped.astype(np.int64)
    frac = idx_clipped - i0
    y = (1.0 - frac) * x[i0] + frac * x[i0 + 1]
    return np.where(valid, y, 0.0)


def simulate_mouth_echo_stream(
    processor: FMCWProcessor,
    lip_ranges_m: np.ndarray,
    ambient_noise_snr_db: float | None = -35.0,
    static_clutter_gain: float = 8.0,
    slip_at_frame: int | None = None,
    slip_offset_m: float = 0.004,
    seed: int = 42,
) -> dict[str, np.ndarray]:
    """Simulate realistic eyewear ultrasonic reflections with direct leakage, mouth motion, and loud <4kHz noise.

    Args:
        processor: Configured FMCWProcessor.
        lip_ranges_m: Per-frame target mouth reflector distance [num_frames] in meters.
        ambient_noise_snr_db: SNR of ultrasonic lip echo relative to loud audible (<4 kHz)
            speech/cafe noise. E.g. -35 dB means audible noise is ~56x stronger than lip echo.
        static_clutter_gain: Relative amplitude of static frame/cheek reflection vs dynamic lip echo.
        slip_at_frame: Optional frame index where glasses slip down nose bridge by `slip_offset_m`.
        slip_offset_m: Static distance shift in meters after nose slippage.
        seed: RNG seed for reproducibility.
    """
    cfg = processor.config
    num_frames = int(lip_ranges_m.size)
    n = cfg.frame_samples
    total_samples = num_frames * n

    tx = processor.generate_tx_stream(num_frames, amplitude=0.5)

    # Upsample per-frame lip distance smoothly to sample rate
    frame_centers = (np.arange(num_frames) + 0.5) * n
    sample_idx = np.arange(total_samples, dtype=np.float64)
    lip_r_samples = np.interp(sample_idx, frame_centers, lip_ranges_m)

    # Static cheek/nose reflector at 4.5 cm (with optional step slippage)
    static_r_samples = np.full(total_samples, 0.045, dtype=np.float64)
    if slip_at_frame is not None and 0 <= slip_at_frame < num_frames:
        slip_sample = slip_at_frame * n
        static_r_samples[slip_sample:] += slip_offset_m
        lip_r_samples[slip_sample:] += slip_offset_m

    # Direct acoustic coupling along glasses rim (~1.2 cm, outside 2-18 cm ROI)
    direct_delay = (2.0 * 0.012 / cfg.speed_of_sound) * cfg.sample_rate
    static_delay = (2.0 * static_r_samples / cfg.speed_of_sound) * cfg.sample_rate
    lip_delay = (2.0 * lip_r_samples / cfg.speed_of_sound) * cfg.sample_rate

    lip_echo = 0.08 * _fractional_delay(tx, lip_delay)
    static_clutter = (0.08 * static_clutter_gain) * _fractional_delay(tx, static_delay)
    direct_leakage = 0.60 * _fractional_delay(tx, np.full(total_samples, direct_delay))

    rx_clean = direct_leakage + static_clutter + lip_echo

    rng = np.random.default_rng(seed)
    audible_noise = np.zeros(total_samples, dtype=np.float64)
    if ambient_noise_snr_db is not None:
        # Synthesize loud < 4 kHz cafe speech + music rumble
        white = rng.standard_normal(total_samples)
        lp_sos = signal.butter(6, 4000.0, btype="lowpass", fs=cfg.sample_rate, output="sos")
        band_limited = signal.sosfilt(lp_sos, white)
        t = sample_idx / cfg.sample_rate
        tonal_talk = (
            0.6 * np.sin(2.0 * np.pi * 220.0 * t)
            + 0.4 * np.sin(2.0 * np.pi * 880.0 * t)
            + band_limited
        )
        lip_rms = np.sqrt(np.mean(lip_echo**2)) + 1e-12
        noise_rms_target = lip_rms * (10.0 ** (-ambient_noise_snr_db / 20.0))
        audible_noise = tonal_talk * (noise_rms_target / (np.sqrt(np.mean(tonal_talk**2)) + 1e-12))

    # Faint broadband thermal mic noise floor
    thermal = rng.normal(0.0, 1e-4, size=total_samples)
    rx_noisy = rx_clean + audible_noise + thermal

    return {
        "tx": tx,
        "rx_noisy": rx_noisy,
        "rx_clean": rx_clean,
        "lip_echo": lip_echo,
        "audible_noise": audible_noise,
        "lip_ranges_m": lip_ranges_m,
    }
