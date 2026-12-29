"""Cross-session submental electrode-shift adaptation via bilateral symmetry balancing and 5-shot residual alignment."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


# Mirror-symmetric tetrapolar channel pairs in DEFAULT_TETRAPOLAR_PAIRS:
# (CH0 <-> CH1), (CH4 <-> CH5), (CH6 <-> CH7)
SYMMETRIC_CHANNEL_PAIRS: tuple[tuple[int, int], ...] = (
    (0, 1),
    (4, 5),
    (6, 7),
)


@dataclass(frozen=True)
class ShiftCalibrationReport:
    """Diagnostic metrics produced after fitting the cross-session residual adapter."""

    num_calibration_utterances: int
    num_aligned_frames: int
    pre_align_mse: float
    post_align_mse: float
    mse_reduction_ratio: float


class SpatialShiftAdapter:
    """Recovers canonical submental impedance representations after +-5 mm patch repositioning.

    Combines:
      1. Zero-shot bilateral symmetry gain equalization across left/right mirror channels.
      2. Frozen-backbone Spatial Lead-Field Ridge Residual Mapper (C x C):
             dZ_tilde = dZ + alpha * dZ @ W_res
         applied identically across real (dR) and reactive (dX) components so directions
         unseen in the 5-phrase (< 10 s) calibration default safely to identity.
    """

    def __init__(
        self,
        ridge_lambda: float = 0.5,
        residual_alpha: float = 1.0,
        enable_symmetry_balance: bool = True,
        symmetric_pairs: tuple[tuple[int, int], ...] = SYMMETRIC_CHANNEL_PAIRS,
    ) -> None:
        self.ridge_lambda = ridge_lambda
        self.residual_alpha = residual_alpha
        self.enable_symmetry_balance = enable_symmetry_balance
        self.symmetric_pairs = symmetric_pairs
        self._w_res: np.ndarray | None = None
        self._feat_dim: int | None = None

    @property
    def is_fitted(self) -> bool:
        return self._w_res is not None

    def _compute_bilateral_gains(self, h: np.ndarray) -> np.ndarray:
        gains = np.ones(h.shape[1], dtype=np.float64)
        if not self.enable_symmetry_balance or h.shape[0] < 3:
            return gains

        num_ch = h.shape[1] // 2
        frame_energy = np.linalg.norm(h, axis=1)
        active = frame_energy > max(float(np.median(frame_energy)), 0.15)
        if np.sum(active) < 3:
            active = np.ones(h.shape[0], dtype=bool)

        for left_ch, right_ch in self.symmetric_pairs:
            for offset in (0, num_ch):
                li = left_ch + offset
                ri = right_ch + offset
                rms_l = float(np.sqrt(np.mean(h[active, li] ** 2)) + 1e-6)
                rms_r = float(np.sqrt(np.mean(h[active, ri] ** 2)) + 1e-6)
                target_rms = np.sqrt(rms_l * rms_r)
                gains[li] = float(np.clip(target_rms / rms_l, 0.60, 1.65))
                gains[ri] = float(np.clip(target_rms / rms_r, 0.60, 1.65))
        return gains

    def balance_bilateral_symmetry(self, features: np.ndarray) -> np.ndarray:
        """Zero-shot equalization of unilateral pressure/sweat tilt across mirror channel pairs."""
        h = np.asarray(features, dtype=np.float64).copy()
        gains = self._compute_bilateral_gains(h)
        return h * gains[None, :]

    @staticmethod
    def _resample_active_trajectory(utt: np.ndarray, target_len: int = 20) -> np.ndarray:
        """Extract active articulatory frames above resting noise floor and resample to canonical length."""
        arr = np.asarray(utt, dtype=np.float64)
        energy = np.linalg.norm(arr, axis=1)
        rest_floor = float(np.max(energy[:8])) if arr.shape[0] >= 8 else 0.5
        threshold = max(rest_floor * 2.2, 1.35)
        seg = arr[energy > threshold]
        if seg.shape[0] < 2:
            seg = arr

        src_x = np.linspace(0.0, 1.0, seg.shape[0])
        dst_x = np.linspace(0.0, 1.0, target_len)
        out = np.empty((target_len, seg.shape[1]), dtype=np.float64)
        for d in range(seg.shape[1]):
            out[:, d] = np.interp(dst_x, src_x, seg[:, d])
        return out

    def fit_frames(
        self, shifted_frames: np.ndarray, canonical_frames: np.ndarray
    ) -> ShiftCalibrationReport:
        """Fit closed-form C x C spatial lead-field ridge residual operator across [dR, dX] (< 1 ms CPU)."""
        h_shift = np.asarray(shifted_frames, dtype=np.float64)
        h_canon = np.asarray(canonical_frames, dtype=np.float64)
        if h_shift.shape != h_canon.shape:
            raise ValueError(
                f"Shape mismatch: shifted {h_shift.shape} vs canonical {h_canon.shape}."
            )

        self._feat_dim = h_shift.shape[1]
        num_ch = self._feat_dim // 2

        # Stack real (dR) and reactive (dX) spatial observations [2*N, C] since lead-field J is purely spatial
        x_spatial = np.vstack([h_shift[:, :num_ch], h_shift[:, num_ch:]])
        y_spatial = np.vstack([h_canon[:, :num_ch], h_canon[:, num_ch:]])
        res_target = y_spatial - x_spatial

        reg = np.eye(num_ch, dtype=np.float64) * self.ridge_lambda
        self._w_res = np.linalg.solve(x_spatial.T @ x_spatial + reg, x_spatial.T @ res_target)

        aligned = self.transform(h_shift)
        pre_mse = float(np.mean((h_canon - h_shift) ** 2))
        post_mse = float(np.mean((h_canon - aligned) ** 2))
        reduction = 1.0 - (post_mse / max(pre_mse, 1e-12))
        return ShiftCalibrationReport(
            num_calibration_utterances=1,
            num_aligned_frames=h_shift.shape[0],
            pre_align_mse=pre_mse,
            post_align_mse=post_mse,
            mse_reduction_ratio=reduction,
        )

    def fit_few_shot_utterances(
        self,
        shifted_utterances: list[np.ndarray],
        canonical_utterances: list[np.ndarray],
        resample_frames: int = 20,
    ) -> ShiftCalibrationReport:
        """Fit 3-to-5 phrase (< 10 s) calibration even when speaking speed varies across sessions."""
        if not shifted_utterances or len(shifted_utterances) != len(canonical_utterances):
            raise ValueError("shifted_utterances and canonical_utterances must be non-empty and equal length.")

        s_blocks = [
            self._resample_active_trajectory(u, target_len=resample_frames)
            for u in shifted_utterances
        ]
        c_blocks = [
            self._resample_active_trajectory(u, target_len=resample_frames)
            for u in canonical_utterances
        ]
        report = self.fit_frames(np.vstack(s_blocks), np.vstack(c_blocks))
        return ShiftCalibrationReport(
            num_calibration_utterances=len(shifted_utterances),
            num_aligned_frames=report.num_aligned_frames,
            pre_align_mse=report.pre_align_mse,
            post_align_mse=report.post_align_mse,
            mse_reduction_ratio=report.mse_reduction_ratio,
        )

    def transform(self, features: np.ndarray) -> np.ndarray:
        """Apply learned spatial lead-field residual correction identically to dR and dX."""
        raw = np.asarray(features, dtype=np.float64)
        if self._w_res is None:
            return self.balance_bilateral_symmetry(raw)
        if raw.shape[1] != self._feat_dim:
            raise ValueError(f"Expected feature dim {self._feat_dim}, got {raw.shape[1]}.")
        num_ch = raw.shape[1] // 2
        dr = raw[:, :num_ch] + self.residual_alpha * (raw[:, :num_ch] @ self._w_res)
        dx = raw[:, num_ch:] + self.residual_alpha * (raw[:, num_ch:] @ self._w_res)
        return np.hstack([dr, dx])
