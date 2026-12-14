/*
  ToF Automated Hydrometer — ESP32-S3 Reverse TFT Feather (no screen)
  Replicates: Murad, Jones & Minasny (2020) SSSAJ 84:690-699, doi:10.1002/saj2.20053
  Percent finer per ASTM D7928 (152H hydrometer, g/L).

  WHAT IT LOGS (one row every 5 s) - same columns as the lab sheet
    t_s, dist_mm, dist_sd_mm, n_valid, temp_C, R_gL, Rt_gL, particle_diameter_microns, percent_passing,
    blank_dist_mm, blank_sd_mm, blank_n_valid, rd_gL

    R_gL       hydrometer reading from distance: R = R_ref - k * (d - d_ref)
    Rt_gL      R + Ft(T)                         (152H temperature correction, paper Eq. 2)
    particle_diameter_microns   Stokes diameter still in suspension at the hydrometer depth
    percent_passing  ASTM D7928 mass % of dry soil finer than that diameter:
                 N = a * (Vsp/1000) * (R - rd) / Md * 100,   a = 0.6226*Gs/(Gs-1)
    (the last two are left empty before t = 40 s; the 50-micron sand/silt cut is at ~55 s)
    The PC script (analyze_psd.py) rebuilds the full sheet, including the size-fraction table.

  LIVE BLANK (PCA9546 I2C multiplexer, Adafruit #5664)
    Feather STEMMA QT -> multiplexer IN.  Sample VL6180X -> port 0.  Blank VL6180X -> port 1.
    The blank cylinder (water + dispersant only) stands next to the sample and uses the SAME
    temperature probe. Every 5 s the blank distance is read too and turned into a blank reading:
        rd = RB_ref - k * (d_blank - d_blank_ref)
    so rd,m no longer has to be typed. Type  rb5.0  once with the blank hydrometer's reading
    (like r for the sample). Without the multiplexer everything works as before (typed rd).

  INPUTS - each one is a constant (program default), typed before the run, typed during
  the run, or added after the run. Every value, WHERE IT CAME FROM and WHO set it is written
  into the log (# INPUT / # SET lines).

    gs2.65      soil particle density Gs, g/cm3                 (default 2.65)
    w0.024      gravimetric water content as a DECIMAL (0.024 = 2.4 %)
    rd5.0       offset reading rd,m, g/L (blank: water + dispersant)   (default 5.0)
                rd5.2@21.5 also records the temperature it was read at; the program then
                shifts it to each reading's temperature. Without @ it is used as typed.
                You can type rd AGAIN during the run every time you read the blank cylinder:
                each entry is logged with its time and your initials, and the PC sheet uses a
                straight line in time between the entries.
    v1000       Vsp suspension volume, mL                       (default 1000)
    mt41.8      air-dry soil mass in the cylinder, g     } Md = Mt / (1 + w)   [D7928]
    md40.81     oven-dry soil mass, g (use instead of mt + w)
    r42         the hydrometer reads 42 g/L right now (sets the distance reference)
    rb5.0       the BLANK hydrometer reads 5.0 g/L right now (blank reference, live blank)
    k0.59       g/L per mm of hydrometer travel (default 0.5905511811 for our 152H)

    Put a + in front (e.g. +md40.81) to ADD a value to the run that just finished.
    mt, w and md belong to one sample: they are cleared when a run stops.

  INITIALS (required)
    op JS       sign in with your initials (2-4 letters) BEFORE doing anything else.
                Every value you set, the reference, start/stop and after-run additions are
                logged with "by JS". Initials are cleared when a run stops and at power-up,
                so the next person has to sign in.

  OTHER COMMANDS (Serial Monitor, 115200 baud, "New Line", type then Enter)
    s start run   x stop run   d print log   p print previous log   i info
    g  what is still needed to make the graph for the last run (also shown when a run stops)
    e erase logs  l live on/off   c clear reference   cb clear blank reference   cs clear sample values

  BUTTONS   D1 = start (press as the stirrer comes out, t = 0)    D2 = stop

  Libraries: Adafruit VL6180X, OneWire, DallasTemperature
  Board: esp32 by Espressif (3.x) -> "Adafruit Feather ESP32-S3 Reverse TFT"
  Tools: USB Mode = Hardware CDC and JTAG, USB CDC On Boot = Enabled,
         Upload Mode = UART0 / Hardware CDC
*/

#include <Wire.h>
#include <Adafruit_VL6180X.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <FS.h>
#include <LittleFS.h>
#include <Preferences.h>

// ---------------- settings ----------------
const uint8_t  ONE_WIRE_PIN       = 5;
const uint32_t SAMPLE_INTERVAL_MS = 5000;     // paper: 5 s
const uint32_t RUN_HOURS          = 12;
const uint8_t  READS_PER_SAMPLE   = 15;
const uint32_t I2C_CLOCK_HZ       = 100000;
const float    START_CALC_S       = 40.0f;    // diameter/percent from 40 s (the 50-micron reading)
const uint8_t  MUX_ADDR           = 0x70;     // PCA9546 multiplexer
const uint8_t  PORT_SAMPLE        = 0;        // sample VL6180X on multiplexer port 0
const uint8_t  PORT_BLANK         = 1;        // blank  VL6180X on multiplexer port 1
const uint8_t  VL6180X_ADDR       = 0x29;
// ------------------------------------------

