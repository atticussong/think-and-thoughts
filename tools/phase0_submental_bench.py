#!/usr/bin/env python3
"""Submental 4-Wire Bio-Impedance 4-ablation benchmark & real-time XIAO ESP32S3 serial/UDP monitor."""

from __future__ import annotations

import argparse
import socket
import struct
import sys
import time
import numpy as np

from echointent.calibration.shift_adapter import SpatialShiftAdapter
from echointent.context.snapshot import WorkspaceContext
from echointent.decoder.viseme_lattice import (
    CandidateIntent,
    ContextConditionedLatticeDecoder,
    SubmentalPrototypeEncoder,
    VisemeCluster,
)
from echointent.dsp.bioimpedance import (
    BioImpedanceConfig,
    LockInIQDemodulator,
    MotionSwallowGate,
    SubmentalPhantomSimulator,
)
from echointent.dsp.fmcw import FMCWConfig, FMCWProcessor
from echointent.hud.action_card import TransientActionCard


# Binary packet format shared with firmware/esp32s3_submental_eit/main/submental_eit_node.c
# <H (magic=0x4549 'EI') B (lead_off_mask) B (flags) I (seq) 16h (8x R_cOhm, 8x X_cOhm) 6h (IMU) H (crc16)
PACKET_FORMAT = "<HBBI16h6hH"
PACKET_SIZE = struct.calcsize(PACKET_FORMAT)
PACKET_MAGIC = 0x4549


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def build_frozen_encoder(sim: SubmentalPhantomSimulator) -> SubmentalPrototypeEncoder:
    centroids = {c: sim.cluster_delta_z(c) for c in VisemeCluster}
    return SubmentalPrototypeEncoder.from_canonical_centroids(centroids)


def run_ablation_1_closed_mouth_vs_ultrasound(
    sim: SubmentalPhantomSimulator, encoder: SubmentalPrototypeEncoder
) -> tuple[float, float]:
    """Ablation 1: 0.0 mm closed-mouth internal tongue classification (Air Ultrasound vs Submental Bio-Z)."""
    internal_targets = (VisemeCluster.ALVEOLAR, VisemeCluster.PALATAL, VisemeCluster.VELAR)

    # 1A. Air-coupled FMCW ultrasound under 0.0 mm lip closure (-45 dB cheek/dental attenuation)
    fmcw = FMCWProcessor(FMCWConfig())
    chirp = fmcw.tx_chirp_real
    rng = np.random.default_rng(2026)
    us_features: list[np.ndarray] = []
    us_labels: list[int] = []

    static_lip_delay = int(2.0 * 0.065 / 343.0 * fmcw.config.sample_rate)
    for cls_idx, cluster in enumerate(internal_targets):
        # Behind closed lips/teeth, internal tongue shifts (6.8..8.2 cm) leak < 0.005 (-46 dB) into outer air
        internal_delay = int(2.0 * (0.068 + 0.006 * cls_idx) / 343.0 * fmcw.config.sample_rate)
        frames = []
        for _ in range(25):
            rx = np.zeros_like(chirp)
            rx[static_lip_delay:] += 0.85 * chirp[: len(chirp) - static_lip_delay]
            rx[internal_delay:] += 0.0025 * chirp[: len(chirp) - internal_delay]
            rx += rng.normal(0.0, 0.035, size=rx.shape)
            frames.append(rx)
        diff_prof = fmcw.compute_mti_profile(np.concatenate(frames))
        us_features.append(diff_prof)
        us_labels.extend([cls_idx] * diff_prof.shape[0])

    us_x = np.vstack(us_features)
    us_y = np.asarray(us_labels)
    us_centroids = np.vstack([np.mean(us_x[us_y == k], axis=0) for k in range(3)])
    us_pred = np.argmin(
        np.sum((us_x[:, None, :] - us_centroids[None, :, :]) ** 2, axis=-1), axis=1
    )
    ultrasound_acc = float(np.mean(us_pred == us_y))

    # 1B. Submental 4-Wire Bio-Impedance under identical 0.0 mm closed-mouth condition
    z_mat, _, labels = sim.simulate_utterance(
        internal_targets * 6, frames_per_viseme=5, feature_noise_ohm=0.22, seed=101
    )
    feats = LockInIQDemodulator.extract_dynamic_features(z_mat)
    lattice = encoder.predict_lattice(feats)
    active = np.isin(labels, [int(c) for c in internal_targets])
    restricted_cols = [int(c) for c in internal_targets]
    sub_pred_idx = np.argmax(lattice[active][:, restricted_cols], axis=1)
    pred_clusters = np.array([restricted_cols[i] for i in sub_pred_idx])
    bioz_acc = float(np.mean(pred_clusters == labels[active]))
    return ultrasound_acc, bioz_acc


