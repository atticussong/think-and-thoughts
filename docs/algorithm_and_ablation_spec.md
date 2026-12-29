# 算法推导与四大消融实验规范（下颌四线生物电阻抗 + 抗移位校准 + 上下文防幻觉解码）

本文档定义 `EchoIntent v0.2` 从下颌贴肤原始采样信号到瞬态动作签字卡的完整数学链路及四组可复现消融实验指标。

---

## 1. 四线开尔文抗出汗原理与数字正交锁相解调（Digital Lock-In `I/Q`）

### 1.1 为什么四线法不怕下巴出汗？

在两线（2-Wire）电路中，测得的总阻抗为表皮接触阻抗与深层肌肉阻抗之和：

$$Z_{\text{2-wire}}(t) = Z_{\text{skin},1}(t) + Z_{\text{deep}}(t) + Z_{\text{skin},2}(t)$$

其中表皮角质层阻抗 $Z_{\text{skin}} \approx 2\text{–}15\text{ k}\Omega$，一旦出汗或贴片受压，汗液电解质会使 $Z_{\text{skin}}$ 骤降数千欧姆，彻底淹没深层舌骨上肌群仅 `5–25 Ω` 的发音动态变化 $\Delta Z_{\text{deep}}(t)$。

而在**四线开尔文（Tetrapolar）**拓扑下：
* 外侧激励对 `(I+, I-)` 由恒流源注入幅值恒定的高频微电流 $i_{\text{exc}}(t) = I_0 \cos(2\pi f_0 t)$（$I_{\text{rms}} \le 50\ \mu\text{A}, f_0 = 50\text{ kHz}$），即使 $Z_{\text{skin}, I\pm}$ 随出汗剧烈变化，只要未超出恒流源顺从电压，流入深层组织的电流 $I_0$ 保持恒定；
* 内侧测量对 `(V+, V-)` 接入输入阻抗 $Z_{\text{in}} > 100\text{ M}\Omega$ 的仪表放大器，流经测量电极表皮接触阻抗 $Z_{\text{skin}, V\pm}$ 的分流电流趋近于零：

$$V_{\text{sense}}(t) \approx i_{\text{exc}}(t) \cdot Z_{\text{deep}, c}(t) \cdot \frac{Z_{\text{in}}}{Z_{\text{in}} + Z_{\text{skin}, V+} + Z_{\text{skin}, V-}} \approx i_{\text{exc}}(t) \cdot Z_{\text{deep}, c}(t)$$

即使 $Z_{\text{skin}}$ 从干爽时的 `12 kΩ` 暴跌 `87.5%` 至大汗淋漓时的 `1.5 kΩ`，分压误差变化量也小于 **`0.015%`**！

### 1.2 数字正交混频（`I/Q` Lock-In Demodulation）

对第 $c \in \{0,\dots,7\}$ 通道在采样率 $f_s$ 下采集的电压序列 $v_c[n]$，乘以同源数字正交本振并在单时隙窗口 $N_w$ 内积分低通抽取至 `100 Hz` 舌动帧率（帧索引 $t$）：

$$I_c(t) = \frac{2}{N_w G_{\text{amp}} I_0} \sum_{n=0}^{N_w - 1} w[n] \, v_c[n] \cos\!\left(\frac{2\pi f_0 n}{f_s}\right), \qquad Q_c(t) = -\frac{2}{N_w G_{\text{amp}} I_0} \sum_{n=0}^{N_w - 1} w[n] \, v_c[n] \sin\!\left(\frac{2\pi f_0 n}{f_s}\right)$$

由此恢复深层组织复阻抗的电阻分量 $R_c(t) = I_c(t)$、电抗分量 $X_c(t) = Q_c(t)$、模值 $|Z_c(t)| = \sqrt{I_c^2 + Q_c^2}$ 与相角 $\phi_c(t) = \operatorname{atan2}(Q_c, I_c)$。所有偏离 $f_0$ 的工频 `50 Hz` 干扰、肌电低频漂移与宽带热噪声均被正交窄带积分滤除。随后以句首静息基线帧中位数 $Z_{c,\text{rest}} = \operatorname{median}(Z_c[0:8])$ 去除静态解剖阻抗，提取纯动态舌位特征向量 $\mathbf{h}(t) = [\Delta \mathbf{R}(t), \Delta \mathbf{X}(t)] \in \mathbb{R}^{16}$。

---

## 2. 同位 IMU 因果高通解耦步态抵消与吞咽门控（`MotionSwallowGate`）

