# EchoIntent

> **Context-Conditioned Active Ultrasonic Silent Speech Interface for Post-GUI Agentic Interaction**  
> **上下文约束的主动超声波无声人机接口与瞬态执行系统**

`EchoIntent` 探索后智能手机与后 GUI 时代的一种全新人机输入与执行媒介：**不贴面部电极、不发出一丝可闻声音、不钻菜单翻找软件**。

佩戴者只需在一副普通平光眼镜框（或轻量单色光波导 HUD 眼镜）下沿搭载两颗米粒级高频数字硅麦与微型扬声器。按住物理离合键（Clutch）的 `1.5 s` 内，镜框发射人耳不可闻的 `18.0–22.5 kHz` 调频连续波超声波（FMCW Chirp），通过**一阶时间差分回波剖面**捕获无声口型运动，并将其编码为**发音部位音素簇网格（Viseme Lattice）**；随后与毫秒级提取的**当前屏幕焦点结构化上下文**进行受控联合解码，消解无声唇语天生的同口型歧义，最终以**用完即焚的 2 行瞬态动作签字卡（Post-GUI Transient Action Card）**驱动后台 Agent Harness 完成跨工具执行。

---

## 核心科学假说与破局点

传统无声语音识别（Silent Speech Interfaces, SSI）在开放大词表下长期困于 **35%–42% 的词错误率（WER）**，原因在于无声口型存在严重的**同形音素混淆（Viseme Ambiguity）**（例如双唇闭合簇 `b / p / m`、舌尖齿龈簇 `d / t / n / l` 在无声状态下几何轨迹高度相似，且缺失声带基频声调）。

但在真实的**操控 AI Agent / 计算机交互**场景中，机器并非对现场一无所知：

$$\hat{W} = \arg\max_{W} \underbrace{P(X_{\text{ultrasonic}} \mid W)}_{\text{超声波物理口型网格约束}} \cdot \underbrace{P(W \mid C_{\text{screen}})}_{\text{实时屏幕焦点上下文先验}}$$

1. **免贴肤、强抗噪的主动声呐前端**：眼镜架在鼻梁与双耳三点骨性支点上，几何位置远比贴脸干电极肌电（sEMG）稳定；前端 `17.2 kHz` 高通滤波器直接切掉 `< 8 kHz` 的一切地铁轰鸣、街头嘈杂与旁人交谈。
2. **一阶时间差分抗滑移**：计算相邻 Chirp 周期的差分回波 $\Delta E(t, d) = E(t, d) - E(t-1, d)$，将镜框自身强反射及眼镜沿鼻梁轻微下滑的静态背景彻底归零，只保留唇颌动态位移特征。
3. **物理网格硬约束 + 防幻觉熔断（Anti-Hallucination Fuse）**：前端模型不盲猜汉字，仅输出 `10` 类发音动作簇的帧级概率网格；后端解码器结合当前活跃窗口符号表（IDE 变量名、UI 按钮树、剪贴板）消歧。当用户说出与当前屏幕完全无关的指令时，**物理匹配度否决阈值**自动熔断屏幕先验，杜绝大模型“看屏幕瞎编”。
4. **反聊天（Anti-Chat）瞬态签字台**：拒绝啰嗦的对话框往返，意图直接编译为 2 行结构化待执行卡片，支持滚轮/微触控切换候选参数、一键回车执行并即刻销毁界面。

---

## 仓库目录结构

```text
.
├── docs/
│   ├── hardware_bom_and_wiring.md       # <¥130 ESP32-S3 完整BOM、同源全双工I2S接线图与镜框声学几何
│   └── algorithm_and_ablation_spec.md   # FMCW数学推导、10类Viseme映射表与四大顶会级消融实验规范
├── firmware/
│   └── esp32s3_ultrasonic/              # ESP-IDF 同源时钟全双工 50kHz I2S 超声收发固件骨架
│       ├── CMakeLists.txt
│       └── main/
│           ├── CMakeLists.txt
│           └── ultrasonic_i2s_node.c
├── src/
│   └── echointent/
│       ├── dsp/
│       │   └── fmcw.py                  # 18-22kHz FMCW生成、高通抗噪、FFT脉冲压缩与时间差分回波
│       ├── context/
│       │   └── snapshot.py              # <15ms 跨平台屏幕焦点上下文契约与轻量快照提取器
│       ├── decoder/
│       │   └── viseme_lattice.py        # 汉语拼音/英文10类发音簇编译器 + 防幻觉上下文受控解码器
│       └── hud/
│           └── action_card.py           # Post-GUI 用完即焚瞬态动作签字卡状态机
├── tools/
│   └── phase0_live_sonar.py             # Phase-0 零硬件等待：笔记本48kHz声卡实时声呐测试 & 全链路仿真器
├── tests/
│   ├── test_fmcw_dsp.py                 # 声呐测距精度、+40dB低频噪音免疫与静态滑移消除单元测试
│   └── test_context_decoder.py          # 同口型上下文消歧与反上下文防幻觉熔断单元测试
└── pyproject.toml
```

---

## 5 分钟快速上手（Phase 0：零额外硬件验证）

在采购 `ESP32-S3` 与数字硅麦之前，可直接运行全链路物理仿真或调用本机笔记本 `48 kHz` 声卡观测自己的无声口型超声波回波：

### 1. 安装核心环境并运行自动化仿真测试

```bash
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 运行物理声呐抗噪与防幻觉解码测试集
pytest -v

# 运行端到端全链路仿真报告（含 +40dB 咖啡馆噪音干扰下的无声指令消歧与瞬态签字卡生成）
python tools/phase0_live_sonar.py --simulate
```

### 2. 调用笔记本/外接声卡实时观测无声唇语声呐（真机模式）

```bash
pip install -e ".[live]"
python tools/phase0_live_sonar.py --live --duration 6.0
```

> **操作提示**：将电脑音量调至 40%–60%，下巴距离麦克风约 `6–10 cm`（模拟眼镜下框位置），闭紧声带不发声，仅自然张合嘴唇默念词语，即可在终端实时看到 `18–22 kHz` 差分超声波回波热力条随口型同步跳动；即使旁边用手机外放音乐，超声波差分通道依然保持干净。

---

## 演进路线图

* **Phase 0（当前已就绪）**：`48 kHz` PC 声卡实时 FMCW 差分回波验证 + 10 类 Viseme 网格与防幻觉上下文解码算法基座。
* **Phase 1（硬件打样，BOM < ¥130）**：基于 `Seeed XIAO ESP32S3` + 双路 `ICS-43434` + `MAX98357A` 组装平光镜框有线 USB `50 kHz` 原型，采集个人无声拼音音节库。
* **Phase 2（端侧神经编码器）**：训练轻量 `2D-CNN + BiGRU + CTC` 模型，实现从双声道差分回波 $\Delta E(t, d)$ 到 Viseme 概率网格的实时流式推理，完成四大消融实验。
* **Phase 3（无线化与随身 HUD 合体）**：启用 `ESP32-S3` Wi-Fi UDP / 板载 `esp-dsp` 特征压缩无线推流，对接桌面全局悬浮层及轻量开源单绿光波导 HUD 眼镜（如 Even Realities G1 开放协议）与指尖微触控确认环。
