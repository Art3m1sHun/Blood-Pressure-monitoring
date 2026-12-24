# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ECG/PPG acquisition on a Raspberry Pi (aarch64) feeding an ONNX model that
estimates SBP/DBP. Two C binaries plus a forked Python inference process.

**Accuracy boundary — state this whenever it is relevant.** With one cuff
reading the model reports SBP MAE 9.0 mmHg in the first 15 min, rising to
12.8 mmHg after 2-4 h (`model_ai/README.md`: cross-validated by subject on its
training data, no test-set figures); AAMI/ISO 81060-2 requires within 5 mmHg. On
this sensor, 47 seated people 2-13 min after the cuff, it scored 8.2 mmHg against
6.5 mmHg for simply repeating the cuff reading, so at rest it adds no information.
This is education/research only, not a measuring device. Do not soften that in
README, UI text, or commit messages. When judging a model, always score "repeat
the cuff reading" next to it.

## Commands

```bash
scripts/build.sh                    # release build, binaries into bin/
scripts/build.sh --clean --debug    # wipe build/ and bin/, then -O0 -g
scripts/build.sh --test             # build, then full CTest suite

./blood_pressure --calib 118/76         # real ADS1115
./blood_pressure --sim --calib 118/76   # synthetic sensor, no hardware
```

Single test:

```bash
ctest --test-dir build -R test_signal_filter --output-on-failure
bin/tests/test_signal_filter            # or run the binary directly
BP_TEST_TIMEOUT=90 bash tests/integration/test_end_to_end.sh "$PWD/bin" "$PWD" <python>
```

Python-side model checks run standalone too:
`python tests/python/test_bp_model.py` and
`python model_ai/bp_infer_service.py --selftest`.

The model needs numpy + scipy + onnxruntime. `scripts/build.sh` and
`./blood_pressure` try `.venv/bin/python`, then a conda env named
`Blood_Pressure`, then `python3`; override with `BP_PYTHON`. Without a working
interpreter the C side still builds and acquires — only estimation is disabled.

`./blood_pressure` runs the terminal pipeline and shows SBP/DBP on an I2C OLED
(`tools/oled_display.py`, SSD1306 at 0x3c on bus 1; `--no-oled` to skip). The
PyQt5 GUI, `bpmon_ctl.py`, the matplotlib plot and the Figma design were
removed (RAM on a Pi Zero 2 W). `bpmon_shared/core.py` holds the toolkit-free
data access the OLED uses. `scripts/install_service.sh --calib S/D` runs it at
power-on as `bp-monitor.service` (`scripts/autostart.sh`: at desktop login);
`scripts/cuff.sh S/D` gives that service a new cuff reading and restarts it;
`scripts/boot_speed.sh` shortens the boot; `scripts/optimize_pi.sh` disables
unused services.

`meta-blood-pressure/` is a Yocto (scarthgap) layer that builds an image for the Pi Zero 2 W. It
fetches the app from GitHub at the `SRCREV` in its recipe, not from this tree, and has its own
service units and `bp-cuff`, so changes to the scripts or to what the app needs at run time must be
carried over there. Not yet built in full or run on real hardware (O27).

## Architecture

`bin/sensor` (or `bin/sensor_sim`, or `bin/sensor_iio`) reads the ADS1115 and streams
`"<ecg> <ppg>\n"` lines over TCP. `bin/gateway` accepts them, conditions the
signals, stores them, and drives the model. Threads inside the gateway:

```
connection -> sensor_client -> [shared_list] -> data -> [filtered_list] -> storage
                                                  |                           ^
                                                  +-> [bp_mailbox] -> bp_estimator
                                                                          |
                                                                    [bp_result]
```

plus a `sigwait` thread for SIGINT/SIGTERM and a **forked** logger process
draining a FIFO.

`bin/sensor_iio` (`./blood_pressure --iio`) gets PPG from the kernel IIO
`ti-ads1015` driver, clocked by an `iio-trig-hrtimer` trigger at `BP_FS_HZ` and
buffered in the kernel; it detects lost samples from the kernel timestamps and
sends `GAP`. **PPG only:** the driver buffers one channel
(`iio_validate_scan_mask_onehot`), so the ECG slot is sent as 0.0 and the model
refuses every window: this mode records but gives no SBP/DBP. The ADS1115
ALERT/RDY pin is not used. Needs `dtoverlay=ads1115,cha_enable,cha_cfg=5` and
`sudo scripts/iio_setup.sh` each boot; it excludes `bin/sensor`
(the driver owns the chip). Not yet run on real hardware (O20).