1. **吞咽巨幅伪影前置切除（Swallow Veto）**：人类正常吞咽唾液时，舌骨（Hyoid bone）会向上前方剧烈抬升 `10–15 mm`，导致全通道共模阻抗出现幅值高达 `+10 ~ +15 Ω` 的同相单峰浪涌。与局部舌肌发音不同，吞咽会使**所有通道（含 25% 分位数通道）**同时大幅正偏。当全通道平均绝对偏移 $\bar{E}_{\text{cm}}(t) > 9.5\ \Omega$、25% 分位通道幅值 $> 0.60\,\tau_{\text{swallow}}$ 且跨通道同号相干度 $> 0.72$ 时，将前后 `±6` 帧窗口标记为 `swallow_mask = True` 并冻结自适应滤波器权重更新，输出强制归零为静音帧 `SIL`。
2. **因果高通解耦多抽头 RLS 步行抵消（AC-Decoupled Multi-Tap Causal RLS）**：走路时 `1.2–2.5 Hz` 的垂直冲击与俯仰摆动牵拉下颌软组织产生同频阻抗纹波。由于发音特征 $\mathbf{h}(t)$ 具有显著正均值，而短窗基线扣除后的 IMU 参考 $\mathbf{u}_{\text{base}}(t)$ 可能携带步态初相直流偏置，直接做原始 RLS 会引入虚假直流互相关并吞噬语音能量。因此系统对 IMU 与阻抗特征同步施加一阶因果高通滤波（极点 $\alpha_{\text{hp}} = 0.92$）并在带双讲保护（`robust_speech_guard`）的零均值交流域更新双抽头权重矩阵 $\mathbf{W}_{\text{imu}}(t) \in \mathbb{R}^{12 \times 16}$，再作用于基线对齐的 $\mathbf{u}_{\text{base}}(t)$ 以同时消除交流颠簸与初相基线偏移：

$$\hat{\mathbf{h}}_{\text{motion}}(t) = \mathbf{u}_{\text{base}}(t)^\top \mathbf{W}_{\text{imu}}(t), \qquad \mathbf{h}_{\text{clean}}(t) = \mathbf{h}(t) - \hat{\mathbf{h}}_{\text{motion}}(t)$$

---

## 3. 跨周期重贴抗移位极速校准（`SpatialShiftAdapter`）

当下颌柔性贴片在次日重贴发生平移 $(\Delta x, \Delta y)$ 与偏航角 $\Delta \theta$（典型值 `±3–5 mm`, `±8°`）时，根据 Geselowitz 灵敏度场定理，8 个四线通道对深层复电导率源的灵敏度矩阵 $\mathbf{J}_{\text{shift}} \in \mathbb{R}^{8 \times M}$ 纯属空间几何实算子，对实部 $\Delta \mathbf{R}$ 与虚部 $\Delta \mathbf{X}$ 施加完全相同的空间线性混合（注：实验表明在小样本 5 句校准下引入高维非线性 `tanh` 基与偏置项反而会过拟合噪声并拉低泛化准确率）。

因此我们设计物理同构的两级低负担校准机制：
1. **Stage A（零样本左右对称增益均衡）**：在无任何校准样本时，利用左右镜像通道对 `(CH0, CH1)`、`(CH4, CH5)`、`(CH6, CH7)` 的有效帧均方根几何均值均衡单侧贴合压力倾斜；
2. **Stage B（5-Shot 共享空间灵敏度场岭残差算子，耗时 `< 10 s`）**：冻结后端发音簇分类/解码主干不变，用户仅需闭嘴默念 `5` 组覆盖全部 9 类非静音发音簇的双音节锚点，自动滤除静息底噪帧并重采样对齐后，将实部与虚部堆叠为 `[2N, 8]` 空间观测矩阵，通过带 Tikhonov 正则化（$\lambda = 0.5$，抑制互易近共线通道的噪声放大）的闭式岭回归求解共享 $8 \times 8$ 空间残差矩阵 $\mathbf{W}_{\text{res}} \in \mathbb{R}^{8 \times 8}$：

$$\Delta \tilde{\mathbf{R}}(t) = \Delta \mathbf{R}(t)\big(\mathbf{I}_8 + \alpha \mathbf{W}_{\text{res}}\big), \qquad \Delta \tilde{\mathbf{X}}(t) = \Delta \mathbf{X}(t)\big(\mathbf{I}_8 + \alpha \mathbf{W}_{\text{res}}\big)$$

$\mathbf{W}_{\text{res}}$ 仅含 `64` 个自由参数，在 CPU 上闭式求解耗时 **`< 1 ms`**，未覆盖方向安全退化为恒等映射 $\mathbf{I}_8$。

---

## 4. 闭嘴舌位发音动作簇与上下文物理熔断解码

