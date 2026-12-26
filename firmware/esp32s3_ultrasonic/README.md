# EchoIntent ESP32-S3 Ultrasonic Eyewear Firmware

针对 `Seeed Studio XIAO ESP32S3` 编写的 `50 kHz` 同源时钟全双工 `I2S` 超声波收发固件（基于 **ESP-IDF v5.x**）。

## Windows 下编译与烧录步骤

1. 在 Windows 安装官方 **ESP-IDF 5.2+**（推荐使用 VS Code 的 `ESP-IDF` 扩展或桌面 `ESP-IDF 5.x PowerShell`）。
2. 将 `XIAO ESP32S3` 通过 USB-C 连入电脑（设备管理器中查看端口号，例如 `COM5`）：

```powershell
cd firmware/esp32s3_ultrasonic
idf.py set-target esp32s3
idf.py build
idf.py -p COM5 flash
```

3. 硬件接线严格参照 [docs/hardware_bom_and_wiring.md](../../docs/hardware_bom_and_wiring.md)：
   * 松开 `D0 (GPIO1)` 离合按键时，`D4 (GPIO5)` 自动拉低硬件关断 `MAX98357A`，整机零超声波辐射；
   * 按住离合按键期间，固件以 `100 fps`（每帧 `500` 采样点，`10 ms`）向电脑串口高速输出带 `"ECHO"` 魔数帧头的双声道 `16-bit` 同步回波包，可直接喂入 `echointent.dsp.FMCWProcessor(FMCWConfig(sample_rate=50000, f_end=22500.0))`。
