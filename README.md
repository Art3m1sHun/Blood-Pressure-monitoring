# Real-Time ECG/PPG Acquisition with Cuff-less Blood-Pressure Estimation

A multi-threaded biomedical acquisition system in C for embedded Linux, with an
ONNX model that estimates SBP and DBP from the acquired ECG and PPG.

ECG and PPG are read from an ADS1115 over I2C at a paced 125 Hz, streamed to a
gateway over TCP, band-pass conditioned, stored in SQLite, and fed to a
calibration-residual model that produces a blood-pressure estimate every two
seconds.

> **For education and research only.** The model's reported error
> (SBP MAE 9.7 mmHg) does not meet AAMI / ISO 81060-2, which requires a mean
> error within 5 mmHg. Do not use this for diagnosis, monitoring or treatment.
> See `report.txt`.

---

## Quick start

```bash
./blood_pressure --calib 118/76
```

That is all. It builds on first run and opens the GUI, which starts the
gateway and the sensor itself.

![dashboard](docs/screenshots/dashboard.png)

Add `--no-gui` for the terminal pipeline, which prints an estimate every two
seconds:

```text
Gateway listening on port 1234
Simulated sensor connected, 72 bpm at 125 Hz
SBP: 118.4 mmHg   DBP: 76.9 mmHg   (calibrated)
SBP: 119.1 mmHg   DBP: 76.5 mmHg   (calibrated)
```

Ctrl-C stops everything and exports the session to `sessions/`.

### Options

| Command | What it does |
| --- | --- |
| `./blood_pressure` | Open the GUI |
| `./blood_pressure --calib 118/76` | Open the GUI with the cuff reference filled in |
| `./blood_pressure --no-gui` | Terminal only: acquire from the ADS1115 and print |
| `./blood_pressure --no-gui --sim` | Terminal, synthetic sensor — no hardware needed |
| `./blood_pressure --no-gui --plot` | Terminal, plus the live ECG/PPG plot |
| `./blood_pressure --port 5000` | Listen on another port |
| `./blood_pressure --no-gui --bpm 90` | Simulated heart rate (with `--sim`) |

The GUI ships with the pipeline: pick the cuff reference, choose the hardware
or the simulated sensor, and press **Start Acquisition**. The dial, the two
waveforms and the trend all come from the database the gateway is writing.

### Calibration is not optional

The model predicts a **delta** against one real cuff measurement, not an
absolute pressure. Measure the subject once with a real cuff monitor and pass
it with `--calib SBP/DBP`.

Without it the system falls back to the training-population mean
(117.9 / 63.0 mmHg) as the reference for everyone, and the error roughly
doubles. The launcher warns when this happens, and every estimate is tagged
`population` instead of `calibrated`.

---

## Requirements

```bash
sudo apt install build-essential cmake sqlite3 libsqlite3-dev
sudo apt install python3-pyqt5                # the GUI
pip install numpy scipy onnxruntime           # the model
pip install matplotlib                        # only for --plot
```

`onnxruntime` is what runs the model. If no interpreter with numpy, scipy and
onnxruntime is found, acquisition and storage still work — only the estimates
are disabled, with a warning.

Set `BP_PYTHON` to choose the interpreter explicitly:

```bash
export BP_PYTHON=~/anaconda3/envs/Blood_Pressure/bin/python
```

---

## Architecture

```text
   ADS1115 (I2C, 0x48)
   AIN0 = ECG, AIN1 = PPG
            |
            |  paced at exactly 125 Hz
            v
   bin/sensor  ──TCP──>  bin/gateway
                              |
        ┌─────────────────────┼─────────────────────┐
        |                     |                     |
   band-pass             raw 10 s ring          FIFO logger
   ECG 0.5-40 Hz         buffer (1250)          (forked process)
   PPG 0.5-8  Hz              |
        |                     v
        v            model_ai/bp_infer_service.py
    SQLite            (PPG only: NumPy/SciPy + ONNX encoder/head)
  sensor_data                 |
                              v
                        SBP / DBP  ──>  SQLite bp_estimate
```

### Threads in the gateway

| Thread | Responsibility |
| --- | --- |
| connection | Accept sensor clients |
| sensor_client | Parse the sample stream |
| data | Band-pass filter, fill the model window |
| storage | Write SQLite (batched), export on shutdown |
| bp_estimator | Drive the model, one window at a time |
| signal | `sigwait` for SIGINT/SIGTERM |
| *logger* | Forked process draining the log FIFO |