`tools/serial_bridge.py` (`./blood_pressure --serial DEV`) takes two PPG signals
from an ESP32 (`firmware/esp32_ppg`) and sends the second one in the ECG slot.
**The ECG quality check does not catch that:** a second PPG passes it and the
model answers with a normal-looking number. So the launcher sets `BP_NO_ECG=1`
and the service refuses every window. Any new source without a real ECG needs the
same. Not yet run on real hardware (O26).

Libraries are one per `src/` subdirectory, each with its own `CMakeLists.txt`
aggregated by the root one: `common` (util, log), `dsp` (filters, ring buffer),
`core` (queue, SQLite), `ai` (model bridge). Headers live in one tree,
`include/bpmon/`, and are included as `"bpmon/x.h"`.

## Constraints that are not visible from a single file

**The model needs ECG and PPG, and is vendored.** The ONNX files, their config,
`intervals.json`, `device.json` and the front-end (`stream.py`, `preprocess.py`,
`sqi.py`, `rpeak_channel.py`, `runtime.py`) come from the training side as a
unit. Do not edit or rename them; adapt in `bp_infer_service.py`. The folder must
hold exactly one encoder, head and config of the same version, or the service
refuses to start.

**The time between ECG and PPG is an input.** `device.json` delays PPG by 0.448 s,
measured with `bin/sensor` as it is: ECG read first, then PPG, with 1.5 ms
conversion waits. Changing that order or timing in `read_sensor.c` invalidates
the constant without any visible sign.

**Raw goes to the model, filtered goes to storage.** `model_ai/preprocess.py`
applies zero-phase `sosfiltfilt` (ECG 0.5-40 Hz, PPG 0.5-8 Hz) exactly as at
training time. The C band-pass in `src/dsp/signal_filter.c` + `zero_phase.c`
exists for storage (forward-backward in blocks, so ECG and PPG stay
time-aligned; stored data runs 4-5 s behind live). Never feed the C output into
the model — that filters twice and distorts amplitude and phase.

**`include/bpmon/config.h` must cover what `model_ai/stream.py` asks for**
(`PAST`, `WIN`, `AHEAD`, plus the PPG delay) via `BP_FS_HZ` /
`BP_WINDOW_SAMPLES`. 125 Hz; one request is a contiguous 22 s stretch (2750
samples): 10 s past context, the 10 s window that is scored, 1 s look-ahead, up
to 1 s for the PPG delay. The service refuses anything shorter, so a mismatch
means every window is refused; `test_bp_model` compares the two.
`BP_INFER_STRIDE` is 10 s, so the scored windows are consecutive and do not
overlap although the stretches do. The sensor paces itself to `BP_FS_HZ`
with an absolute-deadline `clock_nanosleep`; a fixed-interval sleep would let
error accumulate. After a stall it catches up on the old schedule; past
`BP_STALL_LIMIT_SAMPLES` (200 ms) it sends `GAP` and starts a new one.

**One SQLite connection, one writer.** The storage thread holds a batch
transaction open almost permanently at 125 Hz. `PRAGMA journal_mode` and
`CREATE TABLE` return `SQLITE_BUSY` immediately instead of waiting on the busy
handler, so a second connection cannot even initialise. The inference thread
publishes to `bp_result`; storage does the writing. `db_insert` also caches a
prepared statement in module state and assumes that single writer.

**Forked children inherit the blocked signal mask.** The gateway blocks
SIGINT/SIGTERM process-wide for its `sigwait` thread, and both `fork()` and
`execlp()` preserve the mask. Any child must `sigprocmask(SIG_SETMASK, &empty)`
before exec, or signals sent to it are silently discarded. Both the logger fork
and `bp_worker.c` do this.

**`write_log_format()` appends its own newline.** Do not put `\n` in the format
string.

