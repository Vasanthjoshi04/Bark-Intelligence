#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <driver/i2s.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BMI270.h>
#include <TinyGPSPlus.h>
#include "config.h"

static const i2s_port_t I2S_PORT = I2S_NUM_0;
static const char *OUTBOX_DIR = "/outbox";
static const size_t MAX_OUTBOX_EVENTS = 100;
HardwareSerial GnssSerial(1);
TinyGPSPlus gps;
Adafruit_BMI270 bmi;
bool bmiReady=false, pdmReady=false, fsReady=false;
uint32_t lastWifi=0, lastBark=0, eventCounter=0;
uint32_t bootNonce=0;
Preferences eventPrefs;
bool eventPrefsReady=false;
uint32_t outboxOverflowCount=0;
uint32_t nextDeliveryAttempt=0;
uint32_t retryDelayMs=2000;
int positiveWindows=0;
float accelRmsG=0;
String motionState="unknown";

String utcNow() {
  struct tm ti;
  if (getLocalTime(&ti, 20)) { char b[25]; strftime(b,sizeof(b),"%Y-%m-%dT%H:%M:%SZ",&ti); return String(b); }
  return "UNSYNCED";
}
float rmsOf(const int16_t *x, size_t n) {
  double sum=0; for(size_t i=0;i<n;i++){ float v=(float)x[i]/32768.0f; sum+=(double)v*v; }
  return sqrtf((float)(sum/n));
}
float zcrOf(const int16_t *x, size_t n) {
  size_t c=0; for(size_t i=1;i<n;i++) if((x[i-1]<0&&x[i]>=0)||(x[i-1]>=0&&x[i]<0)) c++;
  return (float)c/(float)(n-1);
}
void updateMotion() {
  if(!bmiReady) return;
  sensors_event_t a,g,t; bmi.getEvent(&a,&g,&t);
  float ax=a.acceleration.x/9.80665f, ay=a.acceleration.y/9.80665f, az=a.acceleration.z/9.80665f;
  accelRmsG=sqrtf((ax*ax+ay*ay+az*az)/3.0f);
  float mag=sqrtf(ax*ax+ay*ay+az*az);
  if(fabsf(mag-1.0f)<0.08f && accelRmsG<0.60f) motionState="still";
  else if(accelRmsG>1.20f) motionState="high_motion";
  else motionState="moving";
}

size_t pendingOutboxCount() {
  if(!fsReady) return 0;
  File dir=LittleFS.open(OUTBOX_DIR);
  if(!dir || !dir.isDirectory()) return 0;
  size_t count=0;
  File file=dir.openNextFile();
  while(file){
    String name=String(file.name());
    if(!file.isDirectory() && name.endsWith(".json")) count++;
    file.close(); file=dir.openNextFile();
  }
  dir.close();
  return count;
}

bool persistEvent(const String &eventId, const String &body) {
  if(!fsReady) { Serial.println("LittleFS unavailable; event cannot be queued durably"); return false; }
  if(pendingOutboxCount()>=MAX_OUTBOX_EVENTS) {
    outboxOverflowCount++;
    if(eventPrefsReady) eventPrefs.putUInt("outbox_drop",outboxOverflowCount);
    Serial.printf("Durable event outbox full; new event dropped (cumulative=%lu); older events retained\n",
                  (unsigned long)outboxOverflowCount);
    return false;
  }
  String finalPath=String(OUTBOX_DIR)+"/"+eventId+".json";
  String tempPath=finalPath+".tmp";
  File f=LittleFS.open(tempPath,"w");
  if(!f) { Serial.println("Failed to create outbox temporary file"); return false; }
  size_t written=f.print(body);
  f.flush();
  f.close();
  if(written!=body.length()) { LittleFS.remove(tempPath); Serial.println("Incomplete outbox write"); return false; }
  LittleFS.remove(finalPath);
  if(!LittleFS.rename(tempPath,finalPath)) { LittleFS.remove(tempPath); Serial.println("Failed to commit outbox event"); return false; }
  return true;
}