---

## Signal conditioning

Two band-passes, matching exactly what the model applies internally:

| Signal | Band | Filter |
| --- | --- | --- |
| ECG | 0.5 – 40 Hz | 4th-order Butterworth |
| PPG | 0.5 – 8 Hz | 4th-order Butterworth |

The high-pass removes the electrode half-cell offset and baseline wander; the
low-pass removes mains hum and EMG noise. Corners live in
`include/bpmon/config.h`.

**The model gets raw, unfiltered samples.** Its Python front-end applies
zero-phase `filtfilt` exactly as at training time; conditioning in C as well
would filter twice and distort both amplitude and phase. So the C band-pass
serves storage and the plot, while the model gets the raw ring buffer.

The first 500 samples (4 s) are discarded while the 0.5 Hz high-pass settles.

---

## Building

```bash
scripts/build.sh              # release, binaries into bin/
scripts/build.sh --debug      # -O0 -g
scripts/build.sh --clean      # wipe build/ and bin/ first
scripts/build.sh --test       # build, then run the whole test suite
```

Or drive CMake directly:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

---

## Tests

```bash
scripts/build.sh --test
```

| Test | Covers |
| --- | --- |
| `test_util` | Port parsing: ranges, overflow, junk |
| `test_signal_filter` | DC rejection, pass-band flatness, −3 dB corners, 50 Hz rejection, long-run stability |
| `test_window_buffer` | FIFO ordering across wraparound, partial windows rejected |
| `test_sensor_list` | Queue ordering, 4 concurrent producers × 2000 samples |
| `test_database` | Schema, batch durability, export completeness, NULL safety |
| `test_bp_model` | Model assets, plausibility, determinism, bad-window rejection, calibration behaviour, wire protocol |
| `test_end_to_end` | Simulated sensor → gateway → filter → model → SBP/DBP, verified in the database |

`test_end_to_end` uses `bin/sensor_sim`, so the full pipeline is testable with
no hardware attached.

---

## Project layout

```text
.
├── blood_pressure           # entry point — run this
├── CMakeLists.txt           # aggregates the module builds
├── report.txt               # code review findings
│
├── include/bpmon/           # public headers
│   ├── config.h             # sample rate, window, filter corners
│   ├── signal_filter.h  bp_worker.h  window_buffer.h
│   └── database.h  log.h  sensor_list.h  connection.h  util.h
│
├── src/
│   ├── common/              # util, log            -> bpmon_common
│   ├── dsp/                 # filters, ring buffer -> bpmon_dsp
│   ├── core/                # queue, SQLite        -> bpmon_core
│   ├── ai/                  # model bridge         -> bpmon_ai
│   ├── gateway/             # main.c               -> bin/gateway
│   └── sensor/              # ADS1115 + simulator  -> bin/sensor, bin/sensor_sim
│
├── model_ai/
│   ├── bp_infer_service.py  # adapter the gateway forks (wire protocol)
│   ├── bp_infer.py          # BPEstimator: filter, SQI, ONNX, cuff anchor
│   ├── models/{n130,full}/  # encoder.onnx, head.onnx, conformal.json
│   ├── example/             # 3 min of real sensor PPG + one cuff reading
│   └── README.md            # model spec and accuracy (Vietnamese)
│
├── bp_gui.py                # PyQt5 GUI entry point
├── bpmon_gui/               # core (no toolkit), theme, widgets, app
├── design/                  # the Figma export the GUI follows
├── assets/fonts/            # DM Sans + DM Mono, loaded at runtime
│
├── tests/{c,python,integration}/
├── tools/plot_data.py
├── scripts/build.sh
└── sessions/                # exported session databases
```

Each `src/` subdirectory carries its own `CMakeLists.txt`; the root one pulls
them together.

---

## How the model is driven

The model is **PPG-only**: an ONNX encoder turns each 10 s block into an
embedding, and an ONNX head predicts SBP/DBP from it relative to a cuff anchor
(an ensemble of 3 seeds, with 90 % conformal intervals). Its front-end
(0.7-10 Hz zero-phase band-pass, PPG quality gate, anchor bookkeeping) is
NumPy/SciPy in `model_ai/bp_infer.py`. Reimplementing it in C would drift from
the training pipeline in ways nothing would catch, so the gateway forks
`model_ai/bp_infer_service.py` once and streams windows to it over pipes. The
ONNX sessions are loaded once and reused.

