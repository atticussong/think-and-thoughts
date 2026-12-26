# 算法管线数学规范与消融实验设计 (Algorithm & Ablation Spec)

本文档定义 `EchoIntent` 从原始超声波采样序列到受控意图输出的数学模型，以及用于验证系统有效性与科研严谨性的四组基准消融实验（对标 ACM CHI / UIST / IMWUT 评测标准）。

---

## 1. 主动超声波 FMCW 与差分回波剖面推导

### 1.1 汉宁窗包络线性调频信号（Windowed Linear Chirp）

设采样率为 $f_s$（笔记本声卡模式 $f_s = 48\text{ kHz}$，`ESP32-S3` 模式 $f_s = 50\text{ kHz}$），单帧扫频周期 $T_c = 10\text{ ms}$（对应口型动力学帧率 `100 fps`，远高于人类发音器官最高约 `15–20 Hz` 的运动带宽）。

在 $t \in [0, T_c)$ 内，瞬时频率从 $f_0 = 18.0\text{ kHz}$ 线性扫频至 $f_1 = 22.0\text{ kHz}$（带宽 $B = f_1 - f_0 = 4.0\text{ kHz}$）：

$$s_{\text{tx}}(t) = w_{\text{hann}}(t) \cdot \cos\left(2\pi \left(f_0 t + \frac{B}{2 T_c} t^2\right)\right)$$

其中汉宁包络窗 $w_{\text{hann}}(t) = 0.5 \left(1 - \cos\frac{2\pi t}{T_c}\right)$ 同时承担两项关键物理任务：
1. **消除帧边界相位突变**：避免矩形截断导致的频谱泄漏落入 `< 16 kHz` 人耳可听频段产生 `100 Hz` 脉冲蜂鸣声；
2. **抑制距离旁瓣（Range Sidelobes）**：降低镜框直达波强峰对邻近 `4–12 cm` 唇部弱反射峰的掩蔽。

### 1.2 强抗噪高通滤波与脉冲压缩（Matched-Filter Pulse Compression）

接收序列 $y(t)$ 首先通过截止频率 $f_{\text{hp}} = 17.2\text{ kHz}$ 的高阶零相位巴特沃斯/FIR 高通滤波器，将 `< 8 kHz` 的环境人声、交通噪声及自身呼吸气流噪声衰减 `> 50 dB`。

对第 $k$ 个周期帧 $y_k[n]$（长度 $N = f_s T_c$），通过频域共轭相乘实现快速匹配滤波互相关，得到距离回波剖面 $E(k, m)$：

$$E(k, m) = \left| \mathcal{F}^{-1}\left\{ \mathcal{F}\{y_k\}[q] \cdot \mathcal{F}^*\{s_{\text{tx}}\}[q] \right\}[m] \right|$$

其中第 $m$ 个延迟采样点对应的单程反射距离为：

$$d(m) = \frac{c \cdot m}{2 f_s}, \quad c \approx 343\text{ m/s}$$

在 $f_s = 48\text{ kHz}$ 下，每个采样间隔对应的空间距离步进为 $\Delta d_{\text{bin}} \approx 3.57\text{ mm}$；系统截取 $d \in [2.0\text{ cm}, 18.0\text{ cm}]$ 的感兴趣窗口（约 `45` 个距离门），完整覆盖镜框下沿至上唇、口裂、下唇与下巴尖的反射区间。

### 1.3 相干复数一阶时间差分（Coherent MTI）消除静态多径与鼻梁滑移

原始复数脉冲压缩回波 $C(k, m) = \mathcal{F}^{-1}\{\mathcal{F}\{y_k\} \cdot \mathcal{F}^*\{s_{\text{analytic}}\}\}[m]$ 中，90% 以上的能量来自镜框自身直达波及静止鼻梁/面颊零多普勒反射。直接对复数包络计算**相干动目标显示（Coherent MTI）差分幅值**：

$$\Delta M(k, m) = \left| C(k, m) - C(k - 1, m) \right|$$

* **为什么必须做相干复数差分而非实幅值差分**：对幅值包络直接做差 $|E(k) - E(k-1)|$ 会对高斯主瓣求空间导数，导致单峰分裂为双侧斜率侧峰（偏移约 $\pm 1.5\text{ cm}$）；而相干复数差分利用 `20 kHz` 载波相位旋转 $\Delta \theta = \frac{4\pi \Delta d}{\lambda}$，满足 $\Delta M(k, m) \approx 2\left|\sin\frac{\Delta \theta}{2}\right| \cdot |E_{\text{lip}}(m - m_0)|$，**峰值严格锁定在真实唇部反射中心距离 $m_0$**，同时将一切静止零多普勒背景（含镜框下滑稳定后的新基线）100% 归零。

---

## 2. 汉语拼音 / 英文 10 类无声发音动作簇（Viseme Clusters）

无声唇语缺失声带振动（清浊不分、声调缺失），且同部位塞音/鼻音在外部超声波回波上高度同构。强行让前端声学小模型直接分类数万汉字会导致严重过拟合；因此我们将发音动作映射为物理可分的 **10 类运动学同形簇（Articulatory Visemes）**：