const char *LOG_PATH  = "/run.csv";
const char *PREV_PATH = "/run_prev.csv";
const char *HEADER    = "t_s,dist_mm,dist_sd_mm,n_valid,temp_C,R_gL,Rt_gL,particle_diameter_microns,percent_passing,"
                        "blank_dist_mm,blank_sd_mm,blank_n_valid,rd_gL";
const uint8_t BTN_D1 = 1, BTN_D2 = 2;

Adafruit_VL6180X tof;      // sample sensor
Adafruit_VL6180X tofB;     // blank sensor
OneWire oneWire(ONE_WIRE_PIN);
DallasTemperature tempSensor(&oneWire);
Preferences prefs;

bool tofOK = false, tempOK = false, fsOK = false;
bool muxOK = false, blankOK = false;
bool running = false, liveOn = true;
uint32_t runStartMs = 0, lastSampleMs = 0, nSamples = 0;
float lastDist = NAN, lastSd = NAN, lastTemp = NAN;
uint8_t lastValid = 0;
float lastBDist = NAN, lastBSd = NAN, rdSmooth = NAN;
uint8_t lastBValid = 0;

// distance reference (r command)
bool  refSet = false;
float dRef = NAN, rRef = NAN;
String refBy = "--";

// blank reference (rb command): the blank hydrometer's reading at a known blank distance
bool  bRefSet = false;
float dbRef = NAN, rbRef = NAN;
String rbBy = "--";

// ---------- inputs with "how it was obtained" ----------
enum Src : uint8_t { S_NONE = 0, S_CONST, S_SAVED, S_BEFORE, S_DURING };
struct Input {
  const char *key;    // command / log name
  const char *unit;
  const char *what;
  float def;          // constant default (NAN = no default)
  bool  perSample;    // cleared when a run stops
  float val;
  uint8_t src;
  float tSet;         // run time when typed (S_DURING)
  String by;          // initials of whoever set it ("--" for program defaults)
};
enum { IN_GS, IN_W, IN_RD, IN_RDT, IN_V, IN_MT, IN_MD, IN_K, N_IN };
// (no commas in these texts: they go into the CSV log)
Input in[N_IN] = {
  {"gs",  "g/cm3",  "soil particle density Gs",                          2.65f,         false},
  {"w",   "",       "gravimetric water content (decimal)",              NAN,           true},
  {"rd",  "g/L",    "offset reading rd_m (blank: water + dispersant)",  5.0f,          false},
  {"rdT", "C",      "temperature of the offset reading (optional)",     NAN,           false},
  {"v",   "mL",     "Vsp suspension volume",                            1000.0f,       false},
  {"mt",  "g",      "air-dry soil mass Mt",                             NAN,           true},
  {"md",  "g",      "oven-dry soil mass Md (instead of mt + w)",        NAN,           true},
  {"k",   "g/L/mm", "hydrometer g/L per mm of travel",                  0.5905511811f, false},
};

// the last finished run: what its LOG FILE has, for the "what do I still need for the graph" list (g)
struct LastRun {
  bool  valid;
  float tEnd;          // run length, s
  bool  refOK;         // hydrometer reference was set
  float refR;          // reference reading, g/L
  bool  hasMd, hasMt, hasW, rdTyped;
  float minD;          // smallest particle diameter reached, um
  bool  blankSensor;   // the blank sensor was logging
  bool  blankRef;      // the blank reference (rb) was set
};


// operator initials (cleared at power-up and when a run stops)
String opInit = "";
String who() { return opInit.length() ? opInit : String("--"); }
bool needInitials() {
  if (opInit.length()) return false;
  Serial.println("# please sign in first with your initials:  op JS");
  return true;
}

String fmt(float v, int dp) { return isnan(v) ? String("--") : String(v, dp); }
String csvNum(float v, int dp) { return isnan(v) ? String("") : String(v, dp); }   // empty cell in Excel

String srcText(const Input &x) {
  switch (x.src) {
    case S_CONST:  return "constant (program default)";
    case S_SAVED:  return "kept from an earlier session";
    case S_BEFORE: return "typed before the run";
    case S_DURING: return "typed during the run at t=" + String(x.tSet, 1) + " s";
    default:       return "not set";
  }
}

void saveInput(int i) {
  String k = String("v_") + in[i].key, s = String("s_") + in[i].key;
  String b = String("b_") + in[i].key;
  prefs.putFloat(k.c_str(), in[i].val);
  prefs.putUChar(s.c_str(), in[i].src);
  prefs.putString(b.c_str(), in[i].by);
}

void loadInputs() {
  for (int i = 0; i < N_IN; i++) {
    String k = String("v_") + in[i].key, s = String("s_") + in[i].key;
    uint8_t src = prefs.getUChar(s.c_str(), S_NONE);
    String b = String("b_") + in[i].key;
    if (src == S_NONE || src == S_CONST) {
      in[i].val = in[i].def;
      in[i].src = isnan(in[i].def) ? S_NONE : S_CONST;
      in[i].by = "--";
    } else {
      in[i].val = prefs.getFloat(k.c_str(), in[i].def);
      in[i].src = S_SAVED;
      in[i].by = prefs.getString(b.c_str(), "--");
      if (i == IN_W && in[i].val >= 1.0f) {        // old firmware stored w in %, drop it
        in[i].val = NAN; in[i].src = S_NONE; in[i].by = "--";
      }
    }
    in[i].tSet = NAN;
  }
}

