# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ECG/PPG acquisition on a Raspberry Pi (aarch64) feeding an ONNX model that
estimates SBP/DBP. Two C binaries plus a forked Python inference process.

**Accuracy boundary — state this whenever it is relevant.** With one cuff
calibration the model reports SBP MAE 9.0 mmHg (`model_ai/README.md`, VitalDB
test, SBP ≤ 130); AAMI/ISO 81060-2 requires within 5 mmHg. This is education/research only, not a measuring device. Do not
soften that in README, UI text, or commit messages.

## Commands

```bash
scripts/build.sh                    # release build, binaries into bin/
scripts/build.sh --clean --debug    # wipe build/ and bin/, then -O0 -g
scripts/build.sh --test             # build, then full CTest suite

./blood_pressure --calib 118/76         # real ADS1115
./blood_pressure --sim --calib 118/76   # synthetic sensor, no hardware
./blood_pressure --plot --calib 118/76  # plus live matplotlib view
```

Single test:

```bash
ctest --test-dir build -R test_signal_filter --output-on-failure
bin/tests/test_signal_filter            # or run the binary directly
BP_TEST_TIMEOUT=90 bash tests/integration/test_end_to_end.sh "$PWD/bin" "$PWD" <python>
```

Python-side model checks run standalone too:
`python tests/python/test_bp_model.py`, `python model_ai/bp_infer_service.py --selftest`,
and the vendored model's own CLI:
`python model_ai/bp_infer.py --ppg model_ai/example/sample_ppg.csv --cuff model_ai/example/sample_cuff.csv`.

The model needs numpy + scipy + onnxruntime. `scripts/build.sh` and
`./blood_pressure` auto-detect a conda env named `Blood_Pressure`, else
`python3`; override with `BP_PYTHON`. Without a working interpreter the C side
still builds and acquires — only estimation is disabled.

`./blood_pressure` opens the PyQt5 GUI (`bp_gui.py`, code in `bpmon_gui/`) by
default; pass `--no-gui` for the terminal-only pipeline. `bpmon_ctl.py`
remote-controls a running GUI (e.g. over SSH). `bpmon_shared/core.py` holds the
toolkit-free acquisition and data access. The older Tkinter `patient_gui.py` was
removed (#31); it was the only GUI with a patient-details form.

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
(`iio_validate_scan_mask_onehot`), so the ECG slot is sent as 0.0. The ADS1115
ALERT/RDY pin is not used. Needs `dtoverlay=ads1115,cha_enable,cha_cfg=5` and
`sudo scripts/iio_setup.sh` each boot; it excludes `bin/sensor`
(the driver owns the chip). Not yet run on real hardware (O20).

Libraries are one per `src/` subdirectory, each with its own `CMakeLists.txt`
aggregated by the root one: `common` (util, log), `dsp` (filters, ring buffer),
`core` (queue, SQLite), `ai` (model bridge). Headers live in one tree,
`include/bpmon/`, and are included as `"bpmon/x.h"`.

## Constraints that are not visible from a single file

**The model is PPG-only and vendored.** `model_ai/bp_infer.py` (`BPEstimator`)
and `model_ai/models/` come from the training repo as a unit; do not edit them —
adapt in `bp_infer_service.py`. The ECG half of each request is ignored.

**Raw goes to the model, filtered goes to storage.** `bp_infer.py` applies
zero-phase `sosfiltfilt` (0.7-10 Hz) exactly as at training time. The C band-pass in
`src/dsp/signal_filter.c` exists for storage and the plot. Never feed the C
output into the model — that filters twice and distorts amplitude and phase.

**`include/bpmon/config.h` must match `model_ai/bp_infer.py`** (`FS`,
`BLOCK`) via `BP_FS_HZ` / `BP_WINDOW_SAMPLES`. 125 Hz, 10 s, 1250 samples. The Python front-end rejects any other
window length, so a mismatch means every window is refused. `BP_INFER_STRIDE`
equals the window: the model takes consecutive, non-overlapping blocks. The sensor paces itself to `BP_FS_HZ`
with an absolute-deadline `clock_nanosleep`; a fixed-interval sleep would let
error accumulate.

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

**Gap sentinel.** When the sensor cannot read a sample it sends `GAP`, which the
gateway queues as a NaN pair so it keeps its position in the sequence. On
receiving it the data thread discards the window in progress. The window buffer
counts samples, not time, so an unmarked hole would hand the model 1250 samples
labelled "10 s" that actually span longer.

**Model wire protocol** (`src/ai/bp_worker.c` ↔ `model_ai/bp_infer_service.py`):
request is `uint32` LE sample count, then N `float64` ECG, then N `float64` PPG;
response is one line, `"<sbp> <dbp> <status>"` or `"ERR <message>"`. Status is
`calibrated` or `population`, suffixed `_lowq` when the cuff is outside the
model's range or the anchor is over 240 min old. Blocks failing the PPG
quality gate get `ERR low PPG quality: ...`, never a number.

**Calibration timing.** The service treats its start time as the cuff time and
builds the anchor from the first `K_ANCHOR` (now 1; was 3) clean blocks within 2 min.
With K = 1 one noisy block that passes SQI skews the whole session — validated on
VitalDB only, not yet on the real sensor. Until then a
calibrated session answers `ERR calibrating`, and if the window expires it
answers `ERR calibration failed` — never population numbers under a calibrated
session.

**Calibration is not optional.** The model predicts a *delta* against one real
cuff measurement (`BP_CALIB_SBP` / `BP_CALIB_DBP`). Without it, it falls back to
the training-population mean for everyone. Setting only one of the pair is a
hard error, deliberately, not a silent fallback.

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

GUI rule: keep the last BP reading in its normal colour and show staleness only
as text — no dimming, no dashes in place of numbers.

The user writes in Vietnamese; match that in prose and in these documents. Code,
comments and commit messages are in English.

## Notes

- IDE clang diagnostics reporting `'bpmon/x.h' file not found` are false
  positives — the checker runs without CMake's `-Iinclude`. Trust the build.
- `src/filter.c` + `include/bpmon/filter.h` came in from the `application`
  branch. `src/filter.c` is the older fixed-coefficient filter bank and is **not
  built** — `src/dsp/signal_filter.c` superseded it.
