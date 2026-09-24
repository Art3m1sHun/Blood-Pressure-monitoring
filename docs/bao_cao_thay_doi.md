# Báo cáo thay đổi dự án Blood-Pressure-monitoring

Báo cáo này ghi lại **mọi thay đổi** của dự án, từ lúc mở đến khi đóng dự án.
Mỗi lần có thay đổi thì thêm một mục mới vào **Nhật ký** (mới nhất ở cuối) và
cập nhật mục **Việc còn mở**. Không sửa hay xoá các mục cũ. Nếu một kết luận cũ
sai thì ghi bổ sung ở mục mới.

> **Giới hạn độ chính xác.** Model ECG+PPG báo SBP MAE 9.70 mmHg, model PPG-only
> báo SBP MAE 9.64 mmHg, trong khi AAMI/ISO 81060-2 yêu cầu ≤ 5 mmHg. Dự án chỉ
> dùng cho giáo dục/nghiên cứu, **không phải thiết bị đo huyết áp**.

## Thông tin chung

| Mục | Giá trị |
|---|---|
| Repo | `Blood-Pressure-monitoring`, nhánh làm việc `dev` |
| Repo huấn luyện | `../model_ai_bp` (nhánh `dev`) |
| Phần cứng | Raspberry Pi (aarch64), ADS1115, ECG + PPG, 125 Hz, cửa sổ 10 s |
| Model đang deploy | `models/PPG-ECG-model` (mặc định, export ở `model_ai_bp@295a853`), `models/PPG-model` (export ở `model_ai_bp@3e15205`) |
| Kiểm thử | `scripts/build.sh --test` (CTest), `scripts/verify_training_parity.py` |

## Việc còn mở

| # | Việc | Ghi chú |
|---|---|---|
| O1 | Quality gate để lọt cửa sổ nhiễu thuần | Cửa sổ nhiễu ngẫu nhiên ở cả ECG lẫn PPG vẫn ra `population` (không có `_lowq`), model trả ~128/70. Đây là kiểu lỗi "số sai trông hợp lý". Sửa sẽ đổi hành vi, cần regenerate golden có chủ đích. |
| O2 | Chưa có số đo cuff đi kèm tín hiệu | `bpmon_ml.evaluation` đã có sẵn, nhưng hệ thống chưa ghi số đo cuff cùng thời điểm với tín hiệu nên chưa đánh giá được độ chính xác trên thiết bị thật. |
| O3 | Có model PPG-ECG mới (90 đặc trưng) chưa deploy | `model_ai_bp` HEAD có model 83 + 7 đặc trưng nhân khẩu học, SBP MAE 9.64. Code hiện tại từ chối load shape này. Cần quyết định có deploy hay không. |
| O4 | Dữ liệu session trong lịch sử git | 8 file `sessions/*.db` (36 MB) đã ngừng track nhưng vẫn còn trong lịch sử. Muốn xoá hẳn cần `git filter-repo` và force-push. |
| O5 | Chưa có `scripts/train.py` / `evaluate.py` | Code huấn luyện nằm ở `model_ai_bp` và dùng đường dẫn Windows (`D:/UIT/...`). Cần quyết định có đưa về repo này không. |
| O6 | Domain shift giữa cảm biến và PulseDB | Biên độ và dạng sóng từ ADS1115 khác dữ liệu train (PulseDB đã chuẩn hoá). Chưa đo mức ảnh hưởng. |
| O7 | `refactor.sh` đã chạy xong | Có thể xoá khỏi repo. |
| O8 | Nhánh `dev` chưa push | Toàn bộ commit bên dưới mới chỉ có ở local. |

---

## Nhật ký

### 2026-09-24 · #1 · Commit phần việc đang dở

**Commit:** `650f786`

- Hỗ trợ model PPG-only (`model_ai/PPG-model`): bộ trích 59 đặc trưng, thông tin
  bệnh nhân truyền qua `BP_PATIENT_*`, quality gate riêng cho PPG, cảnh báo trên GUI.
