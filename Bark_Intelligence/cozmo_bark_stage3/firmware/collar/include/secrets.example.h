#pragma once
// Copy to secrets.h (gitignored) and replace every placeholder.
#define WIFI_SSID "CHANGE_ME"
#define WIFI_PASSWORD "CHANGE_ME"
#define DEVICE_ID "cozmo-collar-01"
#define BASE_URL "https://raspberry-pi.example.local:8000"
#define API_KEY "REPLACE_WITH_LONG_RANDOM_SECRET"
// Paste the PEM certificate of the CA that signed the base-station TLS certificate.
// Do not use setInsecure(); the firmware intentionally fails closed without this CA.
#define BASE_CA_CERT \
"-----BEGIN CERTIFICATE-----\n" \
"PASTE_YOUR_CA_CERTIFICATE_BASE64_HERE\n" \
"-----END CERTIFICATE-----\n"
