"""Submental 4-wire tetrapolar bio-impedance lock-in DSP, IMU motion/swallow gating, and Geselowitz tissue phantom simulator."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from echointent.decoder.viseme_lattice import VisemeCluster


# Symmetric 8-electrode boomerang submental FPC coordinates (x_lateral_mm, y_anteroposterior_mm)
# Left side anterior -> posterior: E0..E3; Right side anterior -> posterior: E4..E7
DEFAULT_ELECTRODE_COORDS_MM: tuple[tuple[float, float], ...] = (
    (-10.0, 10.0),   # E0 (E1 on silk) - Left anterior mentalis/genioglossus
    (-15.0, 3.5),    # E1 (E2 on silk) - Left mid-anterior mylohyoid
    (-18.0, -3.5),   # E2 (E3 on silk) - Left mid-posterior suprahyoid
    (-21.0, -10.0),  # E3 (E4 on silk) - Left posterior hyoid border
    (10.0, 10.0),    # E4 (E5 on silk) - Right anterior mentalis/genioglossus
    (15.0, 3.5),     # E5 (E6 on silk) - Right mid-anterior mylohyoid
    (18.0, -3.5),    # E6 (E7 on silk) - Right mid-posterior suprahyoid
    (21.0, -10.0),   # E7 (E8 on silk) - Right posterior hyoid border
)

# 8 tetrapolar (drive_pos, drive_neg, sense_pos, sense_neg) Kelvin channel pairings
DEFAULT_TETRAPOLAR_PAIRS: tuple[tuple[int, int, int, int], ...] = (
    (0, 3, 1, 2),  # CH0: Left longitudinal axis
    (4, 7, 5, 6),  # CH1: Right longitudinal axis (symmetric partner of CH0)
    (0, 4, 1, 5),  # CH2: Anterior mental transverse axis (alveolar tip / bilabial tension)
    (3, 7, 2, 6),  # CH3: Posterior suprahyoid transverse axis (velar dorsum retraction)
    (1, 6, 2, 5),  # CH4: Left-anterior to right-posterior diagonal (palatal blade arch)
    (5, 2, 6, 1),  # CH5: Right-anterior to left-posterior diagonal (symmetric partner of CH4)
    (0, 7, 1, 6),  # CH6: Full-span major diagonal deep penetration
    (4, 3, 5, 2),  # CH7: Full-span minor diagonal deep penetration
)


@dataclass(frozen=True)
class BioImpedanceConfig:
    """Configuration and IEC 60601-1 safety bounds for submental 4-wire bio-impedance."""

    sample_rate: int = 200_000
    carrier_freq_hz: float = 50_000.0
    samples_per_slot: int = 200
    frame_rate_hz: float = 100.0
    drive_current_ua_rms: float = 40.0
    amp_gain: float = 20.0
    vccs_output_impedance_ohm: float = 25.0e6
    inamp_input_impedance_ohm: float = 100.0e6
    lead_off_max_loop_ohm: float = 65_000.0
    electrode_coords_mm: tuple[tuple[float, float], ...] = DEFAULT_ELECTRODE_COORDS_MM
    tetrapolar_pairs: tuple[tuple[int, int, int, int], ...] = DEFAULT_TETRAPOLAR_PAIRS

    def __post_init__(self) -> None:
        if self.drive_current_ua_rms <= 0.0 or self.drive_current_ua_rms > 100.0:
            raise ValueError(
                f"IEC 60601-1 safety violation: drive_current_ua_rms ({self.drive_current_ua_rms} uA) "
                "must stay strictly within (0, 100] uA RMS."
            )
        if self.carrier_freq_hz < 10_000.0 or self.carrier_freq_hz >= 0.5 * self.sample_rate:
            raise ValueError(
                "carrier_freq_hz must be >= 10 kHz (avoiding low-frequency nerve stimulation) "
                "and strictly below Nyquist (0.5 * sample_rate)."
            )

    @property
    def num_channels(self) -> int:
        return len(self.tetrapolar_pairs)

    @property
    def drive_current_amp_peak(self) -> float:
        return float(self.drive_current_ua_rms * 1e-6 * np.sqrt(2.0))


class LockInIQDemodulator:
    """Synchronous digital quadrature (I/Q) lock-in demodulator for multi-channel 4-wire EIT."""

    def __init__(self, config: BioImpedanceConfig | None = None) -> None:
        self.config = config or BioImpedanceConfig()
        n = np.arange(self.config.samples_per_slot, dtype=np.float64)
        # Periodic Hann window ensures exact spectral null at 2*f_0 when slot holds integer cycles
        win = 0.5 - 0.5 * np.cos(2.0 * np.pi * n / self.config.samples_per_slot)
        self._window = win / np.sum(win)
        phase = 2.0 * np.pi * self.config.carrier_freq_hz * n / self.config.sample_rate
        self._lo_cos = 2.0 * self._window * np.cos(phase)
        self._lo_neg_sin = -2.0 * self._window * np.sin(phase)
        self._scale = self.config.amp_gain * self.config.drive_current_amp_peak

    def demodulate_slots(self, raw_slot_voltages: np.ndarray) -> np.ndarray:
        """Demodulate ADC slot waveforms [..., C, N_w] into complex impedance Z = R + jX (Ohms)."""
        v = np.asarray(raw_slot_voltages, dtype=np.float64)
        if v.shape[-1] != self.config.samples_per_slot:
            raise ValueError(
                f"Expected slot length {self.config.samples_per_slot}, got {v.shape[-1]}."
            )
        r_ohm = np.tensordot(v, self._lo_cos, axes=([-1], [0])) / self._scale
        x_ohm = np.tensordot(v, self._lo_neg_sin, axes=([-1], [0])) / self._scale
        return r_ohm + 1j * x_ohm

    @staticmethod
    def extract_dynamic_features(
        complex_z: np.ndarray, baseline_frames: int = 8
    ) -> np.ndarray:
        """Remove static anatomical resting impedance and return [T, 2*C] dynamic [dR, dX] features."""
        z = np.asarray(complex_z, dtype=np.complex128)
        if z.ndim != 2:
            raise ValueError("complex_z must have shape [T, C].")
        n_base = min(max(1, baseline_frames), z.shape[0])
        z_rest = np.median(z[:n_base], axis=0, keepdims=True)
        dz = z - z_rest
        return np.hstack([dz.real, dz.imag])

    def detect_lead_off(self, loop_voltage_rms: np.ndarray) -> np.ndarray:
        """Flag detached/open drive leads when effective loop impedance exceeds threshold."""
        v_rms = np.asarray(loop_voltage_rms, dtype=np.float64)
        i_rms = self.config.drive_current_ua_rms * 1e-6
        effective_loop_ohm = v_rms / max(i_rms, 1e-12)
        return effective_loop_ohm > self.config.lead_off_max_loop_ohm


@dataclass(frozen=True)
class GatedBioZOutput:
    """Result of IMU walking-artifact cancellation and swallow-surge gating."""

    clean_features: np.ndarray   # [T, 2*C] cleaned & swallow-zeroed dynamic impedance features
    swallow_mask: np.ndarray     # [T] bool mask where True indicates detected swallowing veto
    motion_noise_est: np.ndarray # [T, 2*C] estimated IMU-correlated motion artifact removed


class MotionSwallowGate:
    """Co-located 6-axis IMU adaptive walking filter + deglutition (swallowing) surge veto."""

    def __init__(
        self,
        num_taps: int = 2,
        rls_forgetting: float = 0.995,
        rls_reg: float = 4.0,
        robust_speech_guard: float = 0.02,
        hp_pole: float = 0.92,
        swallow_cm_ohm_threshold: float = 9.5,
        swallow_coherence_threshold: float = 0.72,
        swallow_pad_frames: int = 6,
    ) -> None:
        self.num_taps = num_taps
        self.rls_forgetting = rls_forgetting
        self.rls_reg = rls_reg
        self.robust_speech_guard = robust_speech_guard
        self.hp_pole = hp_pole
        self.swallow_cm_ohm_threshold = swallow_cm_ohm_threshold
        self.swallow_coherence_threshold = swallow_coherence_threshold
        self.swallow_pad_frames = swallow_pad_frames

    def process(
        self,
        dynamic_features: np.ndarray,
        imu_frames: np.ndarray | None = None,
    ) -> GatedBioZOutput:
        """Cancel IMU-correlated walking bounce causally and mute non-speech swallow surges."""
        feats = np.asarray(dynamic_features, dtype=np.float64).copy()
        t_steps, feat_dim = feats.shape
        num_ch = feat_dim // 2

        # Step 1: Detect massive global hyoid elevation caused by swallowing BEFORE RLS adaptation.
        # Unlike localized speech muscles, swallowing elevates the entire suprahyoid floor across ALL channels.
        delta_r = feats[:, :num_ch]
        cm_amp = np.mean(np.abs(delta_r), axis=1)
        q25_amp = np.percentile(np.abs(delta_r), 25, axis=1)
        signed_sum = np.abs(np.sum(delta_r, axis=1))
        abs_sum = np.sum(np.abs(delta_r), axis=1) + 1e-8
        coherence = signed_sum / abs_sum

        raw_swallow = (
            (cm_amp > self.swallow_cm_ohm_threshold)
            & (q25_amp > 0.60 * self.swallow_cm_ohm_threshold)
            & (coherence > self.swallow_coherence_threshold)
        )
        swallow_mask = np.zeros(t_steps, dtype=bool)
        if np.any(raw_swallow):
            idx = np.flatnonzero(raw_swallow)
            for i in idx:
                lo = max(0, i - self.swallow_pad_frames)
                hi = min(t_steps, i + self.swallow_pad_frames + 1)
                swallow_mask[lo:hi] = True

        # Step 2: Causal AC-decoupled multi-tap RLS adaptive cancellation.
        # Fitting RLS weights on causal high-pass (zero-mean AC) IMU & Bio-Z prevents positive-mean
        # speech activations from correlating with initial step-phase IMU baseline offsets, while
        # evaluating motion_est = u_base @ w cancels both AC bounce and step-phase baseline bias.
        motion_est = np.zeros_like(feats)
        if imu_frames is not None:
            imu = np.asarray(imu_frames, dtype=np.float64)
            if imu.shape != (t_steps, 6):
                raise ValueError(f"Expected imu_frames shape {(t_steps, 6)}, got {imu.shape}.")
            n_base = min(8, t_steps)
            imu_base = np.median(imu[:n_base], axis=0, keepdims=True)
            imu_dyn = imu - imu_base
            ref_dim = 6 * self.num_taps
            w = np.zeros((ref_dim, feat_dim), dtype=np.float64)
            p_mat = np.eye(ref_dim, dtype=np.float64) * self.rls_reg
            lam = self.rls_forgetting
            alpha = self.hp_pole

            imu_lp = imu[0].copy()
            feat_lp = feats[0].copy()
            hist_base = np.zeros((self.num_taps, 6), dtype=np.float64)
            hist_hp = np.zeros((self.num_taps, 6), dtype=np.float64)

            for t in range(t_steps):
                imu_lp = alpha * imu_lp + (1.0 - alpha) * imu[t]
                imu_ac = imu[t] - imu_lp

                hist_base[1:] = hist_base[:-1]
                hist_base[0] = imu_dyn[t]
                hist_hp[1:] = hist_hp[:-1]
                hist_hp[0] = imu_ac

                u_base = hist_base.reshape(-1)
                u_hp = hist_hp.reshape(-1)
                motion_est[t] = u_base @ w

                if swallow_mask[t]:
                    continue

                feat_lp = alpha * feat_lp + (1.0 - alpha) * feats[t]
                feat_ac = feats[t] - feat_lp
                err = feat_ac - (u_hp @ w)

                # Double-talk / speech-burst protection: inflate observation variance when
                # localized articulatory innovation spikes so speech does not pull IMU weights
                err_power = float(err @ err) / max(feat_dim, 1)
                r_obs = lam + self.robust_speech_guard * err_power
                pu = p_mat @ u_hp
                denom = r_obs + float(u_hp @ pu)
                k_gain = pu / denom
                w = w + np.outer(k_gain, err)
                p_mat = (p_mat - np.outer(k_gain, pu)) / lam

        cleaned = feats - motion_est
        cleaned[swallow_mask] = 0.0
        return GatedBioZOutput(
            clean_features=cleaned,
            swallow_mask=swallow_mask,
            motion_noise_est=motion_est,
        )


# 3D anatomical muscle/tongue-root control regions under the closed jaw:
# (x_mm, y_mm, depth_z_mm)
_ANATOMICAL_VOXELS_MM: dict[str, tuple[float, float, float]] = {
    "mentalis_labial": (0.0, 12.0, 8.5),       # Anterior chin / lower lip isometric tension
    "labiodental_left": (-8.0, 11.0, 9.0),     # Left anterior oblique lip-retraction fiber
    "genioglossus_ant": (0.0, 7.5, 11.0),      # Tongue-tip alveolar elevation (/d,t,n,l/)
    "mylohyoid_sibilant": (0.0, 3.5, 9.5),     # Anterior floor bracing (/z,c,s,zh,ch,sh/)
    "palatal_blade_l": (-7.5, 0.5, 12.5),      # Left tongue-blade arch toward hard palate (/j,q,x/)
    "palatal_blade_r": (7.5, 0.5, 12.5),       # Right tongue-blade arch
    "hyoglossus_velar": (0.0, -7.5, 12.0),     # Posterior tongue-dorsum velar retraction (/g,k,h/)
    "digastric_ant_l": (-11.0, -1.0, 10.0),    # Left anterior digastric (closed-mouth vowel lowering)
    "digastric_ant_r": (11.0, -1.0, 10.0),     # Right anterior digastric
    "styloglossus_post": (0.0, -10.5, 13.5),   # Deep posterior-superior retraction (/u,o/)
}

# Complex tissue conductivity/permittivity perturbation weights (Ohm-scale scaling) per closed-mouth cluster
_CLUSTER_VOXEL_ACTIVATIONS: dict[VisemeCluster, dict[str, complex]] = {
    VisemeCluster.SIL: {},
    VisemeCluster.BILABIAL: {
        "mentalis_labial": 3.4 - 0.8j,
        "digastric_ant_l": 0.6 - 0.1j,
        "digastric_ant_r": 0.6 - 0.1j,
    },
    VisemeCluster.LABIODENTAL: {
        "mentalis_labial": 1.8 - 0.4j,
        "labiodental_left": 2.6 - 0.7j,
    },
    VisemeCluster.ALVEOLAR: {
        "genioglossus_ant": 4.2 - 1.1j,
        "mylohyoid_sibilant": 1.1 - 0.3j,
    },
    VisemeCluster.SIBILANT: {
        "mylohyoid_sibilant": 3.5 - 0.9j,
        "genioglossus_ant": 1.6 - 0.2j,
        "palatal_blade_l": 0.9 - 0.4j,
    },
    VisemeCluster.PALATAL: {
        "palatal_blade_l": 3.6 - 1.2j,
        "palatal_blade_r": 3.2 - 1.0j,
        "mylohyoid_sibilant": 1.2 - 0.3j,
    },
    VisemeCluster.VELAR: {
        "hyoglossus_velar": 4.8 - 1.4j,
        "styloglossus_post": 2.2 - 0.6j,
    },
    VisemeCluster.OPEN_VOWEL: {
        "digastric_ant_l": 3.2 - 0.7j,
        "digastric_ant_r": 3.2 - 0.7j,
        "genioglossus_ant": -1.5 + 0.3j,
    },
    VisemeCluster.SPREAD_VOWEL: {
        "genioglossus_ant": 2.6 - 0.6j,
        "labiodental_left": -2.1 + 0.5j,
        "hyoglossus_velar": -2.4 + 0.6j,
    },
    VisemeCluster.ROUND_VOWEL: {
        "mentalis_labial": 2.2 - 0.5j,
        "styloglossus_post": 3.8 - 1.1j,
        "hyoglossus_velar": 1.9 - 0.4j,
    },
}


class SubmentalPhantomSimulator:
    """3D Geselowitz lead-field forward simulator for closed-mouth submental 4-wire bio-impedance."""

    def __init__(self, config: BioImpedanceConfig | None = None) -> None:
        self.config = config or BioImpedanceConfig()
        self._voxel_names = tuple(_ANATOMICAL_VOXELS_MM.keys())
        self._voxel_coords = np.array(
            [_ANATOMICAL_VOXELS_MM[k] for k in self._voxel_names], dtype=np.float64
        )

    def shifted_electrodes(
        self, dx_mm: float = 0.0, dy_mm: float = 0.0, theta_deg: float = 0.0
    ) -> np.ndarray:
        """Apply cross-session 2D translation and yaw rotation on submental skin surface (z=0)."""
        base = np.asarray(self.config.electrode_coords_mm, dtype=np.float64)
        rad = np.deg2rad(theta_deg)
        c, s = np.cos(rad), np.sin(rad)
        rot = np.array([[c, -s], [s, c]], dtype=np.float64)
        xy = base @ rot.T + np.array([dx_mm, dy_mm], dtype=np.float64)
        z0 = np.zeros((xy.shape[0], 1), dtype=np.float64)
        return np.hstack([xy, z0])

    @staticmethod
    def _dipole_grad(points: np.ndarray, pos_elec: np.ndarray, neg_elec: np.ndarray) -> np.ndarray:
        """Electric field gradient grad(1/|r - r+| - 1/|r - r-|) at 3D voxel points [M, 3]."""
        d_pos = points - pos_elec[None, :]
        d_neg = points - neg_elec[None, :]
        r_pos = np.linalg.norm(d_pos, axis=1, keepdims=True) + 1e-6
        r_neg = np.linalg.norm(d_neg, axis=1, keepdims=True) + 1e-6
        return -d_pos / (r_pos**3) + d_neg / (r_neg**3)

    def compute_sensitivity_matrix(
        self, dx_mm: float = 0.0, dy_mm: float = 0.0, theta_deg: float = 0.0
    ) -> np.ndarray:
        """Compute Geselowitz lead-field matrix J [C, M] for given patch placement."""
        elecs = self.shifted_electrodes(dx_mm=dx_mm, dy_mm=dy_mm, theta_deg=theta_deg)
        j_mat = np.zeros((self.config.num_channels, len(self._voxel_names)), dtype=np.float64)
        for ch_idx, (dp, dn, sp, sn) in enumerate(self.config.tetrapolar_pairs):
            grad_i = self._dipole_grad(self._voxel_coords, elecs[dp], elecs[dn])
            grad_v = self._dipole_grad(self._voxel_coords, elecs[sp], elecs[sn])
            # Geselowitz dot product (mm^-4) * voxel volume factor -> realistic 1.0-5.5 Ohm speech dZ
            dot = np.sum(grad_i * grad_v, axis=1)
            j_mat[ch_idx] = dot * 32_000.0
        return j_mat

    def cluster_delta_z(
        self,
        cluster: VisemeCluster,
        dx_mm: float = 0.0,
        dy_mm: float = 0.0,
        theta_deg: float = 0.0,
    ) -> np.ndarray:
        """Return ideal deep complex impedance change dZ [C] (Ohms) for an articulatory cluster."""
        j_mat = self.compute_sensitivity_matrix(dx_mm=dx_mm, dy_mm=dy_mm, theta_deg=theta_deg)
        act = np.zeros(len(self._voxel_names), dtype=np.complex128)
        spec = _CLUSTER_VOXEL_ACTIVATIONS.get(cluster, {})
        for idx, name in enumerate(self._voxel_names):
            if name in spec:
                act[idx] = spec[name]
        return j_mat @ act

    def synthesize_raw_carrier_slots(
        self,
        deep_z_frames: np.ndarray,
        skin_contact_ohm: np.ndarray | float = 8_000.0,
        noise_std_uv: float = 12.0,
        seed: int = 42,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Synthesize 200 kSPS modulated 50 kHz ADC waveforms [T, C, N_w] with realistic skin loading.

        Models both VCCS compliance loading and instrumentation amplifier input loading so
        4-wire sweat immunity can be verified directly through full AC lock-in demodulation.
        Returns (4-wire ADC slots [T, C, N_w], 2-wire equivalent measured |Z| [T, C]).
        """
        z_deep = np.asarray(deep_z_frames, dtype=np.complex128)
        t_steps, num_ch = z_deep.shape
        rng = np.random.default_rng(seed)

        if np.ndim(skin_contact_ohm) == 0:
            z_skin = np.full((t_steps, 8), float(skin_contact_ohm), dtype=np.float64)
        else:
            z_skin = np.asarray(skin_contact_ohm, dtype=np.float64)

        n = np.arange(self.config.samples_per_slot, dtype=np.float64)
        phase = 2.0 * np.pi * self.config.carrier_freq_hz * n / self.config.sample_rate
        cos_w = np.cos(phase)[None, None, :]
        sin_w = np.sin(phase)[None, None, :]

        i_peak = self.config.drive_current_amp_peak
        g_amp = self.config.amp_gain
        z_out = self.config.vccs_output_impedance_ohm
        z_in = self.config.inamp_input_impedance_ohm

        eff_4wire = np.zeros_like(z_deep)
        two_wire_z = np.zeros((t_steps, num_ch), dtype=np.float64)

        for ch_idx, (dp, dn, sp, sn) in enumerate(self.config.tetrapolar_pairs):
            r_drive_skin = z_skin[:, dp] + z_skin[:, dn]
            r_sense_skin = z_skin[:, sp] + z_skin[:, sn]
            # Finite current-source shunt & finite In-Amp input divider
            current_ratio = z_out / (z_out + r_drive_skin + np.abs(z_deep[:, ch_idx]))
            voltage_ratio = z_in / (z_in + r_sense_skin)
            eff_4wire[:, ch_idx] = z_deep[:, ch_idx] * current_ratio * voltage_ratio
            # By contrast, 2-wire shares drive and sense pads, directly adding 2 * Z_skin in series!
            two_wire_z[:, ch_idx] = np.abs(z_deep[:, ch_idx]) + r_drive_skin

        v_clean = g_amp * i_peak * (
            eff_4wire.real[:, :, None] * cos_w - eff_4wire.imag[:, :, None] * sin_w
        )
        noise_v = rng.normal(0.0, noise_std_uv * 1e-6 * g_amp, size=v_clean.shape)
        return v_clean + noise_v, two_wire_z

    def simulate_utterance(
        self,
        visemes: tuple[VisemeCluster, ...],
        frames_per_viseme: int = 5,
        dx_mm: float = 0.0,
        dy_mm: float = 0.0,
        theta_deg: float = 0.0,
        walking_cadence_hz: float = 0.0,
        inject_swallow_at_frame: int | None = None,
        feature_noise_ohm: float = 0.14,
        seed: int = 11,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Simulate closed-mouth submental complex Z [T, C], 6-axis IMU [T, 6], and frame labels [T]."""
        rng = np.random.default_rng(seed)
        resting_z = np.linspace(48.0, 62.0, self.config.num_channels) - 1j * np.linspace(
            9.0, 13.0, self.config.num_channels
        )

        # Build smooth articulatory frame trajectory starting with >= 8 resting baseline frames
        labels: list[int] = [int(VisemeCluster.SIL)] * 10
        z_rows: list[np.ndarray] = [resting_z.copy() for _ in range(10)]

        for v in visemes:
            dz_target = self.cluster_delta_z(v, dx_mm=dx_mm, dy_mm=dy_mm, theta_deg=theta_deg)
            for k in range(frames_per_viseme):
                # Smooth bell-shaped muscle contraction envelope centered around 1.0 * dz_target
                env = 0.90 + 0.15 * np.sin(np.pi * (k + 0.5) / frames_per_viseme)
                z_rows.append(resting_z + env * dz_target)
                labels.append(int(v))
            # Brief inter-cluster co-articulation transition
            z_rows.append(resting_z + 0.12 * dz_target)
            labels.append(int(VisemeCluster.SIL))

        for _ in range(6):
            z_rows.append(resting_z.copy())
            labels.append(int(VisemeCluster.SIL))

        z_mat = np.vstack(z_rows)
        t_steps = z_mat.shape[0]
        t_sec = np.arange(t_steps, dtype=np.float64) / self.config.frame_rate_hz

        # Synthesize 6-axis IMU [ax, ay, az, gx, gy, gz]
        imu = rng.normal(0.0, 0.015, size=(t_steps, 6))
        imu[:, 2] += 9.81  # Static gravity on Z

        if walking_cadence_hz > 0.0:
            w0 = 2.0 * np.pi * walking_cadence_hz * t_sec
            step_az = 1.6 * np.sin(w0) + 0.55 * np.cos(2.0 * w0)
            step_ax = 0.65 * np.cos(w0 + 0.3)
            step_pitch = 0.45 * np.sin(w0 - 0.2)
            imu[:, 0] += step_ax
            imu[:, 2] += step_az
            imu[:, 4] += step_pitch

            # Inertial submental soft-tissue tug linearly coupled (with 1-frame mechanical lag) to IMU
            coupling_r = np.array([1.15, 1.10, 0.85, 1.45, 0.95, 0.90, 1.30, 1.25])
            coupling_x = -0.28 * coupling_r
            delayed_az = np.roll(step_az, 1)
            delayed_az[0] = 0.0
            mech_artifact = np.outer(0.7 * step_az + 0.5 * delayed_az, coupling_r + 1j * coupling_x)
            z_mat = z_mat + mech_artifact

        if inject_swallow_at_frame is not None and 10 <= inject_swallow_at_frame < t_steps - 8:
            center = float(inject_swallow_at_frame)
            swallow_env = np.exp(-0.5 * ((np.arange(t_steps) - center) / 3.2) ** 2)
            # Massive common-mode positive impedance surge (+11 to +15 Ohm across all suprahyoid channels)
            swallow_profile = np.array([12.5, 12.2, 9.8, 15.4, 13.1, 12.9, 14.2, 14.0]) - 2.6j
            z_mat = z_mat + np.outer(swallow_env, swallow_profile)
            imu[:, 2] += 0.35 * swallow_env

        noise = rng.normal(0.0, feature_noise_ohm, size=z_mat.shape) + 1j * rng.normal(
            0.0, feature_noise_ohm * 0.45, size=z_mat.shape
        )
        return z_mat + noise, imu, np.asarray(labels, dtype=np.int64)