// ---------- maths ----------
float ft152H(float T) {   // 152H temperature correction (paper Eq. 2), g/L; ~0 at 20 C
  return -12.35952257f + T * (1.51062059f + T * (-0.06923056f + T * 0.00122483f));
}
float waterViscosityPoise(float T) { return 10.0f * 2.414e-5f * powf(10.0f, 247.8f / (T + 273.15f - 140.0f)); }
float waterDensity(float T) {      // g/cm3, Kell
  return (999.83952f + 16.945176f * T - 7.9870401e-3f * T * T - 46.170461e-6f * T * T * T
          + 105.56302e-9f * T * T * T * T - 280.54253e-12f * T * T * T * T * T) / (1 + 16.879850e-3f * T) / 1000.0f;
}
float readingFromDistance(float d) { return (!refSet || isnan(d)) ? NAN : rRef - in[IN_K].val * (d - dRef); }
// blank reading from the blank sensor's distance (same k: same 152H hydrometer type)
float blankFromDistance(float d) { return (!bRefSet || isnan(d)) ? NAN : rbRef - in[IN_K].val * (d - dbRef); }
bool liveBlank() { return blankOK && bRefSet; }

// offset reading rd,m at temperature T: as typed, or shifted from the temperature it was read at
float offsetAt(float T) {
  float rd = in[IN_RD].val;
  if (isnan(rd)) return NAN;
  float Tr = in[IN_RDT].val;
  if (isnan(Tr) || isnan(T)) return rd;
  return rd + ft152H(Tr) - ft152H(T);
}

// D7928 dry mass: md if given, else mt / (1 + w)   (w as a decimal)
float dryMass(String *how) {
  if (!isnan(in[IN_MD].val)) { if (how) *how = "md (oven-dry mass)"; return in[IN_MD].val; }
  if (!isnan(in[IN_MT].val) && !isnan(in[IN_W].val)) {
    if (how) *how = "from mt and w: Md = Mt / (1 + w)";
    return in[IN_MT].val / (1.0f + in[IN_W].val);
  }
  if (how) *how = "not available yet (type md, or mt and w)";
  return NAN;
}

// particle diameter (um) at time t_s for reading R, temperature T
float diameterUm(float R, float T, float t_s) {
  if (isnan(R) || isnan(T) || t_s <= 0) return NAN;
  float H = 16.295f - 0.164f * R;                       // effective depth, cm (D7928, 152H)
  float K = sqrtf(30.0f * waterViscosityPoise(T) / (980.0f * (in[IN_GS].val - waterDensity(T))));
  return 1000.0f * K * sqrtf(H / (t_s / 60.0f));
}

// D7928 mass percent finer (152H)
float percentFiner(float Rc) {
  float Md = dryMass(nullptr);
  if (isnan(Rc) || isnan(Md) || Md <= 0) return NAN;
  float Gs = in[IN_GS].val;
  float a = 0.6226f * Gs / (Gs - 1.0f);
  return a * (in[IN_V].val / 1000.0f) * Rc / Md * 100.0f;
}

// ---------- ToF / temperature ----------
void sortBytes(uint8_t *a, uint8_t n) {
  for (uint8_t i = 1; i < n; i++) { uint8_t v = a[i]; int8_t j = i - 1;
    while (j >= 0 && a[j] > v) { a[j + 1] = a[j]; j--; } a[j + 1] = v; }
}
// PCA9546: turn on one port (0-3)
bool muxSelect(uint8_t port) {
  if (!muxOK) return true;
  Wire.beginTransmission(MUX_ADDR);
  Wire.write((uint8_t)(1 << port));
  return Wire.endTransmission() == 0;
}
bool devicePresent(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}
// which multiplexer ports have a VL6180X plugged in (helps when a cable is in the wrong port)
String portsWithSensor() {
  if (!muxOK) return "no multiplexer";
  String s = "";
  for (uint8_t p = 0; p < 4; p++) {
    muxSelect(p);
    if (devicePresent(VL6180X_ADDR)) s += String(s.length() ? ", " : "") + String(p);
  }
  muxSelect(PORT_SAMPLE);
  return s.length() ? s : String("none");
}
void readDistance(Adafruit_VL6180X &sensor, float &medianMm, float &sdMm, uint8_t &nValid) {
  uint8_t buf[READS_PER_SAMPLE]; nValid = 0;
  for (uint8_t i = 0; i < READS_PER_SAMPLE; i++) {
    uint8_t r = sensor.readRange();
    if (sensor.readRangeStatus() == VL6180X_ERROR_NONE) buf[nValid++] = r;
    delay(5);
  }
  if (nValid == 0) { medianMm = NAN; sdMm = NAN; return; }
  sortBytes(buf, nValid);
  medianMm = (nValid % 2) ? buf[nValid / 2] : 0.5f * (buf[nValid / 2 - 1] + buf[nValid / 2]);
  float mean = 0; for (uint8_t i = 0; i < nValid; i++) mean += buf[i]; mean /= nValid;
  float var = 0;  for (uint8_t i = 0; i < nValid; i++) var += (buf[i] - mean) * (buf[i] - mean);
  sdMm = (nValid > 1) ? sqrtf(var / (nValid - 1)) : 0;
}
void readSample(float &d, float &sd, uint8_t &nv) { muxSelect(PORT_SAMPLE); readDistance(tof, d, sd, nv); }
void readBlank(float &d, float &sd, uint8_t &nv)  { muxSelect(PORT_BLANK);  readDistance(tofB, d, sd, nv); }
float readTempC() {
  tempSensor.requestTemperatures();
  float c = tempSensor.getTempCByIndex(0);
  return (c == DEVICE_DISCONNECTED_C) ? NAN : c;
}

