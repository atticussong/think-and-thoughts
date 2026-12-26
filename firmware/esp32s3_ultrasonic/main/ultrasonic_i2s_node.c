/**
 * EchoIntent — Seeed Studio XIAO ESP32S3 Clock-Locked Full-Duplex Ultrasonic Node
 *
 * Physical Guarantees:
 *   1. Single I2S0 master clock (50,000 Hz) simultaneously drives MAX98357A TX
 *      (18.0-22.5 kHz Hanning-tapered FMCW chirp) and stereo dual ICS-43434 RX mics
 *      -> 0 ppm TX/RX clock drift.
 *   2. Active-low physical Clutch button (GPIO1 / D0): MAX98357A SD_MODE (GPIO5 / D4)
 *      stays physically powered down (< 1 uA, zero ultrasonic emission) until pressed.
 *   3. Streams framed stereo 16-bit PCM chirp blocks over USB Serial/JTAG / CDC to PC.
 */

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/i2s_std.h"
#include "esp_check.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define TAG "ECHO_NODE"

/* Seeed Studio XIAO ESP32S3 pin mapping (matches docs/hardware_bom_and_wiring.md) */
#define PIN_CLUTCH_BTN   GPIO_NUM_1   /* D0: Active-low tactile switch to GND */
#define PIN_AMP_SD_EN    GPIO_NUM_5   /* D4: MAX98357A SD_MODE hardware enable */
#define PIN_I2S_DIN      GPIO_NUM_6   /* D5: Stereo dual ICS-43434 SD bus */
#define PIN_I2S_BCLK     GPIO_NUM_7   /* D8: Shared bit clock */
#define PIN_I2S_WS       GPIO_NUM_8   /* D9: Shared word select (50 kHz) */
#define PIN_I2S_DOUT     GPIO_NUM_9   /* D10: MAX98357A DIN */

/* FMCW Sonar Timing: 50 kHz * 10 ms = 500 samples per chirp frame (100 fps) */
#define SONAR_SAMPLE_RATE_HZ  50000
#define CHIRP_SAMPLES         500
#define FMCW_F_START_HZ       18000.0f
#define FMCW_F_END_HZ         22500.0f
#define TX_PEAK_AMPLITUDE     11000.0f  /* ~33% full-scale for ~55 dB SPL near-field */

#define PACKET_MAGIC          0x4F484345u  /* "ECHO" little-endian */

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint32_t seq;
    uint32_t sample_rate;
    uint16_t frame_samples;
    uint16_t channels;
} echo_packet_header_t;

static int16_t s_tx_stereo_lut[CHIRP_SAMPLES * 2];
static int32_t s_rx_raw32_buf[CHIRP_SAMPLES * 2];
static int16_t s_rx_pcm16_buf[CHIRP_SAMPLES * 2];

static i2s_chan_handle_t s_tx_chan = NULL;
static i2s_chan_handle_t s_rx_chan = NULL;

static void build_hanning_chirp_lut(void)
{
    const float duration_s = (float)CHIRP_SAMPLES / (float)SONAR_SAMPLE_RATE_HZ;
    const float bandwidth = FMCW_F_END_HZ - FMCW_F_START_HZ;
    const float slope = bandwidth / (2.0f * duration_s);
    const float two_pi = 6.28318530718f;

    for (int n = 0; n < CHIRP_SAMPLES; ++n) {
        float t = (float)n / (float)SONAR_SAMPLE_RATE_HZ;
        float hann = 0.5f * (1.0f - cosf((two_pi * (float)n) / (float)(CHIRP_SAMPLES - 1)));
        float phase = two_pi * (FMCW_F_START_HZ * t + slope * t * t);
        int16_t sample = (int16_t)(hann * cosf(phase) * TX_PEAK_AMPLITUDE);
        s_tx_stereo_lut[2 * n]     = sample;  /* Left slot */
        s_tx_stereo_lut[2 * n + 1] = sample;  /* Right slot */
    }
}

