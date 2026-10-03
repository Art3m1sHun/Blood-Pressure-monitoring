# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ECG/PPG acquisition on a Raspberry Pi (aarch64) feeding an ONNX model that
estimates SBP/DBP. Two C binaries plus a forked Python inference process.

**Accuracy boundary — state this whenever it is relevant.** The model reports
SBP MAE 9.64 mmHg (`models/*/eval_summary.json`, both models); AAMI/ISO
81060-2 requires within 5 mmHg. This is education/research only, not a
measuring device. Do not soften that in README, UI text, or commit messages.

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
BP_TEST_TIMEOUT=40 bash tests/integration/test_end_to_end.sh "$PWD/bin" "$PWD" <python>
```

Python-side model checks run standalone too:
`python tests/python/test_bp_model.py`, `python src/bpmon_ml/serving/infer_service.py --selftest`.

The model needs numpy + scipy + onnxruntime. `scripts/build.sh` and
`./blood_pressure` auto-detect a conda env named `Blood_Pressure`, else
`python3`; override with `BP_PYTHON`. Without a working interpreter the C side
still builds and acquires — only estimation is disabled.

`.claude/settings.local.json` still allowlists `Bash(make *)`; the Makefile was
replaced by CMake and that entry is dead.

## Architecture

`bin/sensor` (or `bin/sensor_sim`) reads the ADS1115 and streams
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

Libraries are one per `src/` subdirectory, each with its own `CMakeLists.txt`
aggregated by the root one: `common` (util, log), `dsp` (filters, ring buffer),
`core` (queue, SQLite), `ai` (model bridge). Headers live in one tree,
`include/bpmon/`, and are included as `"bpmon/x.h"`.

`src/bpmon_ml/` is the Python side (not part of the CMake build):
`preprocessing/` (filters, peaks, signal quality index), `features/`
(`ecg_ppg.py` = the 83 ECG+PPG signal features, `ppg_only.py` = the 52 PPG
signal features, `demographics.py` = the 7 demographic features both models use), `models/calib_residual.py` (ONNX predictor), `evaluation/`
(agreement stats, Bland-Altman), `serving/infer_service.py` (the process the
gateway forks; it adds `src/` to `sys.path` itself, so it does not need
`pip install -e .`). Trained artifacts live in `models/<model-dir>/` at the repo
root. `tests/python/test_feature_parity.py` pins every intermediate against
`fixtures/feature_golden.npz` bit for bit; a failure there means a change moved
the numbers. Regenerate it (`--regenerate`) only for a deliberate change.

## Constraints that are not visible from a single file

**Raw goes to the model, filtered goes to storage.** `infer_service.py`
applies zero-phase `filtfilt` exactly as at training time. The C band-pass in
`src/dsp/signal_filter.c` exists for storage and the plot. Never feed the C
output into the model — that filters twice and distorts amplitude and phase.

**`include/bpmon/config.h` must match every `models/<model-dir>/feature_order.json`.**
125 Hz, 10 s, 1250 samples. The Python front-end rejects any other window
length, so a mismatch means every window is refused. The sensor paces itself
to `BP_FS_HZ` with an absolute-deadline `clock_nanosleep`; a fixed-interval
sleep would let error accumulate.

**Model directory selection.** `models/` holds one subdirectory per trained
model — each its own `sbp_delta_model.onnx` / `dbp_delta_model.onnx` /
`feature_order.json` / `preprocessing_stats.npz` / `eval_summary.json`.
`infer_service.py`'s `resolve_model_dir()` picks one via `BP_MODEL_DIR`
(relative to `models/`, or absolute), defaulting to `DEFAULT_MODEL_SUBDIR`
(`PPG-ECG-model`). The GUI's model toggle sets `BP_MODEL_DIR` through
`bpmon_gui/core.py`'s `MODEL_DIRS`. `CalibResidualBPPredictor.__init__`
(`src/bpmon_ml/models/calib_residual.py`) rejects, at load time, any directory whose
`feature_order.json` matches none of three layouts: `ecg_ppg` (83 ECG+PPG
features, older exports), `ecg_ppg_demo` (83 + 7 demographic, the shipped
PPG-ECG-model) and `ppg_only` (52 PPG + 7 demographic, the shipped PPG-model).
An unknown shape fails loudly there rather than silently mispredicting.

**Features must be bit-identical to the training code.** The training repo
is `../model_ai_bp` (sibling directory). `models/PPG-model` was exported at its
commit `3e15205`, `models/PPG-ECG-model` at `3d0e6f8`; see
`models/*/FEATURE_PROVENANCE.md`. After changing any feature function
or replacing a model, run `python scripts/verify_training_parity.py`, which
compares against the training functions at those commits. Until 2026-09-24
the PPG-only model ran best-effort formulas that differed from training;
readings from then carry `_unverified` in their stored status, and
`Estimate.unverified`/`.warnings()` (`bpmon_gui/core.py`) must keep flagging
them. Training semantics worth knowing: gender is 1.0 male / 0.0 female and
anything else is *missing*; `has_age` needs both age and gender. Patient
demographics reach both models only via `BP_PATIENT_AGE`/`_HEIGHT`/`_WEIGHT`/
`_GENDER` env vars, set once at gateway spawn time by
`AcquisitionController.build_environment()`. They are optional: missing fields
become has_*=0, as for the many PulseDB subjects without them.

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

**Model wire protocol** (`src/ai/bp_worker.c` ↔ `src/bpmon_ml/serving/infer_service.py`):
request is `uint32` LE sample count, then N `float64` ECG, then N `float64` PPG;
response is one line: `"<sbp> <dbp> <status> <sqi> <sqi_ecg> <sqi_ppg>"`,
`"REJ <sqi> <sqi_ecg> <sqi_ppg> <reason>"` (quality too low, model not run) or
`"ERR <message>"`. Status is `calibrated` or `population`; `sqi_ecg` is `nan`
for the PPG-only model. `bp_worker_predict` returns 0 / 1 (REJ) / -1 (ERR) and
rejects a reply without all six fields. Stored sessions from before 2026-09-25
may carry `_lowq` / `_unverified` statuses and lack `window_quality`/`sqi`.

**Signal quality index gates the model.** `assess_window()` in
`preprocessing/quality.py` scores every window in [0, 1] (minimum over
per-check sub-indices, each 0.5 exactly at its threshold) and the service does
not run the model below 0.5. Every assessed window, accepted or not, becomes a
`window_quality` row, so a rejected stretch is visible and the rejection rate
reportable; the GUI must not leave the last accepted number looking current.
Thresholds come from `scripts/measure_sqi_thresholds.py`; re-run it before
moving one.

**Calibration is not optional.** The model predicts a *delta* against one real
cuff measurement (`BP_CALIB_SBP` / `BP_CALIB_DBP`). Without it, it falls back to
the training-population mean for everyone. Setting only one of the pair is a
hard error, deliberately, not a silent fallback.

## The failure mode this codebase keeps hitting

Several fixed bugs share one shape: **a confident wrong number with no
indication anything went wrong.** A dead ECG lead still produced a plausible
118-125/78 (it was the calibration anchor plus noise); dropped samples shifted
the timeline invisibly; a truncated model reply desynchronised the response
stream so each window got the previous one's answer; pure noise on both
channels passed the quality gate because the peak detectors find ~120-140
"beats"/min in noise on either channel, so the heart rates agreed. The gate
now also requires each used channel to be periodic (`periodicity()` >= 0.60 in
`preprocessing/quality.py`, thresholds measured on noise and PulseDB), and
since 2026-09-25 a window that fails is not estimated at all.

When adding anything to the estimation path, ask what it does when its input is
garbage. Never let it pass silently: a rejected window replies `REJ` with a
reason, is printed, stored and shown. Withholding a number is only safe
because the withholding itself is that visible.

## Documentation

- `docs/bao_cao_thay_doi.md` — running change report for the whole project
  lifetime, in Vietnamese. **Every change gets a new dated entry** (commit,
  reason, what changed, how it was verified, impact), appended at the end;
  old entries are never rewritten. Keep its "Việc còn mở" table current.
- `report.txt` — 31 review findings with file references and fix status,
  including hardware measurements from 2026-08-13 and an electrode checklist.
  Written in Vietnamese; keep it that way.
- `docs/literature_review.md` + `docs/references.bib` — 13 papers on cuffless BP
  estimation and prioritised improvement directions. Also Vietnamese.

The user writes in Vietnamese; match that in prose and in these documents. Code,
comments and commit messages are in English.

## Notes

- IDE clang diagnostics reporting `'bpmon/x.h' file not found` are false
  positives — the checker runs without CMake's `-Iinclude`. Trust the build.
- `patient_gui.py` (Tkinter patient entry / live plot / CSV export) and
  `src/filter.c` + `include/bpmon/filter.h` came in from the `application`
  branch. `src/filter.c` is the older fixed-coefficient filter bank and is **not
  built** — `src/dsp/signal_filter.c` superseded it. The GUI still expects
  `sensor_app`/`sensor` in the working directory and a `make` build; the
  binaries are now `bin/gateway` and `bin/sensor`.