// ---------- log file ----------
void appendTo(const char *path, const String &line) {
  if (!fsOK) return;
  File f = LittleFS.open(path, FILE_APPEND);
  if (f) { f.println(line); f.close(); }
}
void appendLine(const String &line) { appendTo(LOG_PATH, line); }
void dumpFile(const char *path) {
  if (!fsOK || !LittleFS.exists(path)) { Serial.println("# no log file"); return; }
  File f = LittleFS.open(path, FILE_READ);
  Serial.println("#BEGIN");
  while (f.available()) Serial.write(f.read());
  f.close();
  Serial.println("#END");
}
float runTime() { return running ? (millis() - runStartMs) / 1000.0f : 0; }

String inputLine(const char *tag, int i) {
  int dp = (i == IN_K) ? 7 : ((i == IN_GS || i == IN_W) ? 4 : 2);
  return String("# ") + tag + " " + in[i].key + "=" + fmt(in[i].val, dp) + " " + in[i].unit +
         " | " + srcText(in[i]) + " | by " + in[i].by + " | " + in[i].what;
}
String refLine(float t_s) {
  return "# REF t_s=" + String(t_s, 1) + " dist_mm=" + String(dRef, 2) +
         " R=" + String(rRef, 2) + " k=" + String(in[IN_K].val, 7) + " | by " + refBy;
}
String brefLine(float t_s) {
  return "# BREF t_s=" + String(t_s, 1) + " dist_mm=" + String(dbRef, 2) +
         " R=" + String(rbRef, 2) + " k=" + String(in[IN_K].val, 7) + " | by " + rbBy + " | blank hydrometer reading";
}
String blankStatus() {
  if (!muxOK)   return "no multiplexer - rd is typed (rd command)";
  if (!blankOK) return "blank sensor NOT found on port 1 (VL6180X on ports: " + portsWithSensor() + ") - rd is typed";
  if (!bRefSet) return "blank sensor on port 1, NO blank reference yet (type rb<reading>) - rd is typed until then";
  return "live: rd from the blank sensor on port 1 every row";
}
void logAllInputs() {
  for (int i = 0; i < N_IN; i++) appendLine(inputLine("INPUT", i));
  String how; float Md = dryMass(&how);
  appendLine("# INPUT Md_used=" + fmt(Md, 3) + " g | " + how);
}

// ---------- run control ----------
void startRun() {
  if (fsOK) {
    if (LittleFS.exists(PREV_PATH)) LittleFS.remove(PREV_PATH);
    if (LittleFS.exists(LOG_PATH))  LittleFS.rename(LOG_PATH, PREV_PATH);
  }
  running = true; nSamples = 0;
  runStartMs = millis();
  lastSampleMs = runStartMs - SAMPLE_INTERVAL_MS;
  appendLine("# ToF hydrometer log; t=0 at START press; interval_ms=" + String(SAMPLE_INTERVAL_MS) +
             "; percent finer per ASTM D7928 (152H)");
  appendLine("# START | by " + who());
  logAllInputs();
  if (refSet) appendLine(refLine(0) + " (set before run)");
  appendLine("# BLANK sensor: " + String(blankOK ? "on" : "off") + " | " + blankStatus());
  if (liveBlank()) appendLine(brefLine(0) + " (set before run)");
  appendLine(HEADER);
  Serial.println("# RUN STARTED");
  if (!refSet) Serial.println("# no reference yet: at ~1 min read the hydrometer (top of meniscus) and type r<reading>");
  if (isnan(dryMass(nullptr))) Serial.println("# no dry mass yet: type md<g> (or mt<g> and w<decimal>) now, or add it later with +md<g>");
  if (liveBlank()) Serial.println("# blank: live from the blank sensor (rb = " + String(rbRef, 2) + " g/L)");
  else if (blankOK) Serial.println("# blank sensor found: read the BLANK hydrometer and type rb<reading>, e.g. rb5.0");
  else Serial.println("# offset rd = " + fmt(in[IN_RD].val, 2) + " g/L (" + srcText(in[IN_RD]) + ") - type rd<g/L> if you measured your own");
  Serial.println(HEADER);
}

// n-th comma-separated field of a CSV line
String csvField(const String &line, int n) {
  int start = 0;
  for (int k = 0; k < n; k++) {
    int c = line.indexOf(',', start);
    if (c < 0) return "";
    start = c + 1;
  }
  int end = line.indexOf(',', start);
  return end < 0 ? line.substring(start) : line.substring(start, end);
}