**Gap sentinel.** When the sensor cannot read a sample, or has stalled past the
limit, it sends `GAP`, which the gateway queues as a NaN pair so it keeps its
position in the sequence. The gateway adds one itself at the first data of every
connection, so a restarted sensor cannot continue an old window. On receiving it
the data thread discards the window in progress. The window buffer counts
samples, not time, so an unmarked hole would hand the model 2750 samples
labelled "22 s" that actually span longer.

**Model wire protocol** (`src/ai/bp_worker.c` ↔ `model_ai/bp_infer_service.py`):
request is `"BPW2"`, `uint32` LE sample count N, `float64` time of the last sample
(CLOCK_MONOTONIC), then N `float64` ECG, then N `float64` PPG;
response is one line, `"<sbp> <dbp> <sbp_pm> <dbp_pm> <status>"` (`_pm`: half-width
of the 90 % interval) or `"ERR <message>"`. Status is `calibrated`, suffixed
`_lowq` once the cuff reading is over 30 min old. Windows failing the ECG/PPG
quality gate get `ERR low signal quality: ...`, never a number. The tag makes a
gateway and a service from different versions stop with a message instead of
misreading each other.

**Calibration timing.** The service treats its launch as the cuff time and
anchors it to the first clean window within 2 min; the next window gives the
first number (~32 s of clean signal). Until then it answers `ERR calibrating`,
and if the 2 min pass, or the reading gets older than 240 min,
`ERR calibration failed`. There is a single anchor window, so one noisy window
that passes SQI skews the whole session.

**Calibration is not optional.** The model predicts a *delta* against one real
cuff measurement (`BP_CALIB_SBP` / `BP_CALIB_DBP`). Without it there is no
estimate (`ERR no cuff reading`); this model has no population mode, and
`population` rows only occur in sessions recorded with earlier models. Setting
only one of the pair is a hard error, deliberately, not a silent fallback. The
installed service replays its stored `--calib` at every boot as if just measured.

**The service starts before most of the system.** `bp-monitor.service` has
`DefaultDependencies=no` and waits only for a writable root filesystem: no
network, no udev, no `/boot/firmware`, no NTP time. Anything it needs earlier
belongs in `scripts/boot_prepare.sh`, which runs as root from a copy in
`/usr/local/lib/bp-monitor/`; the OLED start screen there is generated from
`tools/oled_display.py --boot-frame`. After changing either, run
`sudo scripts/install_service.sh refresh`. Send that screen one I2C message per
`i2ctransfer` call: several in one call hung the bus the ADS1115 is on.

**Boot files are never edited in place first.** `scripts/boot_speed.sh apply`
only writes a `tryboot.txt`; `confirm` keeps it, and refuses unless the Pi is
running from it. `revert` returns to the original system, not to the state before
the last `apply`. `BP_SYSROOT` points both boot scripts at a scratch tree;
`test_boot_speed` uses that, so extend it with any change there.

## The failure mode this codebase keeps hitting

Several fixed bugs share one shape: **a confident wrong number with no
indication anything went wrong.** A dead ECG lead still produced a plausible
118-125/78 (it was the calibration anchor plus noise); dropped samples shifted
the timeline invisibly; a truncated model reply desynchronised the response
stream so each window got the previous one's answer.

When adding anything to the estimation path, ask what it does when its input is
garbage. Prefer surfacing the problem (the service returns `ERR <reason>` and
prints the reason to stderr once per change) over letting it pass silently.

## Documentation

- `report.txt` — 31 review findings with file references and fix status,
  including hardware measurements from 2026-08-13 and an electrode checklist.
  Written in Vietnamese; keep it that way.
- `docs/literature_review.md` + `docs/references.bib` — 13 papers on cuffless BP
  estimation and prioritised improvement directions. Also Vietnamese.
- `docs/bao_cao_thay_doi.md` — change log. Add a dated entry for every change you make.
- `docs/cac_lenh.md` — the commands the user runs on the Pi, in Vietnamese. Keep it in
  step with the scripts.

OLED rule: keep the last BP reading in its normal style and show staleness only
as text (`NO UPDATE ...`) — no dimming, no dashes in place of numbers.

The user writes in Vietnamese; match that in prose and in these documents. Code,
comments and commit messages are in English.

## Notes

- IDE clang diagnostics reporting `'bpmon/x.h' file not found` are false
  positives — the checker runs without CMake's `-Iinclude`. Trust the build.
