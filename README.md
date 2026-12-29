# EchoIntent (v0.2 — Submental Bio-Z Edition)

> **Shift-Resilient Submental Tetrapolar Bio-Impedance Silent Speech & Context-Gated Post-GUI Agent Interface**  
> **跨周期抗移位下颌四线生物电阻抗闭嘴无声交互与上下文受控执行系统**

本项目针对现有无声语音接口（Silent Speech Interfaces, SSI）在真实日常使用中的三大物理瓶颈——**张嘴空口型下颌疲劳与社交尴尬**、**空气耦合超声波对闭嘴口腔内部舌动的声阻抗盲区**、以及**口内牙套传感器的卫生封装风险与步行骨震崩溃**——采用**下颌底凹陷盲区（Submental / 舌骨上肌三角区）贴肤四线开尔文生物电阻抗阵列 + 同位 6 轴 IMU** 路线，构建一套真正支持**完全闭嘴（`0–1 mm` 唇裂）**微动作发音、抗汗液短路、抗跨天重贴移位的人机意图输入与瞬态 Agent 签字系统。

---

## 核心物理机制与三大研究切口

在完全闭嘴或近乎静止的微自言自语状态下，外部嘴唇几乎无位移，但口腔内部占发音区分度 `80%` 以上的**舌尖抬升（齿龈音）、舌面拱起（硬腭音）与舌根后缩（软腭音）**直接驱动下颌底部的**舌骨上肌群（下颌舌骨肌、颏舌肌、二腹肌前腹）**发生显著的三维几何形变与肌纤维电导率重分布：

$$\hat{W} = \arg\max_{W} \underbrace{P\big(\tilde{\mathbf{h}}(\Delta \mathbf{Z}_{\text{4-wire}}, \mathbf{a}_{\text{IMU}}) \;\big|\; W\big)}_{\text{抗移位下颌深层舌动网格约束}} \cdot \underbrace{P(W \mid C_{\text{screen}})}_{\text{实时屏幕焦点上下文先验}}$$

1. **四线开尔文（4-Wire Kelvin）抗出汗深层阻抗传感**：区别于易被表皮汗液分流短路的被动微伏级两电极肌电（`sEMG`），系统通过外侧激励电极对注入满足 `IEC 60601-1` 医疗安全规范的 `50 kHz`、`<= 50 µA RMS` 隔直交流微电流，由内侧高输入阻抗（`>100 MΩ`）测量电极对拾取深层组织压降，从电路拓扑上一阶消除表皮角质层与汗液接触阻抗 $Z_{\text{skin}}$ 波动。
2. **跨天重贴抗移位极速残差对齐（攻击 `EIJaw` UIST '26 最大未解痛点）**：针对下颌柔性贴片次日重贴 `±3–6 mm` 偏移导致的灵敏度场畸变，设计**左右镜像对称增益均衡 + 共享 $8\times 8$ 空间灵敏度场岭残差算子**（$\Delta\tilde{\mathbf{Z}} = \Delta\mathbf{Z}(\mathbf{I}_8 + \alpha\mathbf{W}_{\text{res}})$），冻结后端解码器权重，仅需 `< 10 秒`（5 组双音节锚点）闭式求解即可将移位 MSE 削减 `> 80%`。
3. **同位 IMU 步态/吞咽门控 + Windows 屏幕上下文物理熔断解码**：利用同位 6 轴 IMU 自适应抵消 `1.2–2.8 Hz` 走路惯性伪影并精准静音**吞咽口水巨幅舌骨浪涌**（攻克 `InvisiSpeech` UIST '26 步行准确率从 `91.5%` 暴跌至 `47.6%` 的死穴）；后端结合 Windows 原生 `< 5 ms` 屏幕焦点符号表消解清浊送气同形音（`b/p`、`d/t`、`g/k`），并通过**物理否决熔断器（Physical Veto Fuse）**杜绝大模型脱离真实舌动看屏幕瞎编。

---

## 电学安全硬约束（动手必读）

> **警告**：任何向人体皮肤注入微电流的实验电路必须严格遵守 [docs/hardware_bom_and_wiring.md](docs/hardware_bom_and_wiring.md) 中的 **`IEC 60601-1` 四条物理隔离铁律**：
> 1. 所有贴肤引脚必须串联 **`47 nF` C0G/NP0 陶瓷隔直电容**（确保稳态直流漏电严格为 `0 µA`）；
> 2. 激励端串联 **`>= 68 kΩ` 硬件限流电阻**（锁死最大故障交流电流 `< 50 µA RMS`）；
> 3. 贴肤测试时**严禁不加隔离直插连接市电的电脑 USB 口**（必须使用 `3.7 V` 锂电池 Wi-Fi UDP 无线供电，或串接 **`ADuM3160` USB 磁耦隔离器**）；
> 4. 上电首测必须先接 **`200 Ω – 1 kΩ` 阻容假体负载（RC Phantom）** 校验零直流偏置后再接触皮肤。

