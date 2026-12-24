# Real-Time ECG/PPG Acquisition with Cuff-less Blood-Pressure Estimation

A multi-threaded biomedical acquisition system in C for embedded Linux, with an
ONNX model that estimates SBP and DBP from the acquired ECG and PPG.

ECG and PPG are read from an ADS1115 over I2C at a paced 125 Hz, streamed to a
gateway over TCP, band-pass conditioned, stored in SQLite, and fed to a model
that turns one cuff reading plus the two signals into a blood-pressure estimate
every ten seconds.

> **For education and research only.** With one cuff reading the model's SBP
> error (MAE) is 9.0 mmHg in the first 15 minutes and grows to 12.8 mmHg after
> 2-4 hours, measured on its training data. AAMI / ISO 81060-2 requires a mean
> error within 5 mmHg. On this sensor, in seated people, the model was **less
> accurate than simply repeating the cuff reading** (see
> [Model performance](#model-performance)). Do not use this for diagnosis,
> monitoring or treatment.

---

## Quick start

```bash
./blood_pressure --calib 118/76
```

Replace `118/76` with a cuff reading you have just taken. The model predicts the
change from that reading, so without one there is no SBP/DBP.

It builds on first run, starts the gateway and the sensor, prints an estimate
every ten seconds and shows SBP/DBP on the I2C OLED (0x3c, bus 1; `--no-oled`
turns it off). The first number needs about 32 s of clean ECG **and** PPG:

```text
SBP: 119.4 mmHg   DBP: 74.2 mmHg   (calibrated)   90% range: SBP 100-139, DBP 62-86
```

Ctrl-C stops everything and exports the session to `sessions/`.

### Options

| Command | What it does |
| --- | --- |
| `./blood_pressure --calib S/D` | Acquire from the ADS1115, print SBP/DBP and show them on the OLED |
| `./blood_pressure` | The same without a cuff reading: signals are recorded, no SBP/DBP |
| `./blood_pressure --no-oled` | Do not drive the OLED |
| `./blood_pressure --sim` | Synthetic sensor, no hardware needed |
| `./blood_pressure --iio` | Read the ADS1115 through the kernel driver. PPG only, so it records but gives no SBP/DBP |
| `./blood_pressure --serial /dev/ttyUSB0` | Two PPG signals from an ESP32 on a serial port (`--baud N`, default 115200). No ECG, so it records but gives no SBP/DBP; the second PPG is stored in the `ecg` column. Not yet run on real hardware |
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

The first of these that has all three is used: `.venv/bin/python` in this
folder, a conda environment named `Blood_Pressure`, `python3`. Set `BP_PYTHON`
to choose another one.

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
   band-pass             raw 22 s stretch       FIFO logger
   ECG 0.67-30 Hz        every 10 s (2750)      (forked process)
   PPG 0.7-10 Hz              |
        |                     v
        v            model_ai/bp_infer_service.py
    SQLite            (ECG + PPG: NumPy/SciPy + ONNX encoder/head)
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

Two band-passes, for the stored signals only:

| Signal | Band | Filter |
| --- | --- | --- |
| ECG | 0.67 – 30 Hz | 4th-order Butterworth |
| PPG | 0.7 – 10 Hz | 4th-order Butterworth |

The high-pass removes the electrode half-cell offset and baseline wander; the
low-pass removes mains hum and EMG noise. Corners live in
`include/bpmon/config.h`.

**The model gets raw, unfiltered samples.** Its Python front-end applies its own
zero-phase filters (ECG 0.5-40 Hz, PPG 0.5-8 Hz) exactly as at training time;
conditioning in C as well would filter twice and distort both amplitude and
phase.

The first 500 stored samples (4 s) are discarded while the high-pass settles.

**Time is part of the signal**, because the model uses the delay between ECG and
PPG. The sensor keeps to a fixed 125 Hz schedule and catches up after a short
stall. After a stall of more than 200 ms, a failed read or a reconnect, the
stream carries a `GAP` mark and the gateway starts a new stretch, so the model
never sees two pieces joined together.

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
| `test_sensor_pace` | Sampling clock: short stalls are caught up, long ones reported as a gap |
| `test_sensor_list` | Queue ordering, 4 concurrent producers × 2000 samples |
| `test_database` | Schema, batch durability, export completeness, NULL safety |
| `test_bp_model` | Same numbers as the model package, bad-signal rejection, calibration behaviour, wire protocol |
| `test_gateway_windows` | Which samples the gateway hands to the model, across gaps and reconnects |
| `test_serial_bridge` | ESP32 frames: damaged, missing and repeated ones, resets, silence |
| `test_serial_mode` | `--serial` end to end: both PPG signals are recorded, no SBP/DBP comes out |
| `test_end_to_end` | Simulated sensor → gateway → filter → model → SBP/DBP, verified in the database |
| `test_boot_speed` | The boot scripts on a copy of the system files: apply, confirm, revert |
| `test_cuff` | The cuff command on a copy of the service: one number changes, impossible readings are refused |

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
│   ├── 61_siamese_r_*       # the model: encoder, head, config
│   ├── intervals.json       # 90 % intervals and error by time since the cuff
│   ├── stream.py  preprocess.py  sqi.py  rpeak_channel.py  runtime.py  device.json
│   │                        # the model's own front-end, copied unmodified
│   └── README.md            # inputs, outputs and accuracy (Vietnamese)
│
├── tests/{c,python,integration}/
├── tools/oled_display.py    # SBP/DBP on the I2C OLED
├── tools/serial_bridge.py   # ESP32 on a serial port in place of bin/sensor
├── firmware/esp32_ppg/      # the sketch for that ESP32
├── scripts/build.sh
└── sessions/                # exported session databases
```

Each `src/` subdirectory carries its own `CMakeLists.txt`; the root one pulls
them together.

---

## How the model is driven

The model needs **ECG and PPG**. An ONNX encoder turns each 10 s window into an
embedding, and an ONNX head predicts how far SBP/DBP have moved from the cuff
reading. Each window has three channels: filtered ECG, filtered PPG, and the
time since the last R peak. The front-end (filters, R peaks, signal checks,
cuff bookkeeping) is NumPy/SciPy and comes with the model. Reimplementing it in
C would drift from the training pipeline in ways nothing would catch, so the
gateway forks `model_ai/bp_infer_service.py` once and streams windows to it over
pipes. The ONNX sessions are loaded once and reused.

```text
request   "BPW2", uint32 sample count N, float64 time of the last sample,
          then N float64 ECG, then N float64 PPG        (little-endian, raw volts)
response  "<sbp> <dbp> <sbp_pm> <dbp_pm> <status>\n"   or   "ERR <message>\n"
```

`*_pm` are the half-widths of the 90 % interval, in mmHg.

One request holds 2750 contiguous samples (22 s): 10 s before the scored window,
the 10 s window itself, 1 s after it, and up to 1 s of older PPG. The filters
need the signal on both sides, and this sensor's PPG has to be delayed by
0.448 s (`device.json`) to line up with ECG as in the training data. The scored
windows are consecutive and do not overlap, one every 10 s. If the model is
still busy the pending window is dropped rather than queued, and the count of
dropped windows is logged.

No number is produced (the reply is `ERR ...`, logged by the gateway and
explained on the OLED) when:

- ECG or PPG fails the model's signal checks: clipped or flat signal, irregular
  or noisy beats, heart rate outside 40-180 bpm, or ECG and PPG more than 15 bpm
  apart. For an inverted PPG sensor set `BP_PPG_INVERT=1`;
- there is no cuff reading;
- the cuff reading has no matching window yet. The first clean window within
  2 min of the start is paired with it, and the next window gives the first
  number. After 2 min without one, take a new cuff reading and restart;
- the cuff reading is over 240 min old.

`_lowq` is appended once the cuff reading is over 30 min old, where the model
itself warns of a larger error.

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
    status TEXT NOT NULL       -- 'calibrated', +'_lowq' with a cuff reading over 30 min old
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

WAL mode; sample inserts are batched 250 at a time (two seconds) behind a
cached prepared statement, so a power cut loses at most the last two seconds of
stored samples. Estimates commit immediately. Sessions export to
`sessions/session_YYYYMMDD_HHMMSS.db` on shutdown.

---

## Model performance

With one cuff reading (how `--calib` runs), cross-validated by subject on the
training data; details in `model_ai/README.md`:

| Time since the cuff reading | SBP MAE | DBP MAE | 90 % range, SBP / DBP |
| --- | --- | --- | --- |
| up to 15 min | 9.0 mmHg | 5.6 mmHg | ±20 / ±12 mmHg |
| 15-30 min | 10.4 mmHg | 6.4 mmHg | ±23 / ±14 mmHg |
| 30-60 min | 11.5 mmHg | 6.9 mmHg | ±25 / ±15 mmHg |
| 1-2 h | 11.8 mmHg | 6.9 mmHg | ±25 / ±14 mmHg |
| 2-4 h | 12.8 mmHg | 7.2 mmHg | ±27 / ±15 mmHg |

There are no test-set figures for this model.

**On this sensor** (47 seated people from the development group, one cuff
reading, compared with 92 later readings 2-13 minutes after it, through
`bp_infer_service.py` as in a real run; 95 % confidence intervals by person):

| Estimate | SBP MAE | DBP MAE |
| --- | --- | --- |
| Repeat the cuff reading, no model | 6.5 mmHg [4.8, 8.4] | 3.3 mmHg [2.6, 4.1] |
| Previous PPG-only model | 7.7 mmHg [6.2, 9.5] | 4.2 mmHg [3.5, 5.1] |
| This model | 8.2 mmHg [6.3, 10.3] | 4.1 mmHg [3.4, 5.0] |

At rest the model adds error rather than information: SBP is 1.7 mmHg [0.3, 3.4]
worse than repeating the cuff reading. It is not measurably better or worse than
the model it replaced. Blood pressure hardly changes in someone sitting still, so
this says nothing about whether the model follows larger changes; that needs
sessions in which the pressure really moves.

AAMI / ISO 81060-2 requires a mean error within 5 mmHg and an SD within 8 mmHg,
so **these numbers do not qualify the system as a blood-pressure measuring
device.**

---

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `BP_PYTHON` | auto-detected | Interpreter that runs the model |
| `BP_SERVICE` | `model_ai/bp_infer_service.py` | Inference service path |
| `BP_CALIB_SBP` / `BP_CALIB_DBP` | unset | Personal cuff reference (mmHg), taken at start, on the arm without the PPG sensor |
| `BP_MODEL_DIR` | `model_ai/` | Folder with the model files, relative to `model_ai/` |
| `BP_PPG_INVERT` | unset | `1` flips a sensor whose systolic peak points down |
| `BP_NO_ECG` | unset | `1` when the ECG channel carries something else: record, never estimate. `--serial` sets it |
| `BP_THREADS` | `1` | onnxruntime threads for the model; more than one competes with the gateway for cores |

Setting only one of the calibration pair is an error, not a silent fallback.

---

## Chuyển giữa bản debug và bản release

Các lệnh hay dùng nhất, kèm lúc nào dùng: [docs/cac_lenh.md](docs/cac_lenh.md).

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
- Service dùng số cuff đã lưu, và mỗi lần bật máy model coi đó là lúc đo cuff. Đổi số ngay sau khi đo bằng `scripts/cuff.sh S/D`.
- Cài lại service từ đầu: `sudo scripts/install_service.sh --calib S/D --headless --python <python>` từ `~/bp-deploy`. Thiếu `--python` thì service không thấy `.venv` của thư mục này và chỉ ghi tín hiệu, không ra SBP/DBP.
- Service đã đặt `SuccessExitStatus=130 143`: dừng bằng `systemctl stop` không còn bị báo `failed`.
- Xem log service: `journalctl -u bp-monitor -f`. Gỡ hẳn: `sudo scripts/install_service.sh remove`.
- Mỗi bản chạy mô hình của commit mà nó đang giữ. Sai số nằm ở mục [Model performance](#model-performance) và chưa đạt ngưỡng 5 mmHg của AAMI/ISO 81060-2; chỉ dùng cho giáo dục và nghiên cứu, không phải thiết bị đo huyết áp.

## The OLED

`tools/oled_display.py` drives a 128x64 SSD1306/SH1106 over I2C (bus 1, 0x3c;
the ADS1115 at 0x48 shares the bus). It reads `bp_estimate` read-only, so the
single SQLite writer is untouched. `BP_OLED_CTRL=sh1106`, `BP_OLED_FLIP=1`,
`BP_OLED_BUS`, `BP_OLED_ADDR` adjust it; `python tools/oled_display.py --test`
draws a test pattern.

The last reading keeps its normal style; trust problems are text only:
`CUFF OVER 30 MIN OLD`, `NO UPDATE <n>s ago` after 30 s without a new estimate,
`SENSOR STOPPED`. Before the first number, a refused window shows `NO RESULT`
with what to check ("Bad ECG signal / check electrodes"), read from
`gateway.log`.

### Starting at boot

```bash
sudo scripts/install_service.sh --calib 118/76
```

installs the `bp-monitor` service. It starts as soon as the SD card is writable,
without waiting for the network or the desktop. `sudo scripts/install_service.sh
remove` takes it out again. (`scripts/autostart.sh` is the older way: a desktop
login entry, which starts much later. Use one or the other.)

The stored `--calib` is replayed at every start, and the model treats each start
as the moment of that cuff reading. A reading taken days ago is presented as
fresh: the 30-minute warning and the 240-minute limit both count from the start,
and the printed 90 % range is too narrow. Give it a new one before each session,
right after taking it:

```bash
scripts/cuff.sh S/D
```

This changes only the reading and restarts the monitor. Without `S/D` it shows
the stored one.

If the power is cut, the samples stay in `current_session.db` and the next boot appends to it.

### Yocto image

[`meta-blood-pressure/`](meta-blood-pressure/README.md) is a Yocto layer that builds an SD card image
for the Raspberry Pi Zero 2 W with the monitor installed.

### Shorter power-on

`scripts/boot_speed.sh` shortens the time from power-on to the first sample. It
tries the new boot files once before keeping them:

```bash
sudo scripts/boot_speed.sh apply
```

```bash
sudo reboot '0 tryboot'
```

After logging in again:

```bash
sudo scripts/boot_speed.sh confirm
```

If the Pi is not back after two minutes, unplug it and plug it in again: it then
starts with the old boot files. `sudo scripts/boot_speed.sh status` shows where
the time goes and how much RAM Linux has.

`sudo scripts/boot_speed.sh revert` goes back to the original boot, before any
version of this script, so that is slower than the boot before the last `apply`.
What was measured stays in `/var/lib/boot_speed`.

What you give up: remote desktop (wayvnc), sound, printing, NFS client mounts,
the boot splash, the daily `apt` timers, automatic login on the HDMI console,
automatic detection of cameras and DSI displays, and any HDMI picture before the
kernel's display driver has loaded. The boot firmware keeps 16 MB of RAM instead
of 64 MB, which leaves Linux 48 MB more but no hardware video decoding or 3D.
Kernel tracing (`ftrace`) shows numbers in place of some names. SSH, the network
and the USB serial console are not touched. After a kernel update the Pi still
boots, a little slower; `status` says so, and `apply` prepares a new trial.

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
