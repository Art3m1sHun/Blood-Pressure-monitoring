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

That is all. It builds on first run, starts the gateway and the sensor, prints
an estimate every two seconds and shows SBP/DBP on the I2C OLED (0x3c, bus 1;
`--no-oled` turns it off):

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
| `./blood_pressure` | Terminal pipeline plus SBP/DBP on the I2C OLED (0x3c); `--no-oled` turns the OLED off: acquire from the ADS1115 and print |
| `./blood_pressure --sim` | Terminal, synthetic sensor — no hardware needed |
| `./blood_pressure --port 5000` | Listen on another port |
| `./blood_pressure --bpm 90` | Simulated heart rate (with `--sim`) |

## Requirements

```bash
sudo apt install build-essential cmake sqlite3 libsqlite3-dev
pip install numpy scipy onnxruntime           # the model
pip install smbus2 Pillow                     # the I2C OLED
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
   ECG 0.67-30 Hz        buffer (1250)          (forked process)
   PPG 0.7-10 Hz              |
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
| ECG | 0.67 – 30 Hz | 4th-order Butterworth |
| PPG | 0.7 – 10 Hz | 4th-order Butterworth |

The high-pass removes the electrode half-cell offset and baseline wander; the
low-pass removes mains hum and EMG noise. Corners live in
`include/bpmon/config.h`.

**The model gets raw, unfiltered samples.** Its Python front-end applies
zero-phase `filtfilt` exactly as at training time; conditioning in C as well
would filter twice and distort both amplitude and phase. So the C band-pass
serves storage, while the model gets the raw ring buffer.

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
│
├── tests/{c,python,integration}/
├── tools/oled_display.py    # SBP/DBP on the I2C OLED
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
  paired with the first clean block within 2 min of start (`K_ANCHOR = 1`), so
  the first calibrated estimate arrives after ~20 s;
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

The session export adds one more table to the *exported* session, never to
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
| `BP_DEVICE_OFFSET` | unset (off) | `1` subtracts `model_ai/models/<model>/device_offset.json` (fitted on 2 people only); also `./blood_pressure --device-offset`. The model's startup line says ON/OFF |
| `BP_THREADS` | `1` | onnxruntime threads for the model. `2` cuts inference from ~35 to ~23 ms per 10 s window on a Pi 5 with identical output; more threads compete with the gateway for cores |

Setting only one of the calibration pair is an error, not a silent fallback.

---

## Chuyển giữa bản debug và bản release

Có hai bản checkout của cùng một repo, build riêng nên đổi nhánh để debug không ảnh hưởng bản đang chạy thật:

| | Debug | Release |
| --- | --- | --- |
| Thư mục | repo này (`~/Blood-Pressure-monitoring`) | `~/bp-deploy` (worktree, nhánh `deploy`) |
| Nhánh | tuỳ ý, sửa chưa commit cũng được | chỉ code đã commit |
| Build | `scripts/build.sh --debug` (`-O0 -g`) | `scripts/build.sh --release` |
| Chạy | gõ tay `./blood_pressure --calib S/D` | service `bp-monitor`, tự chạy lúc bật máy |

Cả hai dùng chung cổng 1234, màn OLED, bus I2C và ADS1115, nên **chỉ chạy một bản mỗi lần**. Lệnh `scripts/mode.sh` lo việc này:

```bash
scripts/mode.sh status             # service đang chạy không, commit nào đang deploy
scripts/mode.sh debug              # dừng service release để debug
scripts/mode.sh release [NHÁNH]    # đưa NHÁNH (mặc định: nhánh hiện tại) sang deploy, build release, restart service
```

**Debug:**

```bash
scripts/mode.sh debug
scripts/build.sh --debug
./blood_pressure --calib 118/76        # Ctrl-C để dừng; có thể thêm --sim khi không có cảm biến
```

**Quay lại release:** commit code, rồi chạy `scripts/mode.sh release`. Bản deploy chỉ nhận code **đã commit** và chỉ fast-forward; nếu `deploy` đã lệch khỏi nhánh của bạn thì lệnh dừng lại và không đụng vào service. Build release lỗi thì service giữ nguyên bản cũ.

Lưu ý:
- Quên chạy `mode.sh debug` mà chạy tay `./blood_pressure` thì hai bản tranh cổng/I2C. Gateway mới còn **xoá `current_session.db`** của phiên đang chạy.
- Service dùng `--calib` đã ghi lúc cài (`scripts/install_service.sh --calib S/D --headless --python <python>` từ `~/bp-deploy`). Mỗi lần bật máy model coi đó là lúc đo cuff, nên cần cài lại bằng số cuff mới.
- Service đã đặt `SuccessExitStatus=130 143`: dừng bằng `systemctl stop` không còn bị báo `failed`.
- Xem log service: `journalctl -u bp-monitor -f`. Gỡ hẳn: `sudo scripts/install_service.sh remove`.
- Độ chính xác ở cả hai bản như nhau: SBP MAE 9.0 mmHg, chưa đạt ngưỡng 5 mmHg của AAMI/ISO 81060-2; chỉ dùng cho giáo dục và nghiên cứu, không phải thiết bị đo huyết áp.

## The OLED

`tools/oled_display.py` drives a 128x64 SSD1306/SH1106 over I2C (bus 1, 0x3c;
the ADS1115 at 0x48 shares the bus). It reads `bp_estimate` read-only, so the
single SQLite writer is untouched. `BP_OLED_CTRL=sh1106`, `BP_OLED_FLIP=1`,
`BP_OLED_BUS`, `BP_OLED_ADDR` adjust it; `python tools/oled_display.py --test`
draws a test pattern.

The last reading keeps its normal style; trust problems are text only. A
banner says `NOT CALIBRATED` or `LOW CONFIDENCE`, and `NO UPDATE <n>s ago`
appears after 30 s without a new estimate. The OLED cannot see the model's
`ERR ...` replies (they go to the gateway log), so a refused window shows only
as a growing "ago" counter.

### Starting at boot

To run the pipeline and the OLED on every login of the Raspberry Pi desktop
(auto-login, labwc):

```bash
scripts/autostart.sh install --calib 118/78
scripts/autostart.sh remove
```

`install` writes `~/.config/autostart/bp-monitor.desktop`. At login it rebuilds
as Release if `build/` is not one, then runs `./blood_pressure` with the stored
flags; output goes to `~/.cache/bp-monitor/autostart.log`.

The stored `--calib` is replayed on every boot, and the model treats each start
as the moment of that cuff reading. A reading taken days ago is presented as
fresh, and the 240-minute `_lowq` flag never trips. Re-install with a new cuff
reading before each session.

If the power is cut, the samples stay in `current_session.db` and the next boot appends to it.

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