```text
request   uint32 LE sample count, then N float64 ECG, then N float64 PPG
response  "<sbp> <dbp> <status>\n"   or   "ERR <message>\n"
```

The ECG half of the request is ignored by the current model; ECG is still
acquired and stored.

Windows are consecutive and **non-overlapping**, one every 10 s, as the model
was trained. If the model is still busy the pending window is dropped rather
than queued, and the count of dropped windows is logged.

No number is produced (the reply is `ERR ...`, logged by the gateway, with the
reason on stderr) when:

- the block fails the PPG quality gate (skewness, beat-template correlation,
  spectral SNR, heart rate 40-180 bpm) — an inverted sensor fails on skewness
  and the message says to set `BP_PPG_INVERT=1`;
- a calibrated session is still building its anchor: the cuff reading is
  paired with the first 3 clean blocks within 2 min of start, so the first
  calibrated estimate arrives after ~40 s;
- that anchor could not be built within 2 min — restart with a new cuff
  reading rather than run uncalibrated under a calibrated label.

`_lowq` is appended when a number exists but should not be trusted: the cuff
SBP is above the model's training range, or the anchor is over 240 min old.

---

## Database

```sql
CREATE TABLE sensor_data(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,   -- seconds since acquisition start, monotonic
    ecg REAL NOT NULL,         -- band-pass conditioned, volts
    ppg REAL NOT NULL
);

CREATE TABLE bp_estimate(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    sbp REAL NOT NULL,
    dbp REAL NOT NULL,
    status TEXT NOT NULL       -- 'calibrated' or 'population', +'_lowq'
);
```

The GUI adds one more table to the *exported* session, never to
`current_session.db` — the storage thread holds a batch transaction open at
125 Hz, so a second connection gets `SQLITE_BUSY` from `CREATE TABLE` rather
than waiting on the busy handler:

```sql
CREATE TABLE session_info(   -- written after the gateway has exited
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    calib_sbp REAL, calib_dbp REAL,   -- what the estimates are relative to
    mode TEXT NOT NULL,
    sample_rate_hz REAL NOT NULL,
    ecg_band TEXT NOT NULL, ppg_band TEXT NOT NULL,
    accuracy_notice TEXT NOT NULL
);
```

WAL mode; sample inserts are batched 125 at a time (one second) behind a
cached prepared statement. Estimates commit immediately. Sessions export to
`sessions/session_YYYYMMDD_HHMMSS.db` on shutdown.

---

## Model performance

From `model_ai/README.md` — VitalDB test set, unseen subjects, SBP ≤ 130,
default `models/n130`:

| Calibration | SBP MAE | DBP MAE |
| --- | --- | --- |
| None (population) | 8.8 mmHg, but essentially the population mean | 7.3 mmHg |
| Once (how `--calib` runs) | 9.0 mmHg | 6.0 mmHg |
| Every 60 min | 7.7 mmHg | 5.1 mmHg |
| Every 30 min | 6.6 mmHg | 4.3 mmHg |

SBP does not meet AAMI / ISO 81060-2 (mean error within 5 mmHg, SD within
8 mmHg), so **these numbers do not qualify the system as a blood-pressure
measuring device.** `models/full` (SBP 70-220) is selected automatically when
the cuff SBP is above 130.

---

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `BP_PYTHON` | auto-detected | Interpreter that runs the model |
| `BP_SERVICE` | `model_ai/bp_infer_service.py` | Inference service path |
| `BP_CALIB_SBP` / `BP_CALIB_DBP` | unset | Personal cuff reference (mmHg), taken at start, on the arm without the PPG sensor |
| `BP_MODEL_DIR` | `models/n130` (`models/full` if cuff SBP > 130) | Model variant, relative to `model_ai/` |
| `BP_PPG_INVERT` | unset | `1` flips a sensor whose systolic peak points down |
| `BP_DEVICE_OFFSET` | unset (off) | `1` subtracts `model_ai/models/<model>/device_offset.json` (fitted on 2 people only); also `./blood_pressure --device-offset` or the GUI checkbox. The model's startup line says ON/OFF |
| `BP_THREADS` | `1` | onnxruntime threads for the model. `2` cuts inference from ~35 to ~23 ms per 10 s window on a Pi 5 with identical output; more threads compete with the gateway for cores |