- `sensor_sim`: `BP_SIM_BURST=N` gửi N mẫu đầu không giới hạn tốc độ, dùng cho test.
- `bpmon_ctl.py`: điều khiển start/stop/status GUI từ một terminal khác.

### 2026-09-24 · #2 · Tái cấu trúc repo theo chuẩn Cookiecutter DS

**Commit:** `bb0b499`, `424c32e`, `fe0157d`

**Lý do:** tách dữ liệu, model và code Python theo chuẩn production ML.

**Thay đổi:**

| Trước | Sau |
|---|---|
| `model_ai/<model>/` | `models/<model>/` |
| `model_ai/board_infer_example.py` | `src/bpmon_ml/models/calib_residual.py` |
| `model_ai/bp_infer_service.py` | `src/bpmon_ml/serving/infer_service.py` |
| `sessions/*.db` (bị track nhầm) | `data/raw/sessions/` (bị ignore) |
| `patient_records/` | `data/raw/patient_records/` (bị ignore) |

- Thêm `pyproject.toml` (package `bpmon_ml`, src-layout, cài bằng `pip install -e .`),
  `requirements.txt`, và mở rộng `.gitignore` để loại trừ data, checkpoint, cache.
- `src/` vẫn giữ các thư viện C. Package Python đặt ở `src/bpmon_ml/` để không đụng CMake.
- `database.c` tạo `data/raw/sessions` theo kiểu `mkdir -p`. Nếu chỉ `mkdir` thư mục
  lá thì `test_database` fail khi chạy trong build dir. Lỗi này được phát hiện nhờ chạy
  thử trên bản sao repo.
- Commit `424c32e` chỉ chứa rename (similarity 100%), nên `git log --follow` vẫn
  theo được lịch sử.

**Kiểm chứng:** build sạch, 7/7 test CTest pass, `pip install -e .` hoạt động.

**Tài liệu:** `docs/refactor_plan.md`, `refactor.sh`.

### 2026-09-24 · #3 · Test parity bit-by-bit

**Commit:** `e2cf985`

- `tests/python/test_feature_parity.py` cùng `fixtures/feature_golden.npz`, sinh ra từ
  code **trước khi tách**. Test ghim 86 mảng trên 7 cửa sổ tín hiệu: tín hiệu đã lọc,
  peak, cả hai bộ đặc trưng, nhân khẩu học, quality gate, dự đoán của cả hai model,
  và chuỗi service trả về.
- Chạy bit-exact khi phiên bản numpy/scipy/onnxruntime trùng lúc sinh golden. Nếu
  khác phiên bản thì dùng rtol 1e-5.
- Đã thử cố ý đổi một hằng số và test fail ở 4 mảng, nên test thật sự bắt được sai lệch.

### 2026-09-24 · #4 · Tách module `bpmon_ml`

**Commit:** `73f936a`

- `preprocessing/`: `filters`, `peaks`, `quality` (chuyển ra từ `infer_service.py`).
- `features/`: `statistics`, `pat`, `hrv`, `morphology`, `spectral`, `demographics`,
  `ecg_ppg` (83 đặc trưng), `ppg_only` (52 đặc trưng).
- `models/calib_residual.py` chỉ còn giữ `CalibResidualBPPredictor`.
- Thân hàm được giữ nguyên. **Kiểm chứng:** 86/86 mảng khớp bit-by-bit với golden.

### 2026-09-24 · #5 · Module đánh giá

**Commit:** `6d1506c`

- `evaluation/metrics.py`: ME, SD, MAE, RMSE, tỉ lệ sai số ≤ 5/10/15 mmHg, kiểm tra
  AAMI (|ME| ≤ 5, SD ≤ 8), xếp hạng BHS (A–D), Bland-Altman. Dữ liệu có NaN/Inf sẽ bị
  báo lỗi, không bị lặng lẽ bỏ qua, để độ chính xác báo ra không đẹp hơn thực tế.
- `evaluation/plots.py`: vẽ Bland-Altman và scatter.
- `tests/python/test_evaluation.py`: so với giá trị tính tay.

