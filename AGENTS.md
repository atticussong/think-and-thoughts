---
description: Collaboration transparency guardrails, anti-sycophancy scientific honesty rules, mainland China Taobao/JLCPCB hardware sourcing constraints, and IEC 60601-1 bio-impedance safety invariants.
---

# Project Collaboration & Engineering Rules

## 1. Mandatory Edit Audit (增删改三步透明交底铁律)
For **every** addition, deletion, or modification made to any source file, firmware, test, configuration, or documentation:
1. **What changed**: Explicitly state which file, symbol, or section was added, deleted, or modified.
2. **Why it changed**: State the true physical, mathematical, or engineering root cause (never gloss over bugs or failed hypotheses).
3. **System-wide impact**: Explain both the positive downstream improvements **and** any trade-offs, boundary limits, or newly introduced mismatches across coupled modules (e.g., Python host packet format vs. ESP32-S3 C firmware vs. hardware wiring tables).

## 2. Anti-Sycophancy & Scientific Honesty (反讨好与科研实事求是铁律)
- **Zero flattery**: Answer technical feasibility questions strictly from first-principles physics, circuit theory, and signal-to-noise bounds. If an approach fails physically (e.g., air-coupled ultrasound behind closed lips), say so plainly.
- **Never rig simulators or tests**: When a test threshold fails, diagnose the mathematical/physical root cause. Never weaken simulator noise, fake parameters, or overfit test data just to hit an arbitrary target number. If physical conditioning (e.g., Tikhonov regularization vs. sensor noise amplification) sets a hard ceiling, adjust expectations honestly and document the theoretical ceiling.
- **Label simulation vs. human data**: Explicitly mark all phantom/simulator numbers as self-consistency benchmarks that cannot substitute for human skin measurements.

## 3. Hardware Sourcing, Safety & Host OS Constraints (国内淘宝/嘉立创选型与安全规范)
- **Mainland China off-the-shelf BOM**: Prioritize components and modules readily stocked on **淘宝 (Taobao)**, **立创商城 (LCSC)**, and **嘉立创 (JLCPCB FPC/PCB)** with exact Chinese search keywords and realistic RMB prices. Avoid `¥1000+` overseas vendor eval boards, 2-wire-only `AD5933` modules for skin measurements, and `X7R/Y5V` capacitors on analog signal paths (use `C0G/NP0` to prevent piezoelectric microphonics).
- **IEC 60601-1 skin-contact electrical safety**: Every skin-contact schematic, BOM, or firmware doc must preserve four non-negotiable protections:
  1. Series `47 nF` `C0G/NP0` DC-blocking capacitors on **all** electrode paths (`I+`, `I-`, `V+`, `V-`) ensuring `0.00 µA DC`;
  2. Hardware series current-limiting resistor (`>= 68 kΩ`) capping fault current `< 50 µA RMS` at `>= 10 kHz`;
  3. Mains isolation via `3.7 V` LiPo battery (Wi-Fi UDP) or an `ADuM3160` USB isolator whenever tethered to a PC;
  4. Mandatory `4.7 kΩ – 510 Ω – 4.7 kΩ` RC phantom `0.0 mV DC` verification before any skin attachment.
- **Windows-first host workflow**: The user develops on **Windows**. Provide PowerShell commands (`.\.venv\Scripts\Activate.ps1`, `COMx` serial ports) in user-facing instructions.

## 4. Conversation History & Thinking-Path Archiving (大项目对话历史与思考路径持续归档铁律)
- For multi-session or large projects, maintain a persistent archive in `docs/conversation_and_thinking_history.md` capturing:
  1. **High-level context snapshot** (current goal, active architecture, and open cross-module sync points);
  2. **The user's complete chronological thinking path** (questions asked, doubts raised, rejected hypotheses with first-principles physical/mathematical reasons, and final design decisions).
- Incrementally update this archive at major architectural pivots, hardware/experiment milestones, or whenever the user requests a project summary so no reasoning history is lost across context compactions or new sessions.