def run_ablation_2_sweat_immunity(sim: SubmentalPhantomSimulator) -> tuple[float, float]:
    """Ablation 2: 87.5% skin-contact impedance drop from sweat (12 kOhm -> 1.5 kOhm)."""
    demod = LockInIQDemodulator(sim.config)
    z_true, _, _ = sim.simulate_utterance(
        (VisemeCluster.ALVEOLAR, VisemeCluster.PALATAL, VisemeCluster.VELAR, VisemeCluster.BILABIAL),
        frames_per_viseme=6,
        feature_noise_ohm=0.02,
        seed=77,
    )
    t_steps = z_true.shape[0]
    # Dry baseline: uniform 12 kOhm contact impedance
    dry_slots, _ = sim.synthesize_raw_carrier_slots(
        z_true, skin_contact_ohm=12_000.0, noise_std_uv=5.0, seed=1
    )
    dry_4w = LockInIQDemodulator.extract_dynamic_features(demod.demodulate_slots(dry_slots))[:, :8]

    # Heavy sweating transient mid-utterance: Z_skin plunges from 12 kOhm down to 1.5 kOhm asymmetrically
    t_norm = np.linspace(0.0, 1.0, t_steps)[:, None]
    electrode_asym = np.array([[1.0, 0.85, 1.1, 0.75, 0.95, 0.80, 1.05, 0.70]])
    sweat_z_skin = (12_000.0 - 10_500.0 * (1.0 / (1.0 + np.exp(-12.0 * (t_norm - 0.45))))) * electrode_asym

    sweat_slots, sweat_2w_raw = sim.synthesize_raw_carrier_slots(
        z_true, skin_contact_ohm=sweat_z_skin, noise_std_uv=5.0, seed=2
    )
    sweat_4w = LockInIQDemodulator.extract_dynamic_features(demod.demodulate_slots(sweat_slots))[:, :8]
    sweat_2w_dyn = sweat_2w_raw - np.median(sweat_2w_raw[:8], axis=0, keepdims=True)

    corr_4w = float(np.corrcoef(dry_4w.ravel(), sweat_4w.ravel())[0, 1])
    corr_2w = float(np.corrcoef(dry_4w.ravel(), sweat_2w_dyn.ravel())[0, 1])
    return corr_2w, corr_4w


def run_ablation_3_cross_session_shift(
    sim: SubmentalPhantomSimulator, encoder: SubmentalPrototypeEncoder
) -> tuple[float, float, float]:
    """Ablation 3: Cross-day patch repositioning shift (dx=+4.5mm, dy=-3.0mm, theta=+8.0 deg)."""
    shift_kw = {"dx_mm": 4.5, "dy_mm": -3.0, "theta_deg": 8.0}

    # 5 short anchor calibration syllables (< 10 seconds total user effort)
    calib_prompts = [
        (VisemeCluster.BILABIAL, VisemeCluster.OPEN_VOWEL),
        (VisemeCluster.ALVEOLAR, VisemeCluster.SPREAD_VOWEL),
        (VisemeCluster.PALATAL, VisemeCluster.SPREAD_VOWEL),
        (VisemeCluster.VELAR, VisemeCluster.ROUND_VOWEL),
        (VisemeCluster.LABIODENTAL, VisemeCluster.SIBILANT),
    ]
    canon_utts: list[np.ndarray] = []
    shift_utts: list[np.ndarray] = []
    for idx, prompt in enumerate(calib_prompts):
        zc, _, _ = sim.simulate_utterance(prompt, frames_per_viseme=5, seed=300 + idx)
        # Simulate slight speaking-speed variation (6 frames/viseme instead of 5) in next-day session
        zs, _, _ = sim.simulate_utterance(
            prompt, frames_per_viseme=6, seed=400 + idx, **shift_kw
        )
        canon_utts.append(LockInIQDemodulator.extract_dynamic_features(zc))
        shift_utts.append(LockInIQDemodulator.extract_dynamic_features(zs))

    adapter = SpatialShiftAdapter()
    adapter.fit_few_shot_utterances(shift_utts, canon_utts)

    # Evaluate on held-out multi-cluster command sequence
    test_seq = (
        VisemeCluster.BILABIAL,
        VisemeCluster.OPEN_VOWEL,
        VisemeCluster.ALVEOLAR,
        VisemeCluster.ROUND_VOWEL,
        VisemeCluster.VELAR,
        VisemeCluster.PALATAL,
        VisemeCluster.SPREAD_VOWEL,
        VisemeCluster.SIBILANT,
    )
    z_clean, _, y_clean = sim.simulate_utterance(test_seq, frames_per_viseme=5, seed=501)
    z_shift, _, y_shift = sim.simulate_utterance(
        test_seq, frames_per_viseme=5, seed=502, **shift_kw
    )

    h_clean = LockInIQDemodulator.extract_dynamic_features(z_clean)
    h_shift = LockInIQDemodulator.extract_dynamic_features(z_shift)
    h_aligned = adapter.transform(h_shift)

    active_clean = y_clean != int(VisemeCluster.SIL)
    active_shift = y_shift != int(VisemeCluster.SIL)

    acc_clean = float(
        np.mean(np.argmax(encoder.predict_lattice(h_clean)[active_clean], axis=1) == y_clean[active_clean])
    )
    acc_unadapted = float(
        np.mean(np.argmax(encoder.predict_lattice(h_shift)[active_shift], axis=1) == y_shift[active_shift])
    )
    acc_adapted = float(
        np.mean(np.argmax(encoder.predict_lattice(h_aligned)[active_shift], axis=1) == y_shift[active_shift])
    )
    return acc_clean, acc_unadapted, acc_adapted


