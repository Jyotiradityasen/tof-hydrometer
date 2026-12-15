# ToF Automated Hydrometer

An automated soil hydrometer test. A time-of-flight (ToF) distance sensor sits above a 152H hydrometer and logs its height every 5 seconds for a 12-hour particle-size test. A PC script turns the log into a lab sheet (percent finer vs particle diameter, sand/silt/clay fractions) and graphs.

It replicates Murad, Jones & Minasny (2020), *Soil Science Society of America Journal* 84:690–699, [doi:10.1002/saj2.20053](https://doi.org/10.1002/saj2.20053).

**Author:** Jyotiraditya Sen ([@Jyotiradityasen](https://github.com/Jyotiradityasen)), Mascitti Turf Lab, UMass Amherst.

<p align="center"><img src="docs/images/lab_setup.jpg" width="380" alt="ToF column in the lab"></p>

**Full write-up (PDF):** [docs/ToF_Hydrometer_Build_and_Method.pdf](docs/ToF_Hydrometer_Build_and_Method.pdf)
**All drawings:** [docs/schematic.html](docs/schematic.html) (download and open in a browser)

---

## What's in this repo

| Folder | What it is |
|---|---|
| `firmware/ToF_Hydrometer/` | Arduino sketch for the Feather (logging, commands, live blank) |
| `analysis/` | PC scripts: `download_log.py` (copy the log off the Feather) and `analyze_psd.py` (lab sheet + graphs) |
| `analysis/examples/` | Simulated logs to try the scripts without hardware |
| `cad/` | 3D-print files for the v8 mount (`stl/`) and the Python script that makes them |
| `docs/` | Write-up PDF, drawings, pictures |

## Parts

| Part | Notes |
|---|---|
| [Adafruit ESP32-S3 Reverse TFT Feather](https://www.adafruit.com/product/5691) | logs to its own flash; screen not used |
| [VL6180X ToF sensor](https://www.adafruit.com/product/3316) | STEMMA QT cable to the Feather |
| [DS18B20 waterproof temperature probe](https://www.adafruit.com/product/381) | needs a 4.7 kΩ resistor |
| 1000 mL cylinder + 152H hydrometer | lightweight styrofoam cap (11 × 20 mm) glued on the stem as the sensor target |
| 3D-printed v8 mount | `cad/stl/ToF_v8_wide_one_plate.3mf`, no supports |
| Half-size breadboard, female headers, jumper wires | female headers lift the Feather ~8 mm so the QT plug fits under it |

**Optional live blank** (reads the blank cylinder automatically): a second VL6180X, a [PCA9546 I2C multiplexer](https://www.adafruit.com/product/5664), STEMMA QT cables 100 mm ([#4210](https://www.adafruit.com/product/4210)) and 400 mm ([#5385](https://www.adafruit.com/product/5385)), and a second cylinder + hydrometer + mount.

## Wiring

<p align="center"><img src="docs/images/breadboard.png" width="720" alt="Breadboard wiring"></p>

- **VL6180X** → the Feather's STEMMA QT socket (on the back of the board).
- **DS18B20**: red → 3V, blue/black → GND, yellow → **pin 5**, and a 4.7 kΩ resistor between pin 5 and 3V.
- **Pin check:** with the USB end at the top, pin 5 is the **3rd pin from the bottom** on the 12-pin side; 3V and GND are the 2nd and 4th pins from the top on the 16-pin side.
- **Buttons** on the Feather: D1 = start, D2 = stop.

With the live blank: multiplexer **IN** → Feather QT socket (100 mm cable), sample sensor → multiplexer **port 0**, blank sensor → **port 1**. Only one temperature probe, in the sample cylinder; the blank stands next to it at the same temperature.

<p align="center"><img src="docs/images/live_blank_two_cylinders.png" width="720" alt="Two cylinders with the multiplexer"></p>

## Setup

### 1. Arduino IDE (on the PC)

| Install | Where | Version |
|---|---|---|
| Arduino IDE 2 | [arduino.cc](https://www.arduino.cc/en/software) | 2.3.x |
| esp32 by Espressif Systems | Tools → Board → Boards Manager | **3.3.12** |
| Adafruit VL6180X | Sketch → Include Library → Manage Libraries (click *Install All* for its dependencies) | latest |
| OneWire | Manage Libraries | latest |
| DallasTemperature | Manage Libraries | latest |

If esp32 doesn't show up, add `https://espressif.github.io/arduino-esp32/package_esp32_index.json` under File → Preferences → *Additional boards manager URLs*.

**Tools menu settings:** Board = *Adafruit Feather ESP32-S3 Reverse TFT*, USB Mode = *Hardware CDC and JTAG*, USB CDC On Boot = *Enabled*, Upload Mode = *UART0 / Hardware CDC*.

Open `firmware/ToF_Hydrometer/ToF_Hydrometer.ino` and upload. The first compile takes 5–10 minutes.

### 2. Python (on the PC)

Install Python 3, then once:

```
py -m pip install -r requirements.txt
```

### 3. Mount

Print `cad/stl/ToF_v8_wide_one_plate.3mf` (no supports). Glue the styrofoam cap on the hydrometer stem. Set the mount on the cylinder rim with the legs at 90° to the spout, with a 20–25 mm gap between the sensor and the cap at the start.

<p align="center"><img src="docs/images/mount_v8_in_cylinder.png" width="520" alt="v8 mount on the cylinder"></p>

### 4. Check

Serial Monitor at **115200 baud, New Line**. Type `op JS` (your initials), then `i`. It should say `DS18B20:ok`, and the distance should change when you lift the cap.

## Running a test

1. Temperature probe in the cylinder, mount on the rim.
2. In the Serial Monitor: `op JS`, then `r42` with the hydrometer reading you see (g/L).
   With the live blank, also read the blank hydrometer and type `rb5.0`. Without it, type the blank with `rd5.0` (default 5.0).
3. Pull the stirrer and press **D1**. The run stops by itself after 12 hours (or press D2 / type `x`).
4. When the dry mass is known, add it to the finished run: `op JS`, then `+md40.81`.
5. Close Arduino IDE, then in the `analysis` folder:

```
py -m serial.tools.list_ports           (find the Feather's COM port)
py download_log.py COM3 run3.csv
```

This saves `run3_raw.csv` (exactly what the Feather logged), `run3.csv` (the lab sheet for Excel) and `run3_graph.png`.

<p align="center"><img src="docs/images/example_graph.png" width="720" alt="Example graph"></p>

### Feather commands

| Command | Does |
|---|---|
| `op JS` | sign in with your initials (needed before any value) |
| `r42` | the hydrometer reads 42 g/L now (sets the distance reference) |
| `rb5.0` | the **blank** hydrometer reads 5.0 g/L now (turns on the live blank) |
| `rd5.2` / `rd5.2@21.5` | typed blank reading (optionally the temperature it was read at); type again to add a later reading |
| `gs2.65` `w0.02` `v1000` `mt41.6` `md40.81` `k0.5906` | particle density, water content (decimal), suspension volume (mL), air-dry mass (g), oven-dry mass (g), g/L per mm |
| `+md40.81` | add a value to the run that just finished |
| `s` / `x` | start / stop (same as D1 / D2) |
| `i` | show sensors and all values |
| `g` | what's still needed for the full graph |
| `d` / `p` | print the latest / previous log |
| `l` | live readings on/off |
| `c` / `cb` / `cs` | clear the reference / blank reference / sample values |
| `e` | erase logs |

### Adding values on the PC instead

```
py analyze_psd.py run3_raw.csv --md 40.81 --by JS
```

Also `--mt` with `--w`, `--rd 5.2`, `--rd-at 120:5.3` (blank read at minute 120), `--rb-manual 1:5.0` (blank hydrometer read 5.0 at minute 1, if `rb` was forgotten), `--manual 1:45` (eye reading 45 g/L at minute 1). Every value you give needs `--by` with your initials and is written into the sheet.

## Several setups, one blank

Only one Feather needs the multiplexer and blank cylinder. The others run the same firmware with the sensor plugged straight into the Feather. Download each Feather, copy the blank Feather's log into the same folder, and make every sheet at once:

```
py analyze_psd.py run6_raw.csv run7_raw.csv@12 --blank-from run5_raw.csv
```

- `run5_raw.csv` is the log of the Feather with the blank sensor.
- `@12` means that run started 12 minutes after the blank run. The blank only changes with temperature, so a few minutes off doesn't matter.
- You get one sheet and graph per run, plus `summary.csv` with every run's size fractions side by side.
- Dry mass per sample: `+md` on each Feather, or a file `run7_inputs.txt` next to the log containing `md = 40.81` (add `--by JS`).

Try it with the simulated logs:

```
cd analysis/examples
py ../analyze_psd.py sim_feather2_raw.csv sim_feather3_raw.csv@10 --blank-from sim_blank_feather_raw.csv
```

## How the numbers are worked out

| Step | Formula | Symbols |
|---|---|---|
| Reading from distance | R = R_ref − k (d − d_ref) | R = hydrometer reading (g/L); d = sensor distance (mm); R_ref, d_ref = reading and distance when `r` was typed; k = 0.5906 g/L per mm |
| Temperature correction | R_t = R + F_t(T) | F_t = 152H correction at temperature T (°C) (paper Eq. 2) |
| Dry mass | M_d = M_t / (1 + w) | M_t = air-dry mass (g); w = water content as a decimal |
| Percent finer (ASTM D7928) | N = [0.6226 G_s / (G_s − 1)] × (V_sp / 1000) × (R − r_d,m) / M_d × 100 | G_s = particle density (2.65); V_sp = suspension volume (1000 mL); r_d,m = blank reading |
| Particle diameter | D = 1000 K √(H / t),  H = 16.295 − 0.164 R | D in µm; t = minutes; H = effective depth (cm); K from water viscosity and G_s |
| Live blank | r_d,m = R_b,ref − k (d_b − d_b,ref) | d_b = blank sensor distance; R_b,ref, d_b,ref = from `rb` |

Readings are smoothed (rolling mean over 10% of elapsed time, the blank over at least 5 minutes, outliers > 3 mm dropped). Calculations start at 40 s. Reading N at 50, 20, 5 and 2 µm splits the sample into sand, coarse/medium/fine silt and clay; the fractions add up to 1.

## Common problems

| Problem | Fix |
|---|---|
| Stuck on "Compiling sketch" | the first compile takes 5–10 minutes; wait |
| Errors after the IDE updated esp32 to 4.x | reinstall esp32 **3.3.12** in the Boards Manager |
| Upload fails / port busy | **upload mode:** hold D0, press and release Reset, then let go of D0. Upload. When it says "Hard resetting via RTS pin", press **Reset** once to start the program |
| Screen still shows "Adafruit Feather ESP32-S3 TFT Demo" | the hydrometer program is not on the board; upload `ToF_Hydrometer.ino` |
| Screen goes black after the upload | normal: the hydrometer program does not use the screen |
| Upload done, but the Serial Monitor shows nothing | press Reset, wait 5 s, pick the port again in Tools → Port, 115200 baud + New Line, type `i`. On a new PC also set **USB CDC On Boot = Enabled** and upload again |
| `DS18B20:MISSING` or temperature blank | the data jumper must be on **pin 5 = 3rd pin from the bottom** (Reset-button end) of the 12-pin side, not the 3rd from the top (that is USB 5V). The jumper, the probe's data wire and the resistor must share **one** breadboard row; the resistor's other leg goes in the + rail. Then press Reset |
| "The Feather is not answering" | tap Reset (not D0), wait 5 s, try again |
| `COM3 is busy` / Access denied | close Arduino IDE |
| `can't open file 'download_log.py'` | run it from the `analysis` folder |
| `i` says the sensor is on the wrong multiplexer port | sample → port 0, blank → port 1 |

## Regenerating the mount

```
pip install numpy trimesh manifold3d
python cad/make_mount_v8.py
```

Sizes (rim 72.5 mm, cap 11 × 20 mm, cage, pin holes) are at the top of the script.

## Reference

Murad, Jones & Minasny (2020). *Soil Science Society of America Journal* 84:690–699. https://doi.org/10.1002/saj2.20053