| 簇 ID | 枚举名 | 对应汉语拼音 / 英文音素 | **下颌四线阻抗物理可分性（相比空气超声波的质的飞跃）** |
| :---: | :--- | :--- | :--- |
| `0` | `SIL` | 闭嘴静息 / 吞咽静音帧 | 全通道动态 $\Delta Z \approx 0$ |
| `1` | `BILABIAL` | `b, p, m` | 颏肌与口轮匝肌下部等长收缩，前颏横轴 `CH2` 特征显著 |
| `2` | `LABIODENTAL` | `f, v` | 下唇内收微触上齿，前外侧通道轻度不对称激活 |
| `3` | `ALVEOLAR` | `d, t, n, l` | **舌尖抵上齿龈**：颏舌肌前束发力，`CH0/CH1/CH2` 前部正阻抗峰（空气超声波闭嘴时完全盲区） |
| `4` | `SIBILANT` | `z, c, s, zh, ch, sh, r` | 舌尖前伸或卷舌窄缝，下颌舌骨肌前部支撑响应 |
| `5` | `PALATAL` | `j, q, x, y` | **舌面中部向硬腭高拱**：交叉斜轴 `CH4/CH5` 特异性高响应 |
| `6` | `VELAR` | `g, k, h` | **舌根向软腭大幅后缩抬升**：后舌骨上横轴 `CH3` 与深层对角 `CH6/CH7` 强响应 |
| `7` | `OPEN_VOWEL` | `a, ai, ao, an, ang` | 闭嘴微动时二腹肌前腹张力增加、舌体整体低平下沉 |
| `8` | `SPREAD_VOWEL` | `i, e, ei, en, eng` | 舌体前高前移，前纵轴与斜轴协同激活 |
| `9` | `ROUND_VOWEL` | `u, o, ou, ong, ü, w` | 舌体后高后聚伴颏肌协同收缩 |

残余的同部位清浊/鼻音混淆（例如同样是双唇+齿龈+软腭轨迹的 `"把 timeout 改掉"` vs `"怕 dime-out 开掉"`）交由后端的 **`ContextConditionedLatticeDecoder`** 结合 Windows 实时屏幕焦点符号表 `WorkspaceContext` 联合评分，并由 **`physical_veto_threshold`** 与 **`max_oracle_deficit`** 双重防幻觉熔断器兜底。

---

## 5. 四大基准与消融实验协议（`phase0_submental_bench.py --simulate` 仿真基准实测值）

> **科研诚实性说明**：以下数值由 `SubmentalPhantomSimulator` 三维 Geselowitz 偶极灵敏度场与电路负载仿真器生成，用于验证算法链路与物理规律自洽性；**绝不可替代真人皮肤实测数据**，Stage-1A/1B 硬件采集后需在真实受试者数据上重新标定汇报。

1. **消融实验 1：纯闭嘴（`0.0 mm` 唇裂）内部舌位分辨力对比（Submental 4-Wire Bio-Z vs Air Ultrasound Baseline）**
   * 外部嘴唇完全闭合（内部舌动向唇外空气泄漏 `-46 dB`），交替执行 `ALVEOLAR`、`PALATAL`、`VELAR` 三类内部舌体动作；仿真结果：空气耦合 FMCW 超声波准确率退化至 **`42.7%`**（接近三分类随机盲猜 `33.3%`），下颌 8 通道四线阻抗在仿真噪声下达 **`100.0%`**。
2. **消融实验 2：大汗淋漓接触阻抗骤降 `87.5%` 鲁棒性测试（4-Wire Kelvin vs 2-Wire）**
   * 表皮接触阻抗从 `12.0 kΩ` 非对称骤降至 `1.5 kΩ`（模拟出汗）；仿真结果：传统 2 线阻抗波形与干爽基准皮尔逊相关系数跌至 **`r = -0.1353`**（完全被汗液分流淹没），而四线开尔文正交锁相解调波形相关系数保持 **`r = 0.9998`**（一阶消除表皮接触阻抗）。
3. **消融实验 3：跨天重贴偏移恢复（`dx = +4.5 mm, dy = -3.0 mm, θ = +8.0°`）**
   * 冻结 Day-0 原型编码器权重，注入 `5.4 mm + 8°` 跨天贴片移位并叠加语速变化（`5` vs `6` 帧/音素）；仿真结果：移位后未校准帧级准确率从 `100.0%` 跌至 **`62.5%`**，经 5-Shot（`< 10 s`）共享 $8 \times 8$ 空间残差对齐后特征 MSE 降低 **`> 80%`**，帧级准确率恢复至 **`87.5%`**（受互易通道秩亏与噪声放大正则化折中约束），端到端 CTC 指令解码率恢复 `100%`。
4. **消融实验 4：`1.8 Hz` 步行颠簸 + 吞咽口水门控 + 反上下文对抗防幻觉测试**
   * 因果高通解耦 RLS 将稳态步行伪影 RMSE 削减 **`> 50%`**，句尾吞咽浪涌（`16` 帧）被 100% 静音门控；IDE 焦点上下文成功消解 100% 同形清浊竞争项（`"把 timeout 改掉"` 胜过 `"怕 dime-out 开掉"`，`context_bonus = +0.500`），而看着代码屏幕默念 `"晚上八点买牛奶"` 时代码高先验项被物理否决熔断（`context_vetoed = True`）。
