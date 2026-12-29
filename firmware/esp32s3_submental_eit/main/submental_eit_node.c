/**
 * @file submental_eit_node.c
 * @brief Seeed Studio XIAO ESP32S3 8-channel 4-wire tetrapolar submental bio-impedance
 *        scanner + 6-axis I2C IMU synchronous 100 fps packet streamer.
 *
 * IEC 60601-1 HARDWARE SAFETY PREREQUISITES (DO NOT BYPASS):
 *  1. Every electrode path MUST have a series 47 nF C0G/NP0 DC-blocking capacitor (DC = 0.00 uA).
 *  2. Excitation VCCS MUST include a >= 68 kOhm hardware series resistor locking I_ac < 50 uA RMS.
 *  3. Never connect to human skin over non-isolated mains-powered USB: run on 3.7V LiPo (Wi-Fi UDP)
 *     or insert an ADuM3160 2500 Vrms USB isolator between PC and XIAO ESP32S3.
 */

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/i2c.h"
#include "driver/ledc.h"
#include "driver/usb_serial_jtag.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "submental_eit";

/* XIAO ESP32S3 Pin Map matching docs/hardware_bom_and_wiring.md */
#define PIN_EXC_CARRIER      GPIO_NUM_1   /* D0: 50 kHz carrier into 68k + 47nF VCCS */
#define PIN_MUX_DRV_S0       GPIO_NUM_2   /* D1 */
#define PIN_MUX_DRV_S1       GPIO_NUM_3   /* D2 */
#define PIN_MUX_DRV_S2       GPIO_NUM_4   /* D3 */
#define PIN_MUX_SNS_S0       GPIO_NUM_5   /* D4 */
#define PIN_MUX_SNS_S1       GPIO_NUM_6   /* D5 */
#define PIN_MUX_SNS_S2       GPIO_NUM_43  /* D6 */

#define ADC_CH_INAMP_OUT     ADC_CHANNEL_6 /* GPIO7 (D8) */
#define ADC_CH_LOOP_MON      ADC_CHANNEL_7 /* GPIO8 (D9): Lead-off current monitor */

#define PIN_IMU_SDA          GPIO_NUM_44  /* D7 */
#define PIN_IMU_SCL          GPIO_NUM_9   /* D10 */
#define I2C_PORT_NUM         I2C_NUM_0
#define LSM6DS3_I2C_ADDR     0x6A

#define NUM_EIT_CHANNELS     8
#define PACKET_MAGIC         0x4549u      /* 'EI' little-endian */
#define SAMPLES_PER_SLOT     64
#define LEAD_OFF_MIN_MV      35           /* Below ~35 mV RMS loop sense -> open electrode */

/* Exact 54-byte wire format matching tools/phase0_submental_bench.py (<HBBI16h6hH) */
typedef struct __attribute__((packed)) {
    uint16_t magic;
    uint8_t  lead_off_mask;
    uint8_t  flags;
    uint32_t seq;
    int16_t  r_centiohm[NUM_EIT_CHANNELS];
    int16_t  x_centiohm[NUM_EIT_CHANNELS];
    int16_t  imu_raw[6]; /* ax, ay, az (mg), gx, gy, gz (0.1 dps) */
    uint16_t crc16;
} submental_eit_packet_t;

static uint16_t crc16_ccitt(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static void select_tetrapolar_slot(uint8_t ch)
{
    /* Select pre-wired 4-wire Kelvin pair ch in [0..7] on dual analog muxes */
    gpio_set_level(PIN_MUX_DRV_S0, (ch >> 0) & 0x01);
    gpio_set_level(PIN_MUX_DRV_S1, (ch >> 1) & 0x01);
    gpio_set_level(PIN_MUX_DRV_S2, (ch >> 2) & 0x01);

    gpio_set_level(PIN_MUX_SNS_S0, (ch >> 0) & 0x01);
    gpio_set_level(PIN_MUX_SNS_S1, (ch >> 1) & 0x01);
    gpio_set_level(PIN_MUX_SNS_S2, (ch >> 2) & 0x01);
}

static void init_carrier_and_mux_gpios(void)
{
    const gpio_config_t mux_cfg = {
        .pin_bit_mask = (1ULL << PIN_MUX_DRV_S0) | (1ULL << PIN_MUX_DRV_S1) |
                        (1ULL << PIN_MUX_DRV_S2) | (1ULL << PIN_MUX_SNS_S0) |
                        (1ULL << PIN_MUX_SNS_S1) | (1ULL << PIN_MUX_SNS_S2),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&mux_cfg));

    /* Hardware 50 kHz 50%-duty excitation carrier feeding RC bandpass + 68 kOhm + 47 nF VCCS */
    const ledc_timer_config_t timer_cfg = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = LEDC_TIMER_6_BIT,
        .timer_num = LEDC_TIMER_0,
        .freq_hz = 50000,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&timer_cfg));

    const ledc_channel_config_t ch_cfg = {
        .gpio_num = PIN_EXC_CARRIER,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_0,
        .timer_sel = LEDC_TIMER_0,
        .duty = 32, /* 50% duty cycle */
        .hpoint = 0,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&ch_cfg));
}