---

## 仓库目录结构

```text
.
├── docs/
│   ├── conversation_and_thinking_history.md # 项目全局上下文概括与从v0.1超声到v0.2贴肤阻抗的完整思考演进档案
│   ├── hardware_bom_and_wiring.md       # IEC 60601-1安全检查表、<¥195两阶段BOM、四线开关时序与嘉立创FPC几何
│   ├── algorithm_and_ablation_spec.md   # 正交锁相I/Q解调、IMU吞咽门控、5-Shot残差抗移位与四大消融实验规范
│   └── frontier_papers_reading_list.md  # 2025-2026 UIST/CHI 无声语音与Agent协同8篇必读顶会精读清单
├── firmware/
│   ├── esp32s3_submental_eit/           # [主力] XIAO ESP32S3 四线开尔文多路轮询 + I2C IMU 同步推流固件
│   └── esp32s3_ultrasonic/              # [v0.1基线归档] 50kHz 同源全双工 I2S 空气超声波固件骨架
├── src/
│   └── echointent/
│       ├── dsp/
│       │   ├── bioimpedance.py          # [主力] 四线正交锁相I/Q解调、脱落检测、IMU步态/吞咽门控与下颌物理仿真器
│       │   └── fmcw.py                  # [对比基线] 18-22kHz 空气超声波FMCW差分处理器（用于闭嘴失效定量对比）
│       ├── calibration/
│       │   └── shift_adapter.py         # 对称空间协方差白化 + 5-Shot 极速残差特征抗移位对齐器
│       ├── context/
│       │   └── snapshot.py              # Windows Win32 原生 <5ms 焦点窗口标题与剪贴板符号锚点提取器
│       ├── decoder/
│       │   └── viseme_lattice.py        # 10类发音动作簇编译器、下颌原型编码桥接与防幻觉上下文受控CTC解码器
│       └── hud/
│           └── action_card.py           # Post-GUI 用完即焚2行瞬态动作签字卡状态机
├── tools/
│   ├── phase0_submental_bench.py        # [主力] 四大物理消融实验一键仿真台 & ESP32-S3 串口/UDP实时阻抗观测台
│   └── phase0_live_sonar.py             # [基线对比] 电脑48kHz声卡空气超声波实时观测工具
├── tests/
│   ├── test_bioimpedance_dsp.py         # 锁相精度、87.5%出汗接触阻抗暴跌免疫、走路与吞咽门控单元测试
│   ├── test_shift_calibration.py        # 跨天重贴 ±5mm 偏移下的 5-Shot 残差对齐恢复单元测试
│   ├── test_context_decoder.py          # 同形发音簇屏幕上下文消歧与反上下文防脑补熔断单元测试
│   └── test_fmcw_dsp.py                 # 空气超声波基线单元测试
└── pyproject.toml
```

---

## Windows 快速上手（零硬件等待：立刻运行四大物理消融基准）

在采购的元器件到货之前，可直接在 Windows PowerShell 中运行完整的下颌灵敏度场物理仿真、出汗/移位消融实验与上下文解码基准：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 1. 运行全量自动化单元测试（四线抗出汗、IMU吞咽门控、5mm重贴移位校准、防幻觉解码）
pytest -v

# 2. 运行四大核心消融实验并输出定量对比报表与瞬态签字卡预览
python tools\phase0_submental_bench.py --simulate
```

硬件到货并通过假体安全校验后，通过电池 Wi-Fi UDP 或隔离 USB 串口接入实时观测：

```powershell
# 隔离 USB 串口模式（需串接 ADuM3160 隔离器）
python tools\phase0_submental_bench.py --serial COM5

# 3.7V 锂电池完全无线隔离 UDP 模式（推荐）
python tools\phase0_submental_bench.py --udp-port 9527
```

---

## 三阶段落地路线图

* **Stage 0（当前已就绪）**：下颌 8 电极四线灵敏度场物理仿真、出汗/走路/吞咽/重贴移位四大消融算法管线与 Windows 上下文防幻觉解码基座。
* **Stage 1A（面包板与心电凝胶贴快验，总 BOM `< ¥195`）**：使用 `Seeed XIAO ESP32S3` + 四线生物阻抗前端 + `LSM6DS3` IMU + 医院一次性 `Ag/AgCl` 纽扣心电凝胶贴，先在 `510 Ω` 阻容假体上确认 `0.0 mV DC`，再在纯闭嘴状态下实测个人舌尖/舌面/舌根动作波形。
* **Stage 1B（嘉立创柔性 FPC 隐形贴片与真人跨天数据集）**：使用嘉立创免费/低价 FPC 打样 `8` 触点对称弯月形下颌隐形柔性电极贴，采集跨 7 天重贴与步行状态下的中文/英文指令集，完成顶会级实测消融论文与开源硬件发布。
