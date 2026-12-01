#pragma once
// Optional local credentials override. Copy secrets.example.h to secrets.h and edit it.
// secrets.h is ignored by git and must not be committed.
#if __has_include("secrets.h")
#include "secrets.h"
#endif

// EXAMPLE PINS ONLY. Verify against your exact ESP32-S3 board.
#ifndef DEVICE_ID
#define DEVICE_ID "cozmo-collar-01"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID "CHANGE_ME"
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD "CHANGE_ME"
#endif
#ifndef BASE_URL
#define BASE_URL "https://192.168.1.50:8000"
#endif
#ifndef API_KEY
#define API_KEY ""  // Set to the same value as base_station/.env API_KEY, or leave blank
#endif
#ifndef BASE_CA_CERT
#define BASE_CA_CERT ""  // PEM CA certificate used to verify BASE_URL when using HTTPS
#endif
#define PDM_CLK_PIN 4
#define PDM_DATA_PIN 5
#define I2C_SDA_PIN 8
#define I2C_SCL_PIN 9
#define BMI270_I2C_ADDR 0x68
#define GNSS_RX_PIN 17  // ESP32 RX <- GNSS TX
#define GNSS_TX_PIN 18
#define GNSS_BAUD 9600
#define AUDIO_SAMPLE_RATE 16000
#define FRAME_SAMPLES 16000
#define RMS_THRESHOLD 0.035f
#define ZCR_MIN 0.015f
#define ZCR_MAX 0.35f
#define CONFIRM_WINDOWS 2
#define REFRACTORY_MS 1800
#define GPS_MAX_AGE_MS 5000
#define GPS_MIN_SATS 4
#define WIFI_RETRY_MS 10000