// read the finished run's log file: what was given (also values added after the run with +)
bool readLastRun(LastRun &lr) {
  lr = {false, 0, false, NAN, false, false, false, false, NAN, false, false};
  if (!fsOK || !LittleFS.exists(LOG_PATH)) return false;
  File f = LittleFS.open(LOG_PATH, FILE_READ);
  if (!f) return false;
  String lastData = "";
  while (f.available()) {
    String line = f.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) continue;
    char c0 = line.charAt(0);
    if (c0 >= '0' && c0 <= '9') { lastData = line; continue; }          // a data row
    if (line.startsWith("# BREF")) { lr.blankRef = true; continue; }
    if (line.startsWith("# BLANK sensor: on")) { lr.blankSensor = true; continue; }
    if (line.startsWith("# REF")) {
      int r = line.indexOf(" R=");
      if (r >= 0) { lr.refOK = true; lr.refR = line.substring(r + 3).toFloat(); }
      continue;
    }
    if (!line.startsWith("# INPUT ") && !line.startsWith("# SET ")) continue;
    int sp = line.indexOf(' ', 2), eq = line.indexOf('=');
    if (sp < 0 || eq < sp) continue;
    String key = line.substring(sp + 1, eq); key.trim(); key.toLowerCase();
    String rest = line.substring(eq + 1);
    if (rest.startsWith("--")) continue;                                  // "not set"
    if (key == "md") lr.hasMd = true;
    if (key == "mt") lr.hasMt = true;
    if (key == "w")  lr.hasW = true;
    if ((key == "rd" || key == "bl") && rest.indexOf("default") < 0) lr.rdTyped = true;
  }
  f.close();
  if (lastData.length() == 0) return false;
  lr.valid = true;
  lr.tEnd = csvField(lastData, 0).toFloat();
  String Rs = csvField(lastData, 5), Ts = csvField(lastData, 4);
  if (Rs.length() && Ts.length() && !Rs.startsWith("--") && !Ts.startsWith("--"))
    lr.minD = diameterUm(Rs.toFloat(), Ts.toFloat(), lr.tEnd);
  return true;
}

// tells the user exactly what to type so the PC can make the graph for the last run
void printGraphChecklist() {
  if (running) { Serial.println("# a run is going - this list appears when it stops (or type g after x)"); return; }
  LastRun lastRun;
  if (!readLastRun(lastRun)) { Serial.println("# no finished run with data yet: start with s (or D1), stop with x (or D2)"); return; }
  int need = 0;
  Serial.println("# ================== TO MAKE THE GRAPH FOR THE LAST RUN ==================");
  Serial.println("# run length " + String(lastRun.tEnd / 3600.0f, 2) + " h (" + String(lastRun.tEnd / 60.0f, 1) +
                 " min), smallest particle reached: " + fmt(lastRun.minD, 1) + " um");
  // 1. long enough?
  if (lastRun.tEnd < START_CALC_S + 20) {
    Serial.println("# [NEED]  the run is too short for a graph (it needs over 1 minute). Start a new run.");
    need++;
  }
  // 2. hydrometer reference
  if (!lastRun.refOK) {
    Serial.println("# [NEED]  no hydrometer reference (r). It can't be added on the Feather now - on the PC");
    Serial.println("#         give a reading you wrote down, e.g. 45 g/L at minute 1:   --manual 1:45 --by JS");
    need++;
  } else if (lastRun.refR == 0) {
    Serial.println("# [CHECK] the reference was r0 - did the hydrometer really read 0? If not, on the PC give");
    Serial.println("#         the real reading you wrote down, e.g. 45 g/L at minute 1:  --manual 1:45 --by JS");
    need++;
  } else {
    Serial.println("# [OK]    hydrometer reference R = " + String(lastRun.refR, 2) + " g/L");
  }
  // 3. dry soil mass (percent-finer graph)
  if (lastRun.hasMd || (lastRun.hasMt && lastRun.hasW)) {
    Serial.println("# [OK]    soil mass given (" + String(lastRun.hasMd ? "md" : "mt + w") + ")");
  } else {
    need++;
    Serial.println("# [NEED]  dry soil mass, for the percent-finer graph. Sign in (op JS), then type:");
    if (lastRun.hasMt)     Serial.println("#           +w0.024     water content as a decimal (Mt is already there)   or  +md40.81");
    else if (lastRun.hasW) Serial.println("#           +mt41.8     air-dry soil mass in g (w is already there)        or  +md40.81");
    else {
      Serial.println("#           +md40.81                 oven-dry soil mass, g");
      Serial.println("#      or   +mt41.8   and  +w0.024   air-dry mass, g  +  water content as a decimal");
    }
    Serial.println("#         (or later on the PC:  py analyze_psd.py run5_raw.csv --md 40.81 --by JS)");
  }
  // 4. blank
  if (lastRun.blankSensor && lastRun.blankRef) {
    Serial.println("# [OK]    blank read live by the blank sensor (rb set)");
  } else if (lastRun.blankSensor) {
    need++;
    Serial.println("# [NEED]  the blank sensor logged, but no blank reading (rb) was typed. On the PC give the");
    Serial.println("#         blank hydrometer reading you wrote down, e.g. 5.0 g/L at minute 1:  --rb-manual 1:5.0 --by JS");
  } else if (lastRun.rdTyped) Serial.println("# [OK]    blank (rd) reading typed");
  else Serial.println("# [OPTIONAL] blank rd = 5.00 g/L (default). If you read the blank cylinder, type e.g.  +rd5.2");
  // 5. which size classes the run covers
  if (!isnan(lastRun.minD) && lastRun.minD > 2.0f) {
    String miss = "";
    if (lastRun.minD > 50.0f) miss += "Sand, ";
    if (lastRun.minD > 20.0f) miss += "Coarse silt, ";
    if (lastRun.minD > 5.0f)  miss += "Medium silt, ";
    miss += "Fine silt, Clay";
    Serial.println("# [NOTE]  too short to fill: " + miss + "  (2 um needs about 10-12 h; that's fine for a test)");
  }
  Serial.println("# THEN:   close Arduino IDE, open the analysis folder (address bar -> cmd), and type");
  Serial.println("#           py download_log.py COM3 run5.csv     (your COM port, a new name each run)");
  Serial.println("#         -> run5.csv (sheet for Excel) and run5_graph.png (the graphs)");
  Serial.println(need ? "# (type g to see this list again)" : "# Everything needed is there. (type g to see this list again)");
  Serial.println("# ==========================================================================");
}