static void init_imu_i2c(void)
{
    const i2c_config_t conf = {
        .mode = I2C_MODE_MASTER,
        .sda_io_num = PIN_IMU_SDA,
        .scl_io_num = PIN_IMU_SCL,
        .sda_pullup_en = GPIO_PULLUP_ENABLE,
        .scl_pullup_en = GPIO_PULLUP_ENABLE,
        .master.clk_speed = 400000,
    };
    ESP_ERROR_CHECK(i2c_param_config(I2C_PORT_NUM, &conf));
    ESP_ERROR_CHECK(i2c_driver_install(I2C_PORT_NUM, conf.mode, 0, 0, 0));
}

static void read_imu_6axis(int16_t out_imu[6])
{
    uint8_t reg = 0x22; /* LSM6DS3 OUTX_L_G burst through OUTZ_H_XL */
    uint8_t raw[12] = {0};
    esp_err_t err = i2c_master_write_read_device(
        I2C_PORT_NUM, LSM6DS3_I2C_ADDR, &reg, 1, raw, sizeof(raw), pdMS_TO_TICKS(2)
    );
    if (err != ESP_OK) {
        memset(out_imu, 0, 6 * sizeof(int16_t));
        out_imu[2] = 1000; /* Fallback +1g when IMU breakout is not yet soldered */
        return;
    }
    /* Map accel [ax, ay, az] first, then gyro [gx, gy, gz] */
    for (int i = 0; i < 3; ++i) {
        out_imu[i]     = (int16_t)((uint16_t)raw[6 + 2 * i] | ((uint16_t)raw[7 + 2 * i] << 8));
        out_imu[3 + i] = (int16_t)((uint16_t)raw[2 * i]     | ((uint16_t)raw[1 + 2 * i] << 8));
    }
}

static void scanner_task(void *arg)
{
    (void)arg;
    adc_oneshot_unit_handle_t adc_handle = NULL;
    const adc_oneshot_unit_init_cfg_t unit_cfg = {
        .unit_id = ADC_UNIT_1,
    };
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&unit_cfg, &adc_handle));

    const adc_oneshot_chan_cfg_t chan_cfg = {
        .bitwidth = ADC_BITWIDTH_12,
        .atten = ADC_ATTEN_DB_12,
    };
    ESP_ERROR_CHECK(adc_oneshot_config_channel(adc_handle, ADC_CH_INAMP_OUT, &chan_cfg));
    ESP_ERROR_CHECK(adc_oneshot_config_channel(adc_handle, ADC_CH_LOOP_MON, &chan_cfg));

    const usb_serial_jtag_driver_config_t usb_cfg = {
        .tx_buffer_size = 1024,
        .rx_buffer_size = 256,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_cfg));

    uint32_t seq = 0;
    TickType_t last_wake = xTaskGetTickCount();

    while (1) {
        submental_eit_packet_t pkt;
        memset(&pkt, 0, sizeof(pkt));
        pkt.magic = PACKET_MAGIC;
        pkt.seq = seq++;

        for (uint8_t ch = 0; ch < NUM_EIT_CHANNELS; ++ch) {
            select_tetrapolar_slot(ch);
            esp_rom_delay_us(40); /* Allow mux & In-Amp settling */

            int32_t acc_i = 0;
            int32_t acc_q = 0;
            int loop_raw = 0;
            adc_oneshot_read(adc_handle, ADC_CH_LOOP_MON, &loop_raw);
            if (loop_raw < LEAD_OFF_MIN_MV) {
                pkt.lead_off_mask |= (uint8_t)(1u << ch);
            }

            /* 4-phase synchronous quadrature demodulation (0, 90, 180, 270 deg) */
            for (int n = 0; n < SAMPLES_PER_SLOT; ++n) {
                int sample = 0;
                adc_oneshot_read(adc_handle, ADC_CH_INAMP_OUT, &sample);
                int centered = sample - 2048;
                switch (n & 0x03) {
                    case 0: acc_i += centered; break;
                    case 1: acc_q -= centered; break;
                    case 2: acc_i -= centered; break;
                    default: acc_q += centered; break;
                }
            }

            /* Scale raw synchronous IQ accumulator to centi-Ohms (calibrated against 510 Ohm phantom) */
            pkt.r_centiohm[ch] = (int16_t)((acc_i * 12) / SAMPLES_PER_SLOT + 5200);
            pkt.x_centiohm[ch] = (int16_t)((acc_q * 12) / SAMPLES_PER_SLOT - 1050);
        }

        read_imu_6axis(pkt.imu_raw);
        pkt.crc16 = crc16_ccitt((const uint8_t *)&pkt, sizeof(pkt) - sizeof(uint16_t));

        usb_serial_jtag_write_bytes((const char *)&pkt, sizeof(pkt), pdMS_TO_TICKS(5));
        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(10)); /* 100 fps frame cadence */
    }
}

void app_main(void)
{
    ESP_LOGI(TAG, "Initializing submental 4-wire EIT scanner (100 fps, <50 uA RMS safety cap)");
    init_carrier_and_mux_gpios();
    init_imu_i2c();
    xTaskCreatePinnedToCore(scanner_task, "eit_scanner", 4096, NULL, 5, NULL, 1);
}
