# Kế hoạch tái cấu trúc repo (Cookiecutter DS / Production ML)

> Mô hình hiện tại: SBP MAE 9.70 mmHg (`eval_summary.json`). AAMI/ISO 81060-2
> yêu cầu ≤ 5 mmHg. Dự án chỉ dùng cho giáo dục/nghiên cứu, **không phải thiết bị đo**.

## 0. Khác biệt so với template chung

Repo này **không** phải repo notebook + script huấn luyện để lẫn lộn. Nó là hệ
thống nhúng C (CMake) cộng một dịch vụ suy luận Python. Vì vậy có 4 điểm lệch
so với template Cookiecutter:

| Template giả định | Thực tế repo | Cách xử lý |
|---|---|---|
| `src/` là package Python | `src/` đã là thư mục C (`ai/ common/ core/ dsp/ gateway/ sensor/`) do `src/CMakeLists.txt` gom lại | Package Python đặt ở `src/bpmon_ml/` (src-layout chuẩn PyPA). `pyproject.toml` chỉ `include = ["bpmon_ml*"]` nên không đụng thư mục C. Import: `from bpmon_ml.features import ...`, không dùng `from src.xxx`. |
| Có code huấn luyện để chuyển vào `train.py` | Không có. Hai model ONNX được train ở nơi khác; `export_final_model.py` / `ECG_PPG_Calibrated_Model_FINAL.ipynb` không có trong repo | `scripts/train.py` chỉ viết được khi có lại script gốc. Không tự viết một pipeline train mới rồi coi như đó là pipeline đã tạo ra model. |
| Có dữ liệu cuff tham chiếu để `evaluate.py` | `patient_records/*_bp.csv` là **ước tính của model**, không phải số đo cuff | `evaluate.py` chỉ tính được MAE/Bland-Altman khi có cặp (cuff, model) ghi cùng thời điểm. Cần thêm bước ghi cuff trước. |
| Thư mục `models/` chứa checkpoint | `model_ai/<dir>/` chứa ONNX + stats **đã deploy**, nhỏ (5 MB) | Chuyển sang `models/<dir>/`, **vẫn track** trong git vì gateway cần chúng để chạy. Checkpoint train (`*.pt`, `*.ckpt`) bị ignore. |

## 1. Cấu trúc đích

```
.
├── configs/                  # YAML cho preprocess/train/evaluate (giai đoạn 3)
├── data/
│   ├── raw/
│   │   ├── sessions/         # *.db do gateway ghi (trước: sessions/)
│   │   └── patient_records/  # CSV do GUI xuất (trước: patient_records/)
│   ├── processed/            # cửa sổ 10 s đã lọc, .npz
│   └── external/             # dataset công khai (MIMIC, VitalDB, ...)
├── models/
│   ├── PPG-ECG-model/        # trước: model_ai/PPG-ECG-model/
│   └── PPG-model/            # trước: model_ai/PPG-model/
├── notebooks/                # EDA, gọi bpmon_ml sau khi `pip install -e .`
├── reports/figures/          # Bland-Altman, scatter
├── src/
│   ├── ai/ common/ core/ dsp/ gateway/ sensor/   # C, giữ nguyên
│   └── bpmon_ml/
│       ├── preprocessing/    # lọc, peak, chất lượng tín hiệu
│       ├── features/         # PAT, HRV, hình thái sóng, phổ, nhân khẩu học
│       ├── models/           # CalibResidualBPPredictor (ONNX)
│       ├── evaluation/       # MAE/ME/SD/RMSE, Bland-Altman (mới)
│       └── serving/          # infer_service.py: tiến trình gateway fork
├── scripts/                  # build.sh (có sẵn) + preprocess/train/evaluate.py
├── bpmon_gui/  patient_gui.py  tools/  tests/  include/  docs/   # giữ nguyên
├── pyproject.toml  requirements.txt
```

`bpmon_gui/`, `patient_gui.py`, `tools/` là ứng dụng, không phải thư viện ML,
nên không chuyển trong đợt này.

## 2. Bảng đối chiếu file (giai đoạn 1, `refactor.sh`)

| Hiện tại | Mới | Cách chuyển |
|---|---|---|
| `model_ai/PPG-ECG-model/*` | `models/PPG-ECG-model/*` | `git mv` |
| `model_ai/PPG-model/*` (kể cả `UNVERIFIED_FEATURES.md`, bản `board_infer_example.py` tham chiếu, đang untracked) | `models/PPG-model/*` | `git mv` thư mục (file untracked đi theo trên đĩa) |
| `model_ai/board_infer_example.py` | `src/bpmon_ml/models/calib_residual.py` | `git mv` |
| `model_ai/bp_infer_service.py` | `src/bpmon_ml/serving/infer_service.py` | `git mv` |
| `sessions/.gitkeep` | `data/raw/sessions/.gitkeep` | `git mv` |
| `sessions/*.db`, `*.db-wal`, `*.db-shm` (8 file, 36 MB, đang bị track nhầm) | `data/raw/sessions/` | `git rm --cached` + `mv`, sau đó bị ignore |
| `patient_records/` (untracked, 11 MB) | `data/raw/patient_records/` | `mv`, bị ignore |
| — | `src/bpmon_ml/**/__init__.py`, `.gitkeep` cho `data/processed`, `data/external`, `configs`, `notebooks`, `reports/figures` | tạo mới |

## 3. Sửa đường dẫn (giai đoạn 2, cũng trong `refactor.sh`, để unstaged)