bool quarantineOutboxFile(const String &path, const char *suffix) {
  String target=path+suffix;
  LittleFS.remove(target);
  bool moved=LittleFS.rename(path,target);
  bool removed=false;
  if(!moved) {
    // Do not let an unquarantinable poison item block the active queue forever.
    removed=LittleFS.remove(path);
  }
  Serial.printf("Outbox item quarantined: %s -> %s (moved=%d removed=%d)\n",
                path.c_str(),target.c_str(),moved?1:0,removed?1:0);
  return moved || removed;
}

void recoverOutbox() {
  if(!fsReady) return;
  LittleFS.mkdir(OUTBOX_DIR);
  File dir=LittleFS.open(OUTBOX_DIR);
  if(!dir || !dir.isDirectory()) { if(dir) dir.close(); return; }
  File file=dir.openNextFile();
  while(file) {
    String path=String(file.name());
    bool isDir=file.isDirectory();
    file.close();
    if(!isDir && path.endsWith(".tmp")) {
      // A .tmp file was never atomically committed and must never be transmitted.
      LittleFS.remove(path);
      Serial.printf("Removed interrupted outbox write: %s\n",path.c_str());
    } else if(!isDir && path.endsWith(".json")) {
      File candidate=LittleFS.open(path,"r");
      String body=candidate?candidate.readString():"";
      if(candidate) candidate.close();
      StaticJsonDocument<1024> parsed;
      DeserializationError error=deserializeJson(parsed,body);
      if(error || !parsed.is<JsonObject>()) {
        quarantineOutboxFile(path,".corrupt");
      }
    }
    file=dir.openNextFile();
  }
  dir.close();
}

bool postOutboxFile(const String &path) {
  File f=LittleFS.open(path,"r");
  if(!f) return false;
  String body=f.readString();
  f.close();
  StaticJsonDocument<1024> parsed;
  DeserializationError parseError=deserializeJson(parsed,body);
  if(body.length()==0 || parseError || !parsed.is<JsonObject>()) {
    return quarantineOutboxFile(path,".corrupt"); // success removes it from the active queue
  }
  String url=String(BASE_URL)+"/api/events";
  HTTPClient http;
  bool begun=false;
  int code=-1;
  if(url.startsWith("https://")) {
    if(String(BASE_CA_CERT).length()==0) {
      Serial.println("HTTPS configured but BASE_CA_CERT is empty; refusing insecure TLS");
      return false;
    }
    WiFiClientSecure client;
    client.setCACert(BASE_CA_CERT);
    client.setTimeout(5000);
    begun=http.begin(client,url);
    if(begun) {
      http.setConnectTimeout(4000); http.setTimeout(6000);
      http.addHeader("Content-Type","application/json");
      if(String(API_KEY).length()>0) http.addHeader("X-API-Key",API_KEY);
      code=http.POST(body);
      http.end();
    }
  } else if(url.startsWith("http://")) {
    // HTTP is permitted only for a trusted, isolated LAN; credentials are cleartext.
    begun=http.begin(url);
    if(begun) {
      http.setConnectTimeout(4000); http.setTimeout(6000);
      http.addHeader("Content-Type","application/json");
      if(String(API_KEY).length()>0) http.addHeader("X-API-Key",API_KEY);
      code=http.POST(body);
      http.end();
    }
  } else {
    Serial.println("BASE_URL must start with http:// or https://");
    return false;
  }
  if(begun && code>=200 && code<300) {
    if(LittleFS.remove(path)) Serial.printf("Delivered and acknowledged event: %s\n",path.c_str());
    retryDelayMs=2000;
    return true;
  }
  if(code==400 || code==404 || code==405 || code==409 || code==413 ||
     code==415 || code==422) {
    // Preserve permanent client errors for diagnostics, but stop retrying them.
    return quarantineOutboxFile(path,code==409?".conflict":".rejected");
  }
  // Network errors, 408/429, server errors and authentication/configuration
  // failures remain queued so they can recover after connectivity/config changes.
  Serial.printf("Event delivery failed (HTTP %d); retaining durable outbox item\n",code);
  return false;
}