| 簇 ID | 簇代码 | 物理发音器官动作特征 | 覆盖汉语拼音声母 / 韵母核心及英文对应音素 |
| :---: | :--- | :--- | :--- |
| `0` | `SIL` | 闭合静止 / 停顿空白 (CTC Blank) | 静音帧、词间停顿 |
| `1` | `BILABIAL` | **双唇完全闭合后弹开**（回波特征最显著） | `b`, `p`, `m` |
| `2` | `LABIODENTAL` | **上齿轻咬下唇内侧** | `f`, `v` |
| `3` | `ALVEOLAR` | **微张口，舌尖轻抵上齿龈，下颌小幅闭合** | `d`, `t`, `n`, `l` |
| `4` | `SIBILANT` | **上下齿近闭合，嘴角微扁** | `z`, `c`, `s`, `zh`, `ch`, `sh`, `r` |
| `5` | `PALATAL` | **舌面抬起，唇形扁展** | `j`, `q`, `x` |
| `6` | `VELAR` | **舌根后缩，口裂中等微开，下颌后沉** | `g`, `k`, `h` |
| `7` | `OPEN_VOWEL` | **下颌大幅下沉，大开口元音** | `a`, `ai`, `ao`, `an`, `ang` |
| `8` | `SPREAD_VOWEL` | **嘴角向两侧展平，窄开口元音** | `i`, `e`, `ei`, `en`, `eng`, `ie`, `in`, `ing` |
| `9` | `ROUND_VOWEL` | **双唇明显向前圆拢突出**（距离门前移） | `u`, `o`, `ou`, `uo`, `un`, `ong`, `ü`, `w` |

---

## 3. 上下文约束受控解码与防幻觉物理熔断

设前端编码器在时间帧 $t = 1 \dots T$ 上输出 Viseme 概率分布网格 $L_{t, v} = P(V_t = v \mid \Delta E)$，同时桌面/系统焦点抓取器在 `< 15 ms` 内提取当前结构化上下文 $C$（包含活跃窗口应用类型、光标周围符号集合 $\mathcal{S}_C$、可见 UI 动作集 $\mathcal{A}_C$ 及剪贴板摘要）。

对于候选指令 $W$（其标准发音对应的目标 Viseme 序列为 $V(W) = (v_1, \dots, v_M)$），定义联合解码目标：

$$\text{Score}(W \mid \Delta E, C) = \bar{\ell}_{\text{phys}}(V(W) \mid L) + \lambda \cdot \phi_{\text{ctx}}(W, C)$$

其中：
* $\bar{\ell}_{\text{phys}}(V(W) \mid L) = \frac{1}{M} \max_{\pi \in \mathcal{B}^{-1}(V(W))} \sum_{t} \log L_{t, \pi_t}$ 为**长度归一化物理口型路径对数似然**（动态规划对齐得分）；
* $\phi_{\text{ctx}}(W, C)$ 为候选指令命中当前焦点上下文符号/工具意图的先验增益；
* **防幻觉物理否决熔断器（Physical Veto Guardrail）**：
  设定硬性物理下界阈值 $\tau_{\text{phys}}$。若某个高度契合当前屏幕上下文的候选词 $W_{\text{ctx}}$ 满足：
  $$\bar{\ell}_{\text{phys}}(V(W_{\text{ctx}}) \mid L) < \tau_{\text{phys}}$$
  则判定**“用户实际嘴型绝非该屏幕热门指令”**，立即剥夺其上下文先验加成（令 $\lambda = 0$），防止大模型无视嘴型看图瞎编；若全局最高物理匹配度仍低于安全置信门限，则在弹出的 **2 行瞬态签字卡** 上高亮标记 `[需核对]`，由用户一键确认或滚轮切换次优候选。

---

## 4. 四大基准与消融实验方案（Benchmark & Ablation Protocol）

后续完成硬件采集后，按以下四张消融表组织测试数据（可直接支撑开源技术报告或顶会论文实验章节）：

1. **消融实验 1：上下文先验增益（Bare SSI vs. Context-Conditioned SSI）**
   * 在包含 `50` 条高同形混淆开发/办公指令集（如含大量 `b/p/m` 与代码变量名的指令）上，对比：
     * `Baseline-A`：仅超声波 Viseme CTC 贪心解码（无语言模型）；
     * `Baseline-B`：超声波 Viseme 网格 + 通用无上下文 LLM 解码；
     * `EchoIntent (Ours)`：超声波 Viseme 网格 + 实时屏幕上下文受控解码。
   * 核心指标：词错误率（`WER` / `CER`）与端到端工具调用槽位准确率（`Intent-Slot Accuracy`）。
2. **消融实验 2：反上下文对抗防幻觉测试（Out-of-Context Adversarial Benchmark）**
   * 在保持屏幕显示强误导上下文（如 IDE 停留在 `deleteDatabase()` 报错行）时，受试者无声说出 `30%` 比例与屏幕完全无关的日常指令（如*“提醒我今晚八点拿快递”*）。
   * 核心指标：误触发屏幕危险动作的**幻觉劫持率（Prior Hijack Rate，目标 `< 1%`）**与无关指令还原准确率。
3. **消融实验 3：极端声学环境鲁棒性（Acoustic Immunity Test）**
   * 对比传统近讲麦克风气声识别（Whisper ASR）与 `EchoIntent` 超声波通道在 **安静室内 (`35 dBA`)**、**嘈杂咖啡馆人声 (`70 dBA`)** 与 **地铁/外放音乐强噪 (`85 dBA`)** 三档环境下的准确率衰减曲线。
4. **消融实验 4：跨佩戴周期与系统延迟剖析（Cross-Session & Latency Profiling）**
   * 摘下眼镜并重新佩戴 `10` 次（不重录校准数据），对比有无“一阶时间差分 $\Delta E$”时的准确率变化；
   * 统计松开物理离合键至屏幕弹出 2 行瞬态动作签字卡的端到端延迟分解（`DSP 滤波互相关 < 8 ms` + `上下文快照 < 15 ms` + `网格受控解码 < 250 ms` → 总延迟目标 `< 350 ms`）。