void stopRun() {
  if (!running) return;
  running = false;
  String how; float Md = dryMass(&how);
  appendLine("# END samples=" + String(nSamples) + " Md_used=" + fmt(Md, 3) + " g | " + how + " | stopped by " + who());
  Serial.println("# RUN STOPPED, samples=" + String(nSamples));
  // sample-specific values belong to this sample only
  for (int i = 0; i < N_IN; i++) if (in[i].perSample) {
    in[i].val = NAN; in[i].src = S_NONE; in[i].tSet = NAN; saveInput(i);
  }
  Serial.println("# mt, w, md cleared for the next sample (use +md<g> to add a value to this finished run)");
  opInit = "";
  Serial.println("# signed out - the next person signs in with  op <initials>");
  printGraphChecklist();
}

void printInfo() {
  Serial.printf("# ToF:%s  DS18B20:%s  flash:%s  running:%d  samples:%lu  live:%s\n",
                tofOK ? "ok" : "MISSING", tempOK ? "ok" : "MISSING", fsOK ? "ok" : "FAILED",
                running, (unsigned long)nSamples, liveOn ? "on" : "off");
  Serial.println("# multiplexer: " + String(muxOK ? "ok" : "not found") + "  |  blank: " + blankStatus());
  if (muxOK && !tofOK) Serial.println("# SAMPLE sensor not found on port 0 (VL6180X on ports: " + portsWithSensor() + ")");
  Serial.println("# signed in: " + (opInit.length() ? opInit : String("nobody (type op <initials>)")));
  if (bRefSet) Serial.printf("# blank reference: %.2f g/L at %.2f mm (by %s)\n", rbRef, dbRef, rbBy.c_str());
  if (refSet) Serial.printf("# reference: %.2f g/L at %.2f mm (by %s)\n", rRef, dRef, refBy.c_str());
  else        Serial.println("# reference: NOT SET (type r<reading>)");
  for (int i = 0; i < N_IN; i++) Serial.println(inputLine("INPUT", i));
  String how; float Md = dryMass(&how);
  Serial.println("# Md used = " + fmt(Md, 3) + " g | " + how);
  if (!running) Serial.println("# (these are the values for the NEXT run - for the run that just finished type g)");
}

void setReference(float R) {
  if (!tofOK) { Serial.println("# cannot set reference: ToF sensor missing"); return; }
  float sum = 0; int n = 0;
  for (int i = 0; i < 3; i++) { float d, sd; uint8_t nv; readSample(d, sd, nv); if (!isnan(d)) { sum += d; n++; } }
  if (n == 0) { Serial.println("# cannot set reference: no valid distance (cap out of range?)"); return; }
  dRef = sum / n; rRef = R; refSet = true; refBy = who();
  prefs.putBool("refSet", true); prefs.putFloat("dRef", dRef); prefs.putFloat("rRef", rRef);
  prefs.putString("refBy", refBy);
  String line = refLine(runTime());
  Serial.println(line);
  if (running) appendLine(line);
}

void setBlankReference(float R) {
  if (!blankOK) { Serial.println("# cannot set blank reference: " + blankStatus()); return; }
  float sum = 0; int n = 0;
  for (int i = 0; i < 3; i++) { float d, sd; uint8_t nv; readBlank(d, sd, nv); if (!isnan(d)) { sum += d; n++; } }
  if (n == 0) { Serial.println("# cannot set blank reference: no valid blank distance (cap out of range?)"); return; }
  dbRef = sum / n; rbRef = R; bRefSet = true; rbBy = who(); rdSmooth = NAN;
  prefs.putBool("bRefSet", true); prefs.putFloat("dbRef", dbRef); prefs.putFloat("rbRef", rbRef);
  prefs.putString("rbBy", rbBy);
  String line = brefLine(runTime());
  Serial.println(line);
  if (running) appendLine(line);
}