Setting only one of the calibration pair is an error, not a silent fallback.

---

## The GUI

`bp_gui.py` (PyQt5) is what `./blood_pressure` opens. It follows the design in
`design/figma_App.tsx`; DM Sans and DM Mono ship in `assets/fonts` and are
loaded at runtime, so no system font install is needed.

![record](docs/screenshots/record.png)

| Page | Shows |
| --- | --- |
| Dashboard | The dial, SYS/DIA/BPM, the 7-estimate averages, the live PPG, and the 14-estimate trend |
| History | The AHA ranges, then every estimate of the session with its status |
| Record | Cuff reference, port, sensor choice, start, Stop and Export, Stop and Discard (deletes the session after a confirmation), Quit Without Saving (discards the session and closes the program), and the process log |

No demographics are collected: the acquisition does not take any.

Every page fits the 7-inch 1024x600 panel without scrolling (minimum window
1000x580). The process log drops ANSI colour codes, empty lines, and the
onnxruntime "GPU device discovery failed" warning that a board without a GPU
prints at every start.

**Two interpreters are involved.** The GUI needs PyQt5 and the model needs
onnxruntime, and here they are different environments — the launcher runs the
GUI under one and exports `BP_PYTHON` so the gateway forks the other for the
model.

Heart rate is derived in the GUI from the systolic peaks of the conditioned
PPG (last 8 s), not by the model. Peaks are picked by prominence, so the broad
bump the ADS1115 board shows about 0.3 s before each peak is not counted as a
beat. No new rate is shown when there are fewer than 4 beats, any interval is
more than 15 % off the median, or the rate falls outside 40-180 bpm.
SYS, DIA and BPM change together: the BPM readout and the Pulse average take
the rate current when each BP estimate arrives, so before the first estimate
all three show `--`. Only the PPG card's header follows the live rate.

### Starting at boot

`./blood_pressure --autostart` makes the GUI start acquisition at launch, as if
Start Acquisition were clicked. To run it on every login of the Raspberry Pi
desktop (auto-login, labwc):

```bash
scripts/autostart.sh install --fullscreen --calib 118/78 --autostart
scripts/autostart.sh remove
```

`install` writes `~/.config/autostart/bp-monitor.desktop`. At login it rebuilds
as Release if `build/` is not one, then runs `./blood_pressure` with the stored
flags; output goes to `~/.cache/bp-monitor/autostart.log`.

The stored `--calib` is replayed on every boot, and the model treats each start
as the moment of that cuff reading. A reading taken days ago is presented as
fresh, and the 240-minute `_lowq` flag never trips. Re-install with a new cuff
reading before each session.

Recording is saved only with Stop and Export; Stop and Discard deletes it. If the power is cut instead, the
samples stay in `current_session.db` and the next boot appends to it.

### What the GUI will not hide

The AHA category badge (Normal, Elevated, Stage 1/2, Crisis) labels the
*number*, not the patient — the model's error spans whole categories. So the
reading is always accompanied by:

- a red banner when the model returned `_lowq`, or when the estimate is
  in population mode, or both;
- `Unreliable` instead of a category, in the sidebar and in History, whenever
  either applies;
- an amber ring instead of a filled dot on untrustworthy points in the trend;
- the accuracy notice, permanently, in the sidebar.

### What differs from the mockup

The Figma design is a mockup with invented data. Three things could not be
carried over honestly:

- its waveforms are a synthetic animation; these are the real conditioned
  samples from `sensor_data`;
- it shows `SpO₂ 98%`, which this hardware does not measure — replaced by the
  filter band;
- its ECG footer reads `25 mm/s · 10 mm/mV · 0.05–150 Hz`; the real values are
  125 Hz and 0.5–40 Hz (ECG) / 0.5–8 Hz (PPG).

### Tkinter version

`patient_gui.py` is the earlier Tkinter GUI. It still works and still collects
patient details; the PyQt one supersedes it.

---

## Target platform

Raspberry Pi (tested on aarch64) and other embedded Linux systems.

Wiring: ADS1115 on `/dev/i2c-1` at address `0x48`, ECG into AIN0, PPG into
AIN1, PGA ±4.096 V, 860 SPS single-shot.

---

## License

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## Author

Nguyen Minh Hung — minhhungthpt2@gmail.com