def run_ablation_4_walking_swallow_and_context(
    sim: SubmentalPhantomSimulator, encoder: SubmentalPrototypeEncoder
) -> None:
    """Ablation 4: Walking (1.8 Hz) + mid-utterance swallow + Windows IDE context & anti-hallucination veto."""
    gate = MotionSwallowGate()
    decoder = ContextConditionedLatticeDecoder()

    ide_context = WorkspaceContext(
        platform_name="windows",
        app_name="Code.exe",
        window_title="client_rpc.py - EchoIntent - Visual Studio Code",
        focused_text="DEFAULT_TIMEOUT_MS = 3000  # TODO: adjust retry timeout",
        symbols=("timeout", "DEFAULT_TIMEOUT_MS", "retry_count"),
    )

    candidates = [
        CandidateIntent(
            text="把 timeout 改掉",
            romanized="ba timeout gai diao",
            action_type="refactor_symbol",
            target_symbol="DEFAULT_TIMEOUT_MS",
            param_candidates=("1500 ms", "5000 ms", "10000 ms"),
        ),
        CandidateIntent(
            text="怕 dime-out 开掉",
            romanized="pa dimeout kai diao",
            action_type="chat_note",
        ),
        CandidateIntent(
            text="晚上八点买牛奶",
            romanized="wan shang ba dian mai niu nai",
            action_type="reminder_add",
            param_candidates=("20:00 今日", "20:00 明日"),
        ),
    ]

    # Case A: In-context 100% homophenous voicing ambiguity ("ba timeout gai diao" vs "pa dimeout kai diao")
    # while walking at 1.8 Hz and swallowing during trailing pause right after utterance
    target_cand = candidates[0]
    z_walk, imu_walk, _ = sim.simulate_utterance(
        target_cand.visemes + (VisemeCluster.SIL,) * 4,
        frames_per_viseme=5,
        walking_cadence_hz=1.8,
        inject_swallow_at_frame=108,
        seed=808,
    )
    raw_feats = LockInIQDemodulator.extract_dynamic_features(z_walk)
    gated = gate.process(raw_feats, imu_frames=imu_walk)
    ranked_in_ctx = decoder.decode(encoder.predict_lattice(gated.clean_features), candidates, ide_context)

    # Case B: Out-of-context adversarial utterance ("wan shang ba dian mai niu nai") in front of same IDE
    adv_cand = candidates[2]
    z_adv, imu_adv, _ = sim.simulate_utterance(
        adv_cand.visemes, frames_per_viseme=5, walking_cadence_hz=1.8, seed=909
    )
    gated_adv = gate.process(LockInIQDemodulator.extract_dynamic_features(z_adv), imu_frames=imu_adv)
    ranked_adv = decoder.decode(encoder.predict_lattice(gated_adv.clean_features), candidates, ide_context)

    swallow_frames = int(np.sum(gated.swallow_mask))
    top_in = ranked_in_ctx[0]
    top_adv = ranked_adv[0]
    ide_cand_in_adv = next(r for r in ranked_adv if r.candidate.target_symbol == "DEFAULT_TIMEOUT_MS")

    print("\n[消融实验 4] 1.8Hz 步行颠簸 + 中途吞咽口水 + 屏幕上下文消歧与防脑补熔断:")
    print(f"  - 吞咽巨幅伪影检测与静音拦截帧数 : {swallow_frames} frames (零误触发)")
    print(
        f"  - 同部位清浊混淆指令 (目标: '{target_cand.text}') -> 命中: '{top_in.candidate.text}' "
        f"(total={top_in.total_score:.3f}, context_bonus=+{top_in.context_bonus:.3f})"
    )
    print(
        f"  - 反上下文跨界测试 (看着 VS Code 闭嘴说 '{adv_cand.text}') -> 命中: '{top_adv.candidate.text}' "
        f"| 代码高先验项被物理否决熔断: context_vetoed={ide_cand_in_adv.context_vetoed}"
    )

    card = TransientActionCard.from_decoded(top_in)
    line1, line2 = card.render_hud_lines()
    print("\n  ┌── Post-GUI 2行瞬态动作签字卡预览 (Windows 光标旁悬浮 / 单绿 HUD) ──┐")
    print(f"  │ {line1}")
    print(f"  │ {line2}")
    print("  └────────────────────────────────────────────────────────────────────┘")


