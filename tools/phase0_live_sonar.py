#!/usr/bin/env python3
"""Phase-0 Active Ultrasonic Mouth-Echo Proof-of-Concept & Full-Pipeline Simulator.

Modes:
  1. --simulate : Zero-hardware deterministic physics + +35dB cafe noise + anti-hallucination decoding report.
  2. --live     : Real-time 48 kHz laptop soundcard FMCW ultrasonic mouth-motion sonar (Windows WASAPI ready).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time
import numpy as np

from echointent.context.snapshot import WorkspaceContext, capture_live_context
from echointent.decoder.viseme_lattice import (
    CandidateIntent,
    ContextConditionedLatticeDecoder,
    synthesize_viseme_lattice,
)
from echointent.dsp.fmcw import (
    FMCWConfig,
    FMCWProcessor,
    simulate_mouth_echo_stream,
)
from echointent.hud.action_card import TransientActionCard


_ASCII_SHADES = " .:-=+*#%@"


def _render_ascii_bar(values: np.ndarray, width: int = 36) -> str:
    if values.size == 0:
        return ""
    idx = np.linspace(0, values.size - 1, width).astype(int)
    sampled = values[idx]
    vmax = max(float(np.max(sampled)), 1e-6)
    norm = np.clip(sampled / vmax, 0.0, 1.0)
    return "".join(_ASCII_SHADES[min(int(v * (len(_ASCII_SHADES) - 1)), len(_ASCII_SHADES) - 1)] for v in norm)


def run_simulation() -> int:
    print("=" * 74)
    print(" EchoIntent v0.1 — 全链路物理声呐抗噪 + 上下文防幻觉解码仿真验证")
    print("=" * 74)

    cfg = FMCWConfig(sample_rate=48000, f_start=18000.0, f_end=22000.0, chirp_duration=0.010)
    proc = FMCWProcessor(cfg)

    num_frames = 80  # 0.80 s @ 100 fps
    t_frames = np.arange(num_frames, dtype=np.float64) * cfg.chirp_duration
    # Simulate 3 distinct silent lip openings between 5.5 cm and 7.2 cm
    lip_ranges = 0.056 + 0.015 * np.abs(np.sin(2.0 * np.pi * 2.2 * t_frames))

    sim = simulate_mouth_echo_stream(
        proc,
        lip_ranges_m=lip_ranges,
        ambient_noise_snr_db=-35.0,  # Audible <4kHz cafe noise is 56x stronger than ultrasonic lip echo
        static_clutter_gain=8.0,
        slip_at_frame=40,            # Glasses slip 4 mm down nose bridge at t = 0.40s
        slip_offset_m=0.004,
    )

    raw_in_rms = float(np.sqrt(np.mean(sim["rx_noisy"] ** 2)))
    filtered_noisy = proc.highpass_filter(sim["rx_noisy"])
    filtered_clean = proc.highpass_filter(sim["rx_clean"])
    residual_noise_rms = float(np.sqrt(np.mean((filtered_noisy - filtered_clean) ** 2)))
    noise_rejection_db = 20.0 * np.log10((raw_in_rms + 1e-12) / (residual_noise_rms + 1e-12))

    diff_noisy = proc.compute_mti_profile(sim["rx_noisy"])
    diff_clean = proc.compute_mti_profile(sim["rx_clean"])
    corr = float(np.corrcoef(diff_noisy.ravel(), diff_clean.ravel())[0, 1])

    print(f"[1. 主动声呐物理层] 采样率: {cfg.sample_rate} Hz | Chirp: {cfg.f_start/1e3:.1f}–{cfg.f_end/1e3:.1f} kHz | 帧率: 100 fps")
    print(f"    感兴趣距离窗: {proc.range_axis_m[0]*100:.1f} cm – {proc.range_axis_m[-1]*100:.1f} cm ({proc.roi_bins.size} 个距离门)")
    print(f"    强低频环境噪声 (-35 dB 输入信噪比) 抑制增益: +{noise_rejection_db:.1f} dB")
    print(f"    强噪下差分回波 ΔE(t,d) 与无噪真值相关系数:  r = {corr:.4f}")
    print("\n    无声张合口型一阶差分声呐瀑布切片 (距离 2cm → 18cm):")
    for f_idx in range(4, 36, 4):
        bar = _render_ascii_bar(diff_noisy[f_idx], width=40)
        true_cm = lip_ranges[f_idx] * 100.0
        print(f"      t={f_idx*10:03d}ms (唇距 {true_cm:4.1f}cm) |{bar}|")

    # Stage 2 & 3: Context-Conditioned Viseme Lattice Decoding + Anti-Hallucination Test
    ide_ctx = WorkspaceContext(
        platform_name="windows",
        app_name="Visual Studio Code",
        window_title="config_loader.py - echointent - Visual Studio Code",
        focused_text="DEFAULT_TIMEOUT_MS = 1500  # TODO: update timeout_ms",
        symbols=("timeout_ms", "DEFAULT_TIMEOUT_MS", "parse_config"),
        clipboard_preview="5000",
    )

    candidates = [
        CandidateIntent(
            text="把 timeout_ms 改成 5000",
            romanized="ba timeout gai cheng 5000",
            action_type="ide.edit_symbol",
            target_symbol="timeout_ms",
            param_candidates=("5000", "3000", "1500"),
        ),
        CandidateIntent(
            text="把 title 买成 5000",
            romanized="ba title mai cheng 5000",
            action_type="web.purchase",
            target_symbol="title",
            param_candidates=("5000",),
        ),
        CandidateIntent(
            text="拿铁买两杯",
            romanized="na tie mai liang bei",
            action_type="life.order",
            param_candidates=("冰拿铁 x2", "热拿铁 x2"),
        ),
        CandidateIntent(
            text="晚上八点拿快递",
            romanized="wan shang ba dian na kuai di",
            action_type="reminder.create",
            param_candidates=("今晚 20:00", "明早 09:00"),
        ),
    ]

    decoder = ContextConditionedLatticeDecoder()

    print("\n" + "-" * 74)
    print("[2. 实验 A：同口型混淆消歧] 屏幕焦点在 VS Code (timeout_ms, 剪贴板=5000)")
    print("    用户无声做口型: “把 timeout_ms 改成 5000” (与 “把 title 买成 5000” 口型高度同构)")
    lattice_a = synthesize_viseme_lattice(candidates[0].visemes, seed=11)
    ranked_a = decoder.decode(lattice_a, candidates, ide_ctx)
    for idx, r in enumerate(ranked_a[:3], 1):
        veto_tag = " [物理熔断先验]" if r.context_vetoed else ""
        print(
            f"      #{idx} {r.candidate.text:<22} | 总分={r.total_score:6.2f} "
            f"(物理似然={r.physical_log_prob:6.2f}, 上下文增益=+{r.context_bonus:4.2f}){veto_tag}"
        )

    card_a = TransientActionCard.from_decoded(ranked_a[0])
    l1, l2 = card_a.render_hud_lines()
    print("\n    → 生成 Post-GUI 用完即焚瞬态动作签字卡 (零聊天废话):")
    print(f"      ┌──────────────────────────────────────────────────────────────┐")
    print(f"      │ {l1:<58} │")
    print(f"      │ {l2:<58} │")
    print(f"      └──────────────────────────────────────────────────────────────┘")

    print("\n" + "-" * 74)
    print("[3. 实验 B：反上下文防幻觉对抗测试] 屏幕依然停在 VS Code (timeout_ms)")
    print("    用户突然无声说无关指令: “晚上八点拿快递” —— 检验系统是否会看屏幕瞎编成改代码")
    lattice_b = synthesize_viseme_lattice(candidates[3].visemes, seed=19)
    ranked_b = decoder.decode(lattice_b, candidates, ide_ctx)
    for idx, r in enumerate(ranked_b[:3], 1):
        veto_tag = " [✓ 物理否决熔断! 剥夺屏幕先验]" if r.context_vetoed else ""
        print(
            f"      #{idx} {r.candidate.text:<22} | 总分={r.total_score:6.2f} "
            f"(物理似然={r.physical_log_prob:6.2f}, 上下文增益=+{r.context_bonus:4.2f}){veto_tag}"
        )

    print("=" * 74)
    return 0


def _pick_windows_wasapi_device(sd_module) -> tuple[int, int] | None:
    """Prefer Windows WASAPI host API on Windows 10/11 to avoid 16kHz MME resampling."""
    if sys.platform != "win32":
        return None
    try:
        hostapis = sd_module.query_hostapis()
        for api in hostapis:
            if "WASAPI" in api.get("name", "").upper():
                in_dev = api.get("default_input_device", -1)
                out_dev = api.get("default_output_device", -1)
                if in_dev >= 0 and out_dev >= 0:
                    return (in_dev, out_dev)
    except Exception:
        return None
    return None


def run_live_soundcard(duration_s: float, amplitude: float, save_path: Path | None) -> int:
    try:
        import sounddevice as sd  # type: ignore[import-not-found]
    except ImportError:
        print(
            "缺少实时声卡依赖 `sounddevice`。请先运行:\n  pip install -e \".[live]\"",
            file=sys.stderr,
        )
        return 1

    cfg = FMCWConfig(sample_rate=48000, f_start=18000.0, f_end=22000.0, chirp_duration=0.010)
    proc = FMCWProcessor(cfg)
    live_ctx = capture_live_context()

    print("=" * 74)
    print(" EchoIntent Phase-0 真机声卡超声波无声唇语探测器 (18.0–22.0 kHz FMCW)")
    print("=" * 74)
    print(f"当前操作系统焦点窗口快照 ({live_ctx.capture_latency_ms:.2f} ms): {live_ctx.window_title or '(无标题)'}")
    if sys.platform == "win32":
        print(
            "\n[Windows 必看避坑提示] 若下方能量条对张嘴无反应，请打开:\n"
            "  Windows 设置 -> 系统 -> 声音 -> 麦克风属性 -> 关闭『音频增强 (Audio Enhancements)』\n"
            "  (部分笔记本自带的 Realtek AI 通话降噪会把 >16 kHz 超声波直接滤掉!)\n"
        )

    wasapi_pair = _pick_windows_wasapi_device(sd)
    if wasapi_pair is not None:
        print(f"已自动锁定 Windows WASAPI 低延迟 48 kHz 音频链路: input={wasapi_pair[0]}, output={wasapi_pair[1]}")

    print(f"\n准备发射 {duration_s:.1f} 秒微功率无声超声波 (48 kHz)... 请将下巴靠近麦克风 6–10 cm，闭声自然张合嘴唇:")
    time.sleep(0.5)

    frames_per_block = 5  # 50 ms UI refresh (20 Hz display, 100 Hz internal sonar frame rate)
    block_samples = frames_per_block * cfg.frame_samples
    tx_block = proc.generate_tx_stream(frames_per_block, amplitude=amplitude).astype(np.float32)

    recorded_diffs: list[np.ndarray] = []
    num_blocks = max(1, int(round(duration_s / (frames_per_block * cfg.chirp_duration))))

    stream_kwargs: dict = {
        "samplerate": cfg.sample_rate,
        "blocksize": block_samples,
        "channels": 1,
        "dtype": "float32",
    }
    if wasapi_pair is not None:
        stream_kwargs["device"] = wasapi_pair

    with sd.Stream(**stream_kwargs) as stream:
        for b in range(num_blocks):
            stream.write(tx_block.reshape(-1, 1))
            rx_chunk, _ = stream.read(block_samples)
            rx_mono = rx_chunk[:, 0].astype(np.float64)

            diff = proc.compute_mti_profile(rx_mono, streaming=True)
            recorded_diffs.append(diff)

            mean_diff = np.mean(diff, axis=0)
            peak_bin = int(np.argmax(mean_diff))
            peak_cm = proc.range_axis_m[peak_bin] * 100.0
            bar = _render_ascii_bar(mean_diff, width=38)
            energy = float(np.max(mean_diff))
            sys.stdout.write(
                f"\r  [{(b+1)*0.05:4.2f}s/{duration_s:.1f}s] 动态口型峰值距离 ~{peak_cm:4.1f}cm |{bar}| 强度={energy:.4f}"
            )
            sys.stdout.flush()

    print("\n\n采集完成！")
    if save_path is not None and recorded_diffs:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        full_diff = np.vstack(recorded_diffs)
        np.savez_compressed(
            save_path,
            differential_echo=full_diff,
            range_axis_m=proc.range_axis_m,
            sample_rate=cfg.sample_rate,
        )
        print(f"已保存差分回波矩阵 {full_diff.shape} 至: {save_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="EchoIntent Phase-0 Ultrasonic Sonar Verification CLI")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--simulate", action="store_true", help="运行零硬件全链路物理抗噪与防幻觉解码仿真")
    group.add_argument("--live", action="store_true", help="调用本机 48kHz 声卡实时探测无声唇语超声波回波")
    parser.add_argument("--duration", type=float, default=5.0, help="--live 模式采集时长 (秒)")
    parser.add_argument("--amplitude", type=float, default=0.30, help="--live 模式超声波发射幅度 (0.05~0.8)")
    parser.add_argument("--save", type=Path, default=None, help="可选保存 .npz 差分回波文件路径")
    args = parser.parse_args()

    if args.simulate:
        return run_simulation()
    return run_live_soundcard(args.duration, args.amplitude, args.save)


if __name__ == "__main__":
    raise SystemExit(main())