static esp_err_t init_gpio_controls(void)
{
    gpio_config_t amp_cfg = {
        .pin_bit_mask = (1ULL << PIN_AMP_SD_EN),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_RETURN_ON_ERROR(gpio_config(&amp_cfg), TAG, "amp gpio init failed");
    gpio_set_level(PIN_AMP_SD_EN, 0);

    gpio_config_t btn_cfg = {
        .pin_bit_mask = (1ULL << PIN_CLUTCH_BTN),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    return gpio_config(&btn_cfg);
}

static esp_err_t init_clock_locked_full_duplex_i2s(void)
{
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = 6;
    chan_cfg.dma_frame_num = CHIRP_SAMPLES;

    /* Passing both tx and rx handles binds them to identical I2S0 BCLK & WS clocks */
    ESP_RETURN_ON_ERROR(i2s_new_channel(&chan_cfg, &s_tx_chan, &s_rx_chan), TAG, "i2s_new_channel failed");

    /* ICS-43434 outputs 24-bit 2's complement inside 32-bit I2S slots; MAX98357A accepts 16/32-bit slots */
    i2s_std_config_t rx_std_cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SONAR_SAMPLE_RATE_HZ),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_I2S_BCLK,
            .ws   = PIN_I2S_WS,
            .dout = PIN_I2S_DOUT,
            .din  = PIN_I2S_DIN,
            .invert_flags = {
                .mclk_inv = false,
                .bclk_inv = false,
                .ws_inv   = false,
            },
        },
    };

    i2s_std_config_t tx_std_cfg = rx_std_cfg;
    tx_std_cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);

    ESP_RETURN_ON_ERROR(i2s_channel_init_std_mode(s_tx_chan, &tx_std_cfg), TAG, "tx init failed");
    ESP_RETURN_ON_ERROR(i2s_channel_init_std_mode(s_rx_chan, &rx_std_cfg), TAG, "rx init failed");

    ESP_RETURN_ON_ERROR(i2s_channel_enable(s_tx_chan), TAG, "tx enable failed");
    ESP_RETURN_ON_ERROR(i2s_channel_enable(s_rx_chan), TAG, "rx enable failed");
    return ESP_OK;
}

static void sonar_stream_task(void *arg)
{
    (void)arg;
    uint32_t frame_seq = 0;
    bool active_session = false;

    while (true) {
        bool clutch_pressed = (gpio_get_level(PIN_CLUTCH_BTN) == 0);
        if (!clutch_pressed) {
            if (active_session) {
                gpio_set_level(PIN_AMP_SD_EN, 0);
                active_session = false;
            }
            vTaskDelay(pdMS_TO_TICKS(5));
            continue;
        }

        if (!active_session) {
            gpio_set_level(PIN_AMP_SD_EN, 1);
            active_session = true;
            frame_seq = 0;
        }

        size_t bytes_written = 0;
        size_t bytes_read = 0;

        i2s_channel_write(s_tx_chan, s_tx_stereo_lut, sizeof(s_tx_stereo_lut), &bytes_written, portMAX_DELAY);
        esp_err_t err = i2s_channel_read(s_rx_chan, s_rx_raw32_buf, sizeof(s_rx_raw32_buf), &bytes_read, portMAX_DELAY);
        if (err != ESP_OK || bytes_read != sizeof(s_rx_raw32_buf)) {
            continue;
        }

        /* Downshift 24-bit MSB-aligned ICS-43434 samples to 16-bit signed stereo PCM */
        for (int i = 0; i < CHIRP_SAMPLES * 2; ++i) {
            s_rx_pcm16_buf[i] = (int16_t)(s_rx_raw32_buf[i] >> 14);
        }

        echo_packet_header_t hdr = {
            .magic = PACKET_MAGIC,
            .seq = frame_seq++,
            .sample_rate = SONAR_SAMPLE_RATE_HZ,
            .frame_samples = CHIRP_SAMPLES,
            .channels = 2,
        };
        fwrite(&hdr, sizeof(hdr), 1, stdout);
        fwrite(s_rx_pcm16_buf, sizeof(s_rx_pcm16_buf), 1, stdout);
        fflush(stdout);
    }
}

void app_main(void)
{
    ESP_LOGI(TAG, "Initializing EchoIntent XIAO ESP32S3 50kHz Ultrasonic Node...");
    build_hanning_chirp_lut();
    ESP_ERROR_CHECK(init_gpio_controls());
    ESP_ERROR_CHECK(init_clock_locked_full_duplex_i2s());

    xTaskCreatePinnedToCore(sonar_stream_task, "sonar_stream", 8192, NULL, 10, NULL, 1);
}