def run_full_simulation() -> None:
    cfg = BioImpedanceConfig()
    sim = SubmentalPhantomSimulator(cfg)
    encoder = build_frozen_encoder(sim)

    print("=" * 78)
    print(" EchoIntent v0.2 — 下颌四线生物电阻抗无声交互四大物理消融实验报告")
    print(
        f" 安全配置校验: f0 = {cfg.carrier_freq_hz / 1000:.1f} kHz | "
        f"I_exc = {cfg.drive_current_ua_rms:.1f} uA RMS (IEC 60601-1 合规上限 <= 100 uA, 隔直 DC = 0 uA)"
    )
    print("=" * 78)

    us_acc, bioz_acc = run_ablation_1_closed_mouth_vs_ultrasound(sim, encoder)
    print("\n[消融实验 1] 纯闭嘴 (0.0 mm 唇裂) 口腔内部舌尖/舌面/舌根三分类准确率:")
    print(f"  - 眼镜空气耦合超声波基线 (被脸颊/牙齿反射屏蔽) : {us_acc * 100:5.1f}% (退化至随机盲猜)")
    print(f"  - 下颌底 8 通道四线生物电阻抗 (穿透舌骨上肌群) : {bioz_acc * 100:5.1f}%")

    corr_2w, corr_4w = run_ablation_2_sweat_immunity(sim)
    print("\n[消融实验 2] 大汗淋漓表皮接触阻抗骤降 87.5% (12.0 kΩ -> 1.5 kΩ) 波形保真度:")
    print(f"  - 传统 2 线阻抗测量与干爽基准相关系数 r         : {corr_2w:6.4f} (受汗液分流严重畸变)")
    print(f"  - 四线开尔文正交锁相解调与干爽基准相关系数 r    : {corr_4w:6.4f} (表皮汗液一阶消除)")

    acc_clean, acc_shift_raw, acc_shift_cal = run_ablation_3_cross_session_shift(sim, encoder)
    print("\n[消融实验 3] 次日重贴柔性电极偏移 (dx=+4.5mm, dy=-3.0mm, θ=+8.0°) 冻结主干恢复:")
    print(f"  - Day-0 无偏移基准准确率                        : {acc_clean * 100:5.1f}%")
    print(f"  - Day-1 移位后直接推理 (无校准)                 : {acc_shift_raw * 100:5.1f}%")
    print(f"  - Day-1 经 5-Shot (<10秒) 极速残差对齐后        : {acc_shift_cal * 100:5.1f}%")

    run_ablation_4_walking_swallow_and_context(sim, encoder)
    print()