### 2026-09-24 · #6 · Sửa đặc trưng model PPG-only theo code huấn luyện

**Commit:** `c62aa71`

**Bối cảnh:** code huấn luyện được tìm thấy ở `../model_ai_bp`. Truy lịch sử git cho thấy:

- `models/PPG-model` giống byte-by-byte với bản export ở `model_ai_bp@3e15205`.
  Code đặc trưng tại commit đó và tại HEAD là giống nhau.
- `models/PPG-ECG-model` là bản export ở `model_ai_bp@295a853` (2026-08-13), trích từ
  `ECG_PPG_Calibrated_Model_FINAL.ipynb`.

**Phát hiện:** so sánh trên 87 cửa sổ (30 cửa sổ PulseDB thật dùng để train, 7 cửa sổ
tổng hợp, 50 cửa sổ từ các session đã ghi):

| Phần | Trước khi sửa | Sau khi sửa |
|---|---|---|
| 83 đặc trưng ECG+PPG | khớp 57/57 cửa sổ | khớp 57/57 (không đổi) |
| 52 đặc trưng PPG-only | **10 đặc trưng sai trên 87/87 cửa sổ** | khớp 52/52 trên 87/87 |
| 7 đặc trưng nhân khẩu học | **sai 4/6 trường hợp** | khớp 6/6 |

Các đặc trưng từng sai: `apg_ba/ca/da/ea`, `crest_time_mean`, `crest_time_ratio_mean`,
`reflection_idx_mean`, `dom_freq`, `harmonic_ratio`, `spectral_entropy`. Riêng
`crest_time` gần như luôn ≈ 0, vì code cũ tính `argmax` trên một đoạn vốn bắt đầu
ngay tại đỉnh.

**Thay đổi:**

- Thay các công thức best-effort bằng bản sao đúng của hàm huấn luyện:
  `compute_apg_ratios`, `extract_ppg_morphology_ext`, `compute_spectral_features`.
- Nhân khẩu học làm theo đúng `transform_demo` lúc train:
  - giới tính: nam = 1, nữ = 0, còn lại coi là **thiếu** (trước đây "Other" = 0.5);
  - `has_age` cần có cả tuổi lẫn giới tính;
  - tính toán bằng float32.
- Bỏ `preprocessing/segmentation.py` vì không còn dùng.
- Kết quả mới không còn gắn tag `_unverified`. Kết quả cũ có tag này (tính bằng đặc
  trưng sai) **vẫn bị GUI cảnh báo** là không đáng tin, có test đi kèm.
- Thêm `scripts/verify_training_parity.py` để đối chiếu với code huấn luyện tại đúng
  các commit export. Cần chạy lại mỗi khi thay model hoặc sửa hàm đặc trưng.
- Regenerate golden có chủ đích. Chỉ các mảng PPG-only thay đổi, phần ECG+PPG (dự
  đoán và chuỗi service) giữ nguyên 100%.
- `UNVERIFIED_FEATURES.md` được đổi thành `FEATURE_PROVENANCE.md`, ghi rõ nguồn gốc
  từng đặc trưng.

**Tác động lên dự đoán:** trên 7 cửa sổ tổng hợp, kết quả model PPG thay đổi 0.2–2.8 mmHg.
Sanity check trên 30 cửa sổ PulseDB cũng cho chênh lệch nhỏ và không theo hướng rõ ràng:

| Code | calib = giá trị thật, SBP MAE | population, SBP MAE |
|---|---|---|
| Cũ (best-effort) | 2.22 | 13.02 |
| Mới (đúng code train) | 2.77 | 13.06 |

Phép so này **không** đo độ chính xác, vì mỗi subject chỉ có một cửa sổ và dùng
chính giá trị thật làm điểm hiệu chuẩn. Kết luận đúng chỉ là: model giờ nhận đúng
vector đặc trưng như lúc train. Không thể kết luận model "chính xác hơn".

**Kiểm chứng:** 9/9 test CTest pass. `verify_training_parity.py` báo "identical to
training code". Selftest cả hai model chạy được.