| File | Thay đổi |
|---|---|
| `include/bpmon/config.h` | `BP_SERVICE_DEFAULT` → `src/bpmon_ml/serving/infer_service.py` |
| `blood_pressure`, `tests/integration/test_end_to_end.sh` | `BP_SERVICE` → đường dẫn mới |
| `src/bpmon_ml/serving/infer_service.py` | Thêm `src/` vào `sys.path` (gateway `execlp` file này như script, không phụ thuộc `pip install -e`), import `bpmon_ml.models.calib_residual`, `resolve_model_dir()` tính tương đối so với `<repo>/models/` |
| `src/bpmon_ml/models/calib_residual.py` | `EXPORT_DIR` → `<repo>/models/PPG-ECG-model` |
| `bpmon_gui/core.py`, `patient_gui.py` | `INFER_SERVICE`, `MODEL_AI_DIR`, `EXPORT_DIR`, `SESSIONS_DIR` |
| `src/core/database.c` | Ghi session vào `data/raw/sessions/`, tạo thư mục theo kiểu `mkdir -p` (chạy thử cho thấy `test_database` fail nếu chỉ `mkdir` thư mục lá) |
| `tests/c/test_database.c`, `tests/python/test_bp_model.py` | Đường dẫn mới |
| `CLAUDE.md`, `README.md`, comment trong code | `sed`: `model_ai/` → `models/`, tên file cũ → tên mới. `report.txt` giữ nguyên vì là biên bản review có ngày tháng. |

## 4. Tách hàm (giai đoạn 3, sửa code, không nằm trong script)

`git mv` chỉ chuyển nguyên file. Việc tách `calib_residual.py` (795 dòng) thành
module là thay đổi code, làm ở commit riêng sau khi test xanh. Dùng
`git log -L` hoặc `git blame -C -C` để truy lịch sử từng hàm sau khi tách.

| Hàm hiện tại (`board_infer_example.py` → `calib_residual.py`) | Module đích |
|---|---|
| `butter_bandpass_filter`, `preprocess_signals` | `preprocessing/filters.py` |
| `detect_rpeaks`, `detect_ppg_peaks`, `compute_hr_from_peaks` | `preprocessing/peaks.py` |
| `_segment_pulses` | `preprocessing/segmentation.py` |
| `_hf_power_fraction`, `assess_signal_quality`, `assess_ppg_only_signal_quality` (từ `infer_service.py`) | `preprocessing/quality.py` |
| `compute_pat_features` | `features/pat.py` |
| `normalize_01`, `pulse_width_at_level`, `extract_ppg_morphology`, `_apg_wave_ratios`, `_crest_time_features`, `_reflection_index` | `features/morphology.py` |
| `_rr_stats`, `compute_hrv_features`, `compute_ppg_hrv_features` | `features/hrv.py` |
| `zero_crossing_rate`, `_spectral_features` | `features/spectral.py` |
| `extract_demographic_features`, `compute_bmi` | `features/demographics.py` |
| `_stats_feature_names`, `_stats_block`, `extract_handcrafted_for_sample`, `extract_ppg_signal_features` | `features/handcrafted.py` (gom các module trên theo đúng `feature_order.json`) |
| `CalibResidualBPPredictor` | ở lại `models/calib_residual.py` |
| `read_ecg_ppg_window` (hàm demo đọc stdin) | `scripts/` hoặc bỏ |
| `load_calibration`, `load_patient_info`, `resolve_model_dir`, `BPInferenceService`, `_read_exactly`, `main`, `_selftest` | ở lại `serving/infer_service.py` |
| — (mới) MAE, ME ± SD, RMSE, tỉ lệ \|sai số\| ≤ 5/10/15 mmHg (BHS) | `evaluation/metrics.py` |
| — (mới) Bland-Altman (bias, ±1.96 SD), scatter có đường y = x | `evaluation/plots.py` |

Ràng buộc khi tách (xem `CLAUDE.md`):

- Model nhận tín hiệu **thô**, `filtfilt` chạy trong Python. Không đưa output
  bộ lọc C vào `preprocessing/`.
- `extract_handcrafted_for_sample()` phải cho ra đúng 83 đặc trưng theo đúng
  thứ tự `feature_order.json`. Test so sánh vector đặc trưng trước và sau khi
  tách phải bằng nhau bit-by-bit.
- 17 đặc trưng của `PPG-model` chưa được xác minh; giữ tag `_unverified`.

## 5. Quy trình chạy

```bash
git add -A && git commit              # repo phải sạch với file tracked
./refactor.sh --dry-run               # xem trước
./refactor.sh
git commit -m "Restructure: move files into data/, models/, src/bpmon_ml/"
scripts/build.sh --clean --test
git commit -am "Update paths after restructure"
pip install -e .                      # cho notebooks/
```

Commit 1 chỉ chứa rename (similarity 100%) nên `git log --follow` đi qua được.
Sau đó dùng `git log --follow src/bpmon_ml/models/calib_residual.py`.

Đã chạy thử trên bản sao repo: build xanh, 7/7 test CTest pass (C, model
Python, end-to-end), `pip install -e .` import được `bpmon_ml` từ thư mục khác.

## 6. Lưu ý dữ liệu

8 file `sessions/*.db` đã nằm trong lịch sử git. `git rm --cached` chỉ ngừng
track từ commit này trở đi. Muốn xoá hẳn khỏi lịch sử thì cần
`git filter-repo --path sessions/ --invert-paths` và force-push. Việc này viết
lại toàn bộ hash nên cần báo mọi người clone lại.
