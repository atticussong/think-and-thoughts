# `esp32s3_submental_eit` — XIAO ESP32S3 四线生物电阻抗与 6 轴 IMU 采集固件

本目录提供适配 **`Seeed Studio XIAO ESP32S3`** 的 ESP-IDF (v5.1+) 采集端固件骨架，按 `100 fps` 轮询 8 组下颌四线开尔文电极对并同步读取 `LSM6DS3` 六轴 IMU，输出带 `CRC16-CCITT` 校验的 `54-byte` 二进制数据帧供 [phase0_submental_bench.py](../../tools/phase0_submental_bench.py) 实时解析。

## 上电贴肤前必做安全核验

1. 确认所有电极引线已串联 **`47 nF` C0G/NP0 隔直电容**，且恒流激励端已串联 **`>= 68 kΩ` 限流电阻**；
2. 先将电极夹在 **`510 Ω` 阻容假体测试负载**上，用万用表直流 mV 档确认负载两端 **`V_DC = 0.0 mV`**；
3. 有线连接 Windows 电脑时，**必须串接 `ADuM3160` USB 磁耦隔离器模块**（或改用 `3.7 V` 锂电池独立供电）。

## Windows ESP-IDF 编译与烧录（PowerShell）

打开安装好的 **ESP-IDF 5.x PowerShell**：

```powershell
cd firmware\esp32s3_submental_eit
idf.py set-target esp32s3
idf.py build

# 确认设备管理器中的串口号（如 COM5），串接 ADuM3160 隔离器后烧录：
idf.py -p COM5 flash
```

烧录完成后，回到仓库根目录启动实时波形监控：

```powershell
python tools\phase0_submental_bench.py --serial COM5
```