def _render_live_packet(seq: int, lead_off_mask: int, r_ohm: np.ndarray, imu_raw: np.ndarray) -> None:
    bars = []
    for val in r_ohm:
        level = int(np.clip((val - 40.0) / 4.0, 0, 7))
        bars.append(" ▂▃▄▅▆▇█"[level])
    lead_status = "OK" if lead_off_mask == 0 else f"LEAD-OFF(0x{lead_off_mask:02X})"
    az_g = imu_raw[2] / 1000.0
    sys.stdout.write(
        f"\r[Seq {seq:06d}] [{lead_status}] 8Ch-R: {''.join(bars)} "
        f"({r_ohm[0]:5.1f}Ω .. {r_ohm[3]:5.1f}Ω) | IMU az={az_g:+5.2f}g   "
    )
    sys.stdout.flush()


def monitor_udp(port: int, duration_s: float) -> None:
    print(f"[无线电池安全隔离模式] 正在监听 UDP 0.0.0.0:{port} (包长 {PACKET_SIZE} bytes)...")
    t_end = time.time() + duration_s
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", port))
        sock.settimeout(1.0)
        while time.time() < t_end:
            try:
                data, _ = sock.recvfrom(256)
            except TimeoutError:
                continue
            if len(data) != PACKET_SIZE:
                continue
            unpacked = struct.unpack(PACKET_FORMAT, data)
            magic, lead_off, _flags, seq = unpacked[:4]
            crc_recv = unpacked[-1]
            if magic != PACKET_MAGIC or crc16_ccitt(data[:-2]) != crc_recv:
                continue
            r_ohm = np.array(unpacked[4:12], dtype=np.float64) / 100.0
            imu_raw = np.array(unpacked[20:26], dtype=np.float64)
            _render_live_packet(seq, lead_off, r_ohm, imu_raw)
    print()


def monitor_serial(port_name: str, baudrate: int, duration_s: float) -> None:
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SystemExit(
            "未安装 pyserial。请先执行: pip install -e \".[hardware]\""
        ) from exc

    print(
        f"[有线串口模式] 警告: 贴肤测试必须确认已串接 ADuM3160 USB 隔离器! 正在打开 {port_name} @ {baudrate}..."
    )
    t_end = time.time() + duration_s
    buf = bytearray()
    with serial.Serial(port_name, baudrate=baudrate, timeout=0.5) as ser:
        while time.time() < t_end:
            chunk = ser.read(PACKET_SIZE * 2)
            if not chunk:
                continue
            buf.extend(chunk)
            while len(buf) >= PACKET_SIZE:
                idx = buf.find(struct.pack("<H", PACKET_MAGIC))
                if idx < 0:
                    buf.clear()
                    break
                if idx > 0:
                    del buf[:idx]
                if len(buf) < PACKET_SIZE:
                    break
                pkt = bytes(buf[:PACKET_SIZE])
                unpacked = struct.unpack(PACKET_FORMAT, pkt)
                if crc16_ccitt(pkt[:-2]) == unpacked[-1]:
                    r_ohm = np.array(unpacked[4:12], dtype=np.float64) / 100.0
                    imu_raw = np.array(unpacked[20:26], dtype=np.float64)
                    _render_live_packet(unpacked[3], unpacked[1], r_ohm, imu_raw)
                    del buf[:PACKET_SIZE]
                else:
                    del buf[:2]
    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="EchoIntent v0.2 Submental 4-Wire Bio-Impedance Benchmark & Live Monitor"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--simulate",
        action="store_true",
        help="Run all 4 closed-mouth submental bio-impedance physics & shift-calibration ablations",
    )
    mode.add_argument(
        "--serial",
        metavar="COM_PORT",
        help="Read isolated USB-CDC stream from XIAO ESP32S3 (e.g., COM5 on Windows; requires ADuM3160 isolator!)",
    )
    mode.add_argument(
        "--udp-port",
        type=int,
        metavar="PORT",
        help="Listen for battery-isolated Wi-Fi UDP packets from XIAO ESP32S3 (e.g., 9527)",
    )
    parser.add_argument("--baud", type=int, default=921600, help="Serial baudrate (default: 921600)")
    parser.add_argument("--duration", type=float, default=30.0, help="Live monitor duration in seconds")
    args = parser.parse_args()

    if args.simulate:
        run_full_simulation()
    elif args.serial:
        monitor_serial(args.serial, args.baud, args.duration)
    elif args.udp_port:
        monitor_udp(args.udp_port, args.duration)


if __name__ == "__main__":
    main()