// set an input; late = add to the finished run's log only
void setInput(int i, float v, float tExtra, bool late) {
  if (late) {
    if (running) { Serial.println("# '+' adds to a FINISHED run; during a run just type the value"); return; }
    if (!fsOK || !LittleFS.exists(LOG_PATH)) { Serial.println("# no finished run to add to"); return; }
    Input tmp = in[i]; tmp.val = v;
    String line = String("# SET ") + tmp.key + "=" + String(v, 4) + " " + tmp.unit + " | added after the run | by " + who() + " | " + tmp.what;
    appendLine(line);
    if (i == IN_RD && !isnan(tExtra))
      appendLine(String("# SET rdT=") + String(tExtra, 2) + " C | added after the run | by " + who() + " | temperature of the offset reading");
    Serial.println(line);
    Serial.println("# ^ added to the FINISHED run's log. (i shows the values for the NEXT run; g shows this run)");
    printGraphChecklist();                // show what is still missing
    return;
  }
  in[i].val = v;
  in[i].src = running ? S_DURING : S_BEFORE;
  in[i].tSet = runTime();
  in[i].by = who();
  saveInput(i);
  if (i == IN_RD) {               // rd5.2@21.5 -> temperature given; rd5.2 -> used as typed
    in[IN_RDT].val = tExtra; in[IN_RDT].src = isnan(tExtra) ? S_NONE : in[i].src;
    in[IN_RDT].tSet = in[i].tSet; in[IN_RDT].by = who(); saveInput(IN_RDT);
  }
  String line = inputLine("SET", i);
  Serial.println(line);
  if (running) {
    appendLine(line);
    if (i == IN_RD) appendLine(inputLine("SET", IN_RDT));
    if (i == IN_MD || i == IN_MT || i == IN_W) {
      String how; float Md = dryMass(&how);
      appendLine("# SET Md_used=" + fmt(Md, 3) + " g | " + how + " | by " + who());
    }
  }
}

bool pressed(uint8_t pin) {
  if (digitalRead(pin) != HIGH) return false;
  delay(30);
  if (digitalRead(pin) != HIGH) return false;
  while (digitalRead(pin) == HIGH) delay(5);
  return true;
}

void handleCommand(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;
  // ---- sign in:  op JS ----
  String low = cmd; low.toLowerCase();
  if (low.startsWith("op")) {
    String ini = cmd.substring(2); ini.trim();
    String clean = "";
    for (unsigned j = 0; j < ini.length(); j++) if (isAlpha(ini.charAt(j))) clean += ini.charAt(j);
    clean.toUpperCase();
    if (clean.length() < 2 || clean.length() > 4) { Serial.println("# initials must be 2-4 letters, e.g.  op JS"); return; }
    String old = opInit;
    opInit = clean;
    Serial.println("# signed in: " + opInit);
    if (running) appendLine("# OPERATOR " + opInit + " signed in at t=" + String(runTime(), 1) + " s" +
                            (old.length() ? " (was " + old + ")" : String("")));
    return;
  }
  bool late = false;
  if (cmd.charAt(0) == '+') { late = true; cmd = cmd.substring(1); cmd.trim(); }
  // split into letters (key) and the rest (value)
  unsigned n = 0;
  while (n < cmd.length() && isAlpha(cmd.charAt(n))) n++;
  String key = cmd.substring(0, n); key.toLowerCase();
  if (key == "bl") key = "rd";                         // old name for the offset reading
  String rest = cmd.substring(n); rest.trim();
  bool hasVal = rest.length() > 0;
  float val = rest.toFloat();
  float extra = NAN;
  int at = rest.indexOf('@');
  if (at >= 0) extra = rest.substring(at + 1).toFloat();

  // everything except reading/printing needs initials; stopping is always allowed
  bool readOnly = (key == "d" || key == "p" || key == "i" || key == "l" || key == "x" || key == "g");
  if (!readOnly && needInitials()) return;

  // value inputs
  for (int i = 0; i < N_IN; i++) {
    String k = String(in[i].key); k.toLowerCase();
    if (i == IN_RDT) continue;                         // set together with rd
    if (key == k && hasVal) {
      if (i == IN_GS && val <= 1.0f) { Serial.println("# gs must be > 1"); return; }
      if (i == IN_W && (val < 0 || val >= 1.0f)) { Serial.println("# w is a DECIMAL: 2.4 % -> w0.024"); return; }
      if ((i == IN_V || i == IN_MD || i == IN_MT || i == IN_K) && val <= 0) { Serial.println("# value must be > 0"); return; }
      setInput(i, val, extra, late);
      return;
    }
  }
  if (late && key == "rb") { Serial.println("# after the run, give the blank reading on the PC:  --rb-manual 1:5.0 --by JS"); return; }
  if (late) { Serial.println("# '+' works with value inputs, e.g. +md40.81"); return; }

  if (key == "r") {
    if (!hasVal) Serial.println("# usage: r42  (reading at the top of the meniscus, g/L)");
    else setReference(val);
  } else if (key == "rb") {
    if (!hasVal) Serial.println("# usage: rb5.0  (BLANK hydrometer reading at the top of the meniscus, g/L)");
    else setBlankReference(val);
  } else if (key == "cb") {
    bRefSet = false; rdSmooth = NAN; prefs.putBool("bRefSet", false);
    Serial.println("# blank reference cleared - rd is typed again until the next rb");
    if (running) appendLine("# BLANK reference cleared at t=" + String(runTime(), 1) + " s | by " + who());
  } else if (key == "cs") {
    for (int i = 0; i < N_IN; i++) if (in[i].perSample) { in[i].val = NAN; in[i].src = S_NONE; saveInput(i); }
    Serial.println("# sample values (mt, w, md) cleared");
  } else if (key == "c") { refSet = false; prefs.putBool("refSet", false); Serial.println("# reference cleared"); }
  else if (key == "s") { if (!running) startRun(); }
  else if (key == "x") stopRun();
  else if (key == "d") dumpFile(LOG_PATH);
  else if (key == "p") dumpFile(PREV_PATH);
  else if (key == "i") printInfo();
  else if (key == "g") printGraphChecklist();
  else if (key == "e") { if (!running && fsOK) { LittleFS.remove(LOG_PATH); LittleFS.remove(PREV_PATH);
                         Serial.println("# logs erased by " + who()); } }
  else if (key == "l") { liveOn = !liveOn; prefs.putBool("live", liveOn);
                         Serial.println(liveOn ? "# live readings ON" : "# live readings OFF"); }
  else Serial.println("# unknown command: " + cmd + "   (type i for info)");
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  Serial.setTimeout(50);
  delay(500);
  pinMode(BTN_D1, INPUT_PULLDOWN);
  pinMode(BTN_D2, INPUT_PULLDOWN);
  pinMode(TFT_I2C_POWER, OUTPUT);   digitalWrite(TFT_I2C_POWER, HIGH);   // powers STEMMA QT
  pinMode(TFT_BACKLITE, OUTPUT);    digitalWrite(TFT_BACKLITE, LOW);     // screen off
  delay(20);
  Wire.begin();
  Wire.setClock(I2C_CLOCK_HZ);
  muxOK = devicePresent(MUX_ADDR);
  if (muxOK) {
    muxSelect(PORT_SAMPLE); tofOK   = tof.begin(&Wire);
    muxSelect(PORT_BLANK);  blankOK = tofB.begin(&Wire);
    muxSelect(PORT_SAMPLE);
  } else {
    tofOK = tof.begin(&Wire);         // single sensor straight on the Feather, as before
  }
  tempSensor.begin();
  tempSensor.setResolution(12);
  tempOK = tempSensor.getDeviceCount() > 0;
  fsOK = LittleFS.begin(true);
  if (!fsOK) fsOK = LittleFS.begin(true, "/littlefs", 5, "ffat");
  prefs.begin("hydro2", false);
  refSet = prefs.getBool("refSet", false);
  dRef   = prefs.getFloat("dRef", NAN);
  rRef   = prefs.getFloat("rRef", NAN);
  refBy  = prefs.getString("refBy", "--");
  bRefSet = prefs.getBool("bRefSet", false);
  dbRef   = prefs.getFloat("dbRef", NAN);
  rbRef   = prefs.getFloat("rbRef", NAN);
  rbBy    = prefs.getString("rbBy", "--");
  liveOn = prefs.getBool("live", true);
  loadInputs();
  printInfo();
  Serial.println("# sign in first:  op <initials>   then: r42 rb5 k gs w rd v mt md (+ after a run)  s x d p i g e l c cb cs");
}