void deliverPendingEvents() {
  if(!fsReady || WiFi.status()!=WL_CONNECTED || (int32_t)(millis()-nextDeliveryAttempt)<0) return;
  File dir=LittleFS.open(OUTBOX_DIR);
  if(!dir || !dir.isDirectory()) { if(dir) dir.close(); return; }
  File file=dir.openNextFile();
  String selected="";
  while(file) {
    String name=String(file.name());
    if(!file.isDirectory() && name.endsWith(".json")) {
      selected=name; file.close(); break;
    }
    file.close(); file=dir.openNextFile();
  }
  dir.close();
  if(selected.length()==0) return;
  if(!postOutboxFile(selected)) {
    nextDeliveryAttempt=millis()+retryDelayMs;
    retryDelayMs=min((uint32_t)300000,retryDelayMs*2);
  } else {
    nextDeliveryAttempt=millis()+250;
  }
}

void sendEvent(float score) {
  updateMotion();
  bool fix=gps.location.isValid() && gps.location.age()<GPS_MAX_AGE_MS && gps.satellites.isValid() && gps.satellites.value()>=GPS_MIN_SATS;
  StaticJsonDocument<768> d;
  char id[96];
  uint64_t mac=ESP.getEfuseMac();
  snprintf(id,sizeof(id),"%llx-%08lx-%lu",(unsigned long long)mac,(unsigned long)bootNonce,(unsigned long)++eventCounter);
  d["event_id"]=id; d["device_id"]=DEVICE_ID;
  d["timestamp_utc"]=utcNow(); d["uptime_ms"]=millis(); d["bark_score"]=score;
  d["detector"]="dsp_baseline"; d["motion_state"]=motionState; d["accel_rms_g"]=accelRmsG;
  d["outbox_overflow_count"]=outboxOverflowCount;
  d["gps_valid"]=fix;
  if(fix){ d["latitude"]=gps.location.lat(); d["longitude"]=gps.location.lng();
    if(gps.hdop.isValid() && isfinite(gps.hdop.hdop()) && gps.hdop.hdop()>=0) d["gps_hdop"]=gps.hdop.hdop();
    else d["gps_hdop"]=nullptr;
    d["gps_fix_age_ms"]=gps.location.age(); d["satellites"]=gps.satellites.value(); }
  else { d["latitude"]=nullptr; d["longitude"]=nullptr; d["gps_hdop"]=nullptr; d["gps_fix_age_ms"]=nullptr; d["satellites"]=nullptr; }
  String body; serializeJson(d,body); Serial.println("[BARK] "+body);
  // Durable outbox commit happens before any network attempt. A reboot or Wi-Fi
  // outage therefore cannot silently discard a detected event.
  if(!persistEvent(String(id),body)) return;

  File existing=LittleFS.open("/events.jsonl","r");
  if(existing && existing.size()>262144){ existing.close(); LittleFS.remove("/events.old.jsonl"); LittleFS.rename("/events.jsonl","/events.old.jsonl"); }
  else if(existing) existing.close();
  File audit=LittleFS.open("/events.jsonl","a");
  if(audit){ audit.println(body); audit.close(); }
  deliverPendingEvents();
}

