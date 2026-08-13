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

That is all. It builds on first run, starts the gateway and the sensor, and
prints an estimate every two seconds:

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
| `./blood_pressure` | Acquire from the ADS1115 |
| `./blood_pressure --sim` | Use a synthetic sensor — no hardware needed |
| `./blood_pressure --plot` | Also open the live ECG/PPG plot |
| `./blood_pressure --calib 118/76` | Supply the personal cuff reference |
| `./blood_pressure --port 5000` | Listen on another port |
| `./blood_pressure --bpm 90` | Simulated heart rate (with `--sim`) |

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
pip install numpy scipy onnxruntime          # the model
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
    SQLite            (NumPy/SciPy + 2 ONNX models)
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
│   ├── bp_infer_service.py  # inference service the gateway forks
│   ├── board_infer_example.py
│   ├── sbp_delta_model.onnx  dbp_delta_model.onnx
│   ├── preprocessing_stats.npz  feature_order.json
│   └── eval_summary.json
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

The model's feature front-end (83 hand-crafted features: amplitude statistics,
first and second derivatives, pulse arrival time, PPG morphology, HRV) is
NumPy/SciPy. Reimplementing it in C would drift from the training pipeline in
ways nothing would catch, so the gateway forks
`model_ai/bp_infer_service.py` once and streams windows to it over pipes. The
ONNX sessions are loaded once and reused.

```text
request   uint32 LE sample count, then N float64 ECG, then N float64 PPG
response  "<sbp> <dbp> <status>\n"   or   "ERR <message>\n"
```

A window covers 10 s and a new one is submitted every 2 s, so the windows
overlap. If the model is still busy the pending window is dropped rather than
queued — a stale estimate is worth less than a fresh one, and the count of
dropped windows is logged.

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
    status TEXT NOT NULL       -- 'calibrated' or 'population'
);
```

WAL mode; sample inserts are batched 125 at a time (one second) behind a
cached prepared statement. Estimates commit immediately. Sessions export to
`sessions/session_YYYYMMDD_HHMMSS.db` on shutdown.

---

## Model performance

From `model_ai/eval_summary.json`:

| Metric | SBP | DBP |
| --- | --- | --- |
| MAE, calibration-based | 9.70 mmHg | 5.28 mmHg |
| R², calibration-based | 0.614 | 0.649 |
| MAE, per subject | 7.86 mmHg | 4.24 mmHg |
| R², per subject | 0.686 | 0.733 |

Trained on 3469 subjects / 75503 windows. AAMI / ISO 81060-2 requires a mean
error within 5 mmHg and a standard deviation within 8 mmHg, so **these numbers
do not qualify the system as a blood-pressure measuring device.**

---

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `BP_PYTHON` | auto-detected | Interpreter that runs the model |
| `BP_SERVICE` | `model_ai/bp_infer_service.py` | Inference service path |
| `BP_CALIB_SBP` / `BP_CALIB_DBP` | unset | Personal cuff reference (mmHg) |

Setting only one of the calibration pair is an error, not a silent fallback.

---

## Patient GUI

`patient_gui.py` (Tkinter) collects patient details, starts the gateway and the
sensor, plots the live ECG/PPG, shows the blood-pressure estimate, and exports
the samples to `patient_records/patient_signal_YYYYMMDD_HHMMSS.csv`.

```bash
scripts/build.sh          # the GUI runs bin/gateway and bin/sensor
python3 patient_gui.py
```

The **Cuff reference SBP / DBP** fields carry the calibration through to the
model as `BP_CALIB_SBP` / `BP_CALIB_DBP`. Leave both blank to run in population
mode; filling in only one is rejected. The interpreter that runs the model is
detected the same way `./blood_pressure` detects it, and `BP_PYTHON` overrides
it.

The estimate panel refreshes once a second from the `bp_estimate` table and
shows a red line whenever the reading should not be trusted — `_lowq` from the
quality gate, `population` when there is no calibration, or both.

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