void loop() {
  if (pressed(BTN_D1) && !running) { if (!needInitials()) startRun(); }
  if (pressed(BTN_D2)) stopRun();
  if (Serial.available()) handleCommand(Serial.readStringUntil('\n'));

  uint32_t now = millis();
  uint32_t interval = running ? SAMPLE_INTERVAL_MS : 1000;
  if (now - lastSampleMs >= interval) {
    lastSampleMs += interval;
    if (!running) lastSampleMs = now;
    if (tofOK) readSample(lastDist, lastSd, lastValid);
    if (blankOK) readBlank(lastBDist, lastBSd, lastBValid);
    lastTemp = readTempC();

    float R  = readingFromDistance(lastDist);
    float Rt = (isnan(R) || isnan(lastTemp)) ? NAN : R + ft152H(lastTemp);
    // blank: live from the blank sensor (same temperature as the sample, so no shift), else typed rd
    float rdLive = liveBlank() ? blankFromDistance(lastBDist) : NAN;
    if (!isnan(rdLive)) rdSmooth = isnan(rdSmooth) ? rdLive : rdSmooth + 0.1f * (rdLive - rdSmooth);
    float rd = (liveBlank() && !isnan(rdSmooth)) ? rdSmooth : offsetAt(lastTemp);
    float Rc = (isnan(R) || isnan(rd)) ? NAN : R - rd;

    if (running) {
      float t_s = (lastSampleMs - runStartMs) / 1000.0f;
      bool started = t_s >= START_CALC_S;              // 40 s: first reading that covers 50 microns
      float D   = started ? diameterUm(R, lastTemp, t_s) : NAN;
      float N   = started ? percentFiner(Rc) : NAN;
      String line = String(t_s, 1) + "," + csvNum(lastDist, 1) + "," + csvNum(lastSd, 2) + "," +
                    String(lastValid) + "," + csvNum(lastTemp, 3) + "," + csvNum(R, 2) + "," + csvNum(Rt, 2) + "," +
                    csvNum(D, 2) + "," + csvNum(N, 2) + "," +
                    csvNum(lastBDist, 1) + "," + csvNum(lastBSd, 2) + "," + (blankOK ? String(lastBValid) : String("")) +
                    "," + csvNum(rdLive, 2);
      appendLine(line);
      Serial.println(line);
      nSamples++;
      if (t_s >= RUN_HOURS * 3600.0f) stopRun();
    } else if (liveOn) {
      Serial.printf("# live: dist=%s mm  T=%s C  R=%s  Rt=%s  Rc=%s g/L  ok=%u/%u",
                    fmt(lastDist, 1).c_str(), fmt(lastTemp, 2).c_str(), fmt(R, 1).c_str(),
                    fmt(Rt, 1).c_str(), fmt(Rc, 1).c_str(), lastValid, READS_PER_SAMPLE);
      if (blankOK) Serial.printf("  | blank dist=%s mm  rd=%s g/L", fmt(lastBDist, 1).c_str(), fmt(rdLive, 1).c_str());
      Serial.println();
    }
  }
}