bool setupPdm(){
  i2s_config_t c={}; c.mode=(i2s_mode_t)(I2S_MODE_MASTER|I2S_MODE_RX|I2S_MODE_PDM); c.sample_rate=AUDIO_SAMPLE_RATE;
  c.bits_per_sample=I2S_BITS_PER_SAMPLE_16BIT; c.channel_format=I2S_CHANNEL_FMT_ONLY_LEFT;
  c.communication_format=I2S_COMM_FORMAT_STAND_I2S; c.intr_alloc_flags=ESP_INTR_FLAG_LEVEL1;
  c.dma_buf_count=8; c.dma_buf_len=512; c.use_apll=false; c.tx_desc_auto_clear=false;
  if(i2s_driver_install(I2S_PORT,&c,0,nullptr)!=ESP_OK) return false;
  i2s_pin_config_t p={}; p.bck_io_num=I2S_PIN_NO_CHANGE; p.ws_io_num=PDM_CLK_PIN; p.data_out_num=I2S_PIN_NO_CHANGE; p.data_in_num=PDM_DATA_PIN;
  if(i2s_set_pin(I2S_PORT,&p)!=ESP_OK){ i2s_driver_uninstall(I2S_PORT); return false; } i2s_zero_dma_buffer(I2S_PORT); return true;
}
void setup(){
  Serial.begin(115200); delay(500);
  fsReady=LittleFS.begin(false);
  if(!fsReady) Serial.println("LittleFS mount failed; durable event delivery disabled");
  else {
    if(!LittleFS.exists(OUTBOX_DIR) && !LittleFS.mkdir(OUTBOX_DIR))
      Serial.println("Failed to create durable outbox directory");
    recoverOutbox();
  }
  eventPrefsReady=eventPrefs.begin("cozmo_evt",false);
  if(eventPrefsReady) outboxOverflowCount=eventPrefs.getUInt("outbox_drop",0);
  else Serial.println("NVS event counter unavailable; overflow count is not persistent");
  bootNonce=esp_random();
  Wire.begin(I2C_SDA_PIN,I2C_SCL_PIN); bmiReady=bmi.begin_I2C(BMI270_I2C_ADDR,&Wire);
  Serial.println(bmiReady?"BMI270 ready":"BMI270 not found");
  GnssSerial.begin(GNSS_BAUD,SERIAL_8N1,GNSS_RX_PIN,GNSS_TX_PIN);
  pdmReady=setupPdm();
  if(!pdmReady) Serial.println("PDM init failed; check board pin mapping/driver support");
  WiFi.mode(WIFI_STA); WiFi.begin(WIFI_SSID,WIFI_PASSWORD); configTime(0,0,"pool.ntp.org","time.google.com");
}
void loop(){
  while(GnssSerial.available()) gps.encode(GnssSerial.read());
  if(WiFi.status()!=WL_CONNECTED && millis()-lastWifi>WIFI_RETRY_MS){lastWifi=millis();WiFi.disconnect();WiFi.begin(WIFI_SSID,WIFI_PASSWORD);}
  deliverPendingEvents();
  if(!pdmReady){ delay(100); return; }
  static int16_t samples[FRAME_SAMPLES]; size_t bytes=0;
  uint32_t readStart=millis();
  esp_err_t e=ESP_OK;
  while(bytes<sizeof(samples) && millis()-readStart<3000){
    size_t received=0;
    e=i2s_read(I2S_PORT,((uint8_t*)samples)+bytes,sizeof(samples)-bytes,&received,pdMS_TO_TICKS(500));
    if(e!=ESP_OK || received==0) break;
    bytes+=received;
  }
  if(e==ESP_OK && bytes==sizeof(samples)){
    float r=rmsOf(samples,FRAME_SAMPLES), z=zcrOf(samples,FRAME_SAMPLES);
    bool candidate=r>RMS_THRESHOLD && z>ZCR_MIN && z<ZCR_MAX;
    positiveWindows=candidate?positiveWindows+1:0;
    if(positiveWindows>=CONFIRM_WINDOWS && millis()-lastBark>REFRACTORY_MS){
      float score=constrain((r-RMS_THRESHOLD)/0.20f,0.55f,0.99f); sendEvent(score); lastBark=millis(); positiveWindows=0;
    }
    updateMotion();
  }
}
