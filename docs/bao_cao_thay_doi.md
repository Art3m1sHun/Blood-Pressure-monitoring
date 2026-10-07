# Báo cáo thay đổi dự án Blood-Pressure-monitoring

Báo cáo này ghi lại **mọi thay đổi** của dự án, từ lúc mở đến khi đóng dự án.
Mỗi lần có thay đổi thì thêm một mục mới vào **Nhật ký** (mới nhất ở cuối) và
cập nhật mục **Việc còn mở**. Không sửa hay xoá các mục cũ. Nếu một kết luận cũ
sai thì ghi bổ sung ở mục mới.

> **Giới hạn độ chính xác.** Từ #12, model đang deploy là model PPG-only vendored
> (`model_ai/`). Với 1 lần hiệu chuẩn cuff, model này báo SBP MAE 9.0 mmHg (TEST
> VitalDB, SBP ≤ 130, `model_ai/README.md`). Trước đó: 9.64 mmHg (#8–#11) và 9.70 mmHg
> (trước 2026-09-24). AAMI/ISO 81060-2 yêu cầu ≤ 5 mmHg. Dự án chỉ dùng cho giáo
> dục/nghiên cứu, **không phải thiết bị đo huyết áp**.

## Thông tin chung

| Mục | Giá trị |
|---|---|
| Repo | `Blood-Pressure-monitoring`, nhánh làm việc `dev` |
| Repo huấn luyện | `../model_ai_bp` (nhánh `dev`) |
| Phần cứng | Raspberry Pi (aarch64), ADS1115, **chỉ một tín hiệu PPG** (từ #12), 125 Hz, cửa sổ 10 s |
| Model đang deploy | Từ #12: `model_ai/bp_infer.py` + `model_ai/models/{n130,full}` (PPG-only, encoder/head ONNX, vendored). `models/PPG-ECG-model` và `models/PPG-model` còn trong repo nhưng không được gateway dùng nữa (xem O15). |
| Kiểm thử | `scripts/build.sh --test` (CTest), `scripts/verify_training_parity.py` |

## Việc còn mở

| # | Việc | Ghi chú |
|---|---|---|
| O1 | ~~Quality gate để lọt cửa sổ nhiễu thuần~~ | **Đã xong ở #9** (`03ebbe5`). |
| O2 | Chưa có số đo cuff đi kèm tín hiệu | `bpmon_ml.evaluation` đã có sẵn, nhưng hệ thống chưa ghi số đo cuff cùng thời điểm với tín hiệu nên chưa đánh giá được độ chính xác trên thiết bị thật. |
| O3 | ~~Có model PPG-ECG mới (90 đặc trưng) chưa deploy~~ | **Đã deploy ở #8** (`814944b`). |
| O4 | Dữ liệu session trong lịch sử git | 8 file `sessions/*.db` (36 MB) đã ngừng track nhưng vẫn còn trong lịch sử. Muốn xoá hẳn cần `git filter-repo` và force-push. |
| O5 | Chưa có `scripts/train.py` / `evaluate.py` | Code huấn luyện nằm ở `model_ai_bp` và dùng đường dẫn Windows (`D:/UIT/...`). Cần quyết định có đưa về repo này không. |
| O6 | Domain shift giữa cảm biến và PulseDB | Biên độ và dạng sóng từ ADS1115 khác dữ liệu train (PulseDB đã chuẩn hoá). Chưa đo mức ảnh hưởng. |
| O7 | `refactor.sh` đã chạy xong | Có thể xoá khỏi repo. |
| O8 | Nhánh `dev` chưa push | Toàn bộ commit bên dưới mới chỉ có ở local. |
| O9 | Tín hiệu phần cứng thật chưa có nhịp tim nhận ra được | Theo gate mới (#9), cả 25/108 cửa sổ phần cứng từng "đạt" đều trông như nhiễu; phần còn lại vốn đã `_lowq`. Cần kiểm tra điện cực, kẹp PPG, nối đất và mạch ADS1115 (xem checklist điện cực trong `report.txt`) trước khi đánh giá thêm. |
| O10 | Một cửa sổ PulseDB nhịp không đều bị gắn `_lowq` | 1/30 cửa sổ PulseDB (periodicity 0.37) bị gắn cờ. Chấp nhận được vì cờ chỉ cảnh báo, không chặn kết quả. Cần xem lại nếu dùng thiết bị cho người rối loạn nhịp. |
| O11 | **Từ #10 cửa sổ nhịp không đều bị chặn hẳn** | Cửa sổ PulseDB ở O10 giờ không còn ra số. Người rung nhĩ hoặc nhịp không đều có thể không nhận được kết quả nào. Nếu cần, có thể thêm kiểm tra riêng cho nhịp không đều (ví dụ template-matching) thay cho periodicity. |
| O12 | ~~`patient_gui.py` (GUI cũ) chưa biết cửa sổ bị loại~~ | **Đã xong ở #12**: GUI này đọc thông báo của service và xoá con số cũ khi cửa sổ bị từ chối. |
| O13 | Ngưỡng SQI chưa được kiểm chứng trên tín hiệu thô từ board | Dữ liệu phiên đã lưu là tín hiệu đã qua bộ lọc C. Cần ghi một phiên có điện cực tốt và một phiên cố ý tháo điện cực để xác nhận lại ngưỡng. Từ #12 ngưỡng là `SQI_TH` trong `model_ai/bp_infer.py`. |
| O14 | Tính năng của #10–#11 và các commit cùng đợt bị bỏ khi merge (#12) | Gồm: bảng `window_quality` và cột `bp_estimate.sqi`, nhập nhân khẩu học, nút chuyển model, `--no-auto-start` / `--stop` của GUI, thư mục `data/raw/sessions/`. Các tính năng này gắn với giao thức và model cũ. Nếu cần thì làm lại trên model mới. |
| O15 | Code và model cũ còn trong repo nhưng không chạy | `src/bpmon_ml/`, `models/`, `scripts/verify_training_parity.py`, `tests/python/test_feature_parity.py`, `test_evaluation.py` (chưa đăng ký với CTest). `bpmon_ctl.py` import `bpmon_gui.core`, module không còn tồn tại, nên chạy sẽ lỗi. Cần quyết định xoá hay chuyển sang model mới. |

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

### 2026-09-24 · #7 · Predictor hỗ trợ model ECG+PPG có nhân khẩu học

**Commit:** `01467cd`

- `CalibResidualBPPredictor` nhận thêm layout `ecg_ppg_demo` (83 đặc trưng ECG+PPG
  + 7 nhân khẩu học), bên cạnh `ecg_ppg` và `ppg_only`. Layout không rõ vẫn bị từ chối
  ngay khi load.
- Tách `build_input()` ra để dựng đúng vector đầu vào như lúc train: z-score đặc trưng
  tín hiệu, rồi nối thêm nhân khẩu học theo thứ tự trong `feature_order.json`.
- Service đọc `BP_PATIENT_*` cho mọi model có dùng nhân khẩu học.
- **Kiểm chứng:** không đổi output của các model lúc đó (golden khớp bit-by-bit).

### 2026-09-24 · #8 · Deploy model PPG-ECG mới (90 đặc trưng)

**Commit:** `814944b`

**Nguồn:** `model_ai_bp@3d0e6f8`. File ONNX, `feature_order.json` và
`preprocessing_stats.npz` giống byte-by-byte với `PPG-ECG/export_board/` tại commit
đó và tại HEAD `cc6d313`. Code đặc trưng giống nhau giữa hai commit; chỉ hàm huấn
luyện `find_best_n` thay đổi, không ảnh hưởng suy luận. Model cũ (`295a853`, 83 đặc
trưng) vẫn còn trong lịch sử git.

**Thay đổi:**

- `models/PPG-ECG-model/`: ONNX mới (đầu vào `[None, 90]`), stats có thêm các giá trị
  `demo_*`, cùng `eval_summary.json` và `window_averaging_curve.json`.
- Thêm `FEATURE_PROVENANCE.md` cho model này.
- `verify_training_parity.py` giờ dựng lại **toàn bộ vector đầu vào** bằng code huấn
  luyện và so với `build_input()`.
- Cập nhật số liệu 9.70 → 9.64 mmHg ở README, GUI (`ACCURACY_NOTICE`), CLAUDE.md,
  `metrics.py`. Sửa help text của `blood_pressure`: thông tin bệnh nhân có được đưa vào
  model, và `--ppg-model` chạy được.
- Test mới: `BP_PATIENT_*` phải làm thay đổi kết quả của model mặc định, để phát hiện
  trường hợp thông tin bệnh nhân bị bỏ qua âm thầm. Golden giờ chạy mọi bệnh nhân
  mẫu qua cả hai model.

**Kiểm chứng:**

| Kiểm tra | Kết quả |
|---|---|
| Toàn bộ vector đầu vào PPG-ECG so với pipeline train | khớp 342/342 cặp (cửa sổ, bệnh nhân) |
| Toàn bộ vector đầu vào PPG so với pipeline train | khớp 522/522 cặp |
| Golden | chỉ `pred`/`service` của PPG-ECG đổi; model PPG giữ nguyên 100% |
| CTest | 9/9 pass |

**Độ chính xác báo cáo** (`eval_summary.json`, 1840 subject CalBased):

| | SBP | DBP |
|---|---|---|
| MAE cửa sổ | 9.64 mmHg | 5.31 mmHg |
| Bland-Altman | +0.15 ± 12.68 | +0.02 ± 7.14 |
| MAE theo subject | 7.67 mmHg | 4.19 mmHg |

SBP vẫn không đạt AAMI, cả về ME lẫn SD. So với model cũ (9.70) chỉ tốt hơn nhẹ, và
tập test đã đổi (2156 → 1840 subject), nên hai con số không so sánh chặt chẽ được.

**Lưu ý khi dùng:** với giới tính "Other" hoặc để trống, model bỏ qua cả tuổi
(`has_age = 0`), vì lúc train không có trường hợp này.

### 2026-09-24 · #9 · Quality gate bắt được nhiễu thuần

**Commit:** `03ebbe5`

**Nguyên nhân lỗi:**

- Bộ dò đỉnh có thời gian trơ 0.3 s, nên trên nhiễu cả hai kênh đều ra khoảng
  120–140 bpm. Kiểm tra "nhịp tim ECG và PPG khớp nhau" vì vậy vẫn thỏa.
- Kiểm tra nhiễu tần số cao của ECG chỉ bắt nhiễu trắng, và chỉ vừa sát ngưỡng.
- Kết quả là model trả ~128/70 với trạng thái sạch.

**Sửa:** mỗi kênh mà model dùng phải có tính tuần hoàn, tức đỉnh tự tương quan chuẩn
hoá ở độ trễ ứng với 40–200 bpm phải ≥ 0.60 (hàm `periodicity()` trong
`preprocessing/quality.py`). Áp dụng cho cả gate ECG+PPG và gate PPG-only. Kết quả
vẫn được trả ra, chỉ gắn `_lowq` kèm lý do.

**Cơ sở chọn ngưỡng** (đo trên cửa sổ đã lọc):

| Tín hiệu | Periodicity |
|---|---|
| Nhiễu trắng / hồng / nâu, ECG (500 mẫu mỗi loại) | max 0.14 / 0.24 / 0.54 |
| Nhiễu trắng / hồng / nâu, PPG | max 0.27 / 0.36 / 0.54 |
| 30 cửa sổ PPG PulseDB thật | trung vị 0.88, p10 0.80, min 0.37 |
| Tín hiệu tổng hợp / simulator sạch | 0.75–0.93 |

Ngưỡng 0.5 vẫn để lọt khoảng 1% nhiễu nâu ở model PPG-only, nên chọn 0.6.

**Tác động:**

- Trên 108 cửa sổ phần cứng thật đã ghi, **cả 25 cửa sổ từng qua gate đều bị gắn
  `_lowq`**. Nghĩa là tới nay chưa có bản ghi phần cứng nào có nhịp tim nhận ra được
  (xem O9).
- 1/30 cửa sổ PulseDB (nhịp không đều) cũng bị gắn cờ (xem O10).
- Chi phí khoảng 1 ms mỗi kênh cho mỗi cửa sổ.

**Kiểm chứng:**

- Test mới cho nhiễu trắng, hồng và nâu (5 mẫu mỗi loại) chạy qua service của cả hai
  model: tất cả bị gắn `_lowq`; cửa sổ sạch vẫn qua.
- Golden chỉ đổi phần quality và hậu tố status của w3 (nhiễu) và w6 (PPG phẳng);
  không số dự đoán nào thay đổi.
- CTest 9/9 pass.

### 2026-09-25 · #10 · Chỉ số SQI cho từng cửa sổ, chặn cửa sổ xấu trước khi dự đoán

**Commit:** *(xem commit "SQI: score each window and reject bad ones before the model")*

**Lý do:** Cổng chất lượng cũ chỉ trả về đạt/không đạt, lại chạy *sau* model: cửa sổ
xấu vẫn ra con số, chỉ bị gắn thêm `_lowq`. Yêu cầu mới là mỗi đoạn tín hiệu thu từ
board được chấm một điểm SQI; đoạn xấu thì **chặn hẳn**, không đưa vào model, còn
đoạn tốt mới đi tiếp sang bước dự đoán. Đây cũng là việc số 8 (S-SQI) trong
`docs/literature_review.md`.

**Thay đổi:**

- `preprocessing/quality.py`: hàm mới `assess_window()` trả về `QualityReport`
  (`sqi`, `sqi_ecg`, `sqi_ppg`, `accepted`, `reason`, `subscores`). Mỗi phép kiểm tra
  là một chỉ số con được quy tuyến tính từng đoạn về [0, 1], với **ngưỡng loại nằm
  đúng ở 0.5**. SQI của kênh là min các chỉ số con của kênh đó; SQI của cửa sổ là min
  trên tất cả. Vì vậy SQI ≥ 0.5 tương đương với "mọi phép kiểm tra đều đạt". Lý do
  bị loại lấy từ chỉ số con thấp nhất, và lỗi trên một kênh được ưu tiên hơn lỗi
  "hai kênh lệch nhịp" vì nó chỉ rõ cần sửa ở đâu.
- Các chỉ số con mới:
  - skewness PPG (S-SQI, Elgendi 2016);
  - kurtosis ECG (kSQI, Li & Clifford);
  - tỷ lệ mẫu thô dính biên (tín hiệu phẳng hoặc ADC bão hoà);
  - nhịp tim phải nằm trong 40–200 bpm.
  Các chỉ số cũ giữ nguyên ngưỡng: periodicity, HF power của ECG, độ lệch nhịp giữa
  hai kênh.
- `serving/infer_service.py`: đổi thứ tự thành kiểm tra đầu vào → lọc → SQI → chỉ
  chạy model khi SQI ≥ 0.5. Giao thức trả lời mới:
  `"<sbp> <dbp> <status> <sqi> <sqi_ecg> <sqi_ppg>"` / `"REJ <sqi> <sqi_ecg> <sqi_ppg> <lý do>"` / `"ERR ..."`.
  Không còn sinh `_lowq`.
- `bp_worker.c`: `bp_worker_predict` trả 0 (ước lượng) / 1 (REJ) / -1 (lỗi). Câu trả
  lời thiếu trường SQI bị coi là lỗi, không được âm thầm coi là tin cậy.
- `gateway/main.c`: in `REJECTED (SQI x.xx): <lý do> -- no estimate for this window`
  cho **mọi** cửa sổ bị loại. Luồng storage ghi một dòng `window_quality` cho mỗi cửa
  sổ đã chấm, và chỉ ghi `bp_estimate` (có thêm cột `sqi`) khi cửa sổ được chấp nhận.
  Vẫn giữ nguyên tắc một kết nối, một writer.
- `database.c`: bảng mới `window_quality(timestamp, sqi, sqi_ecg, sqi_ppg, accepted, reason)`.
  Cột `sqi` được thêm vào `bp_estimate` bằng `ALTER TABLE` nếu gặp một
  `current_session.db` cũ còn sót lại.
- `scripts/measure_sqi_thresholds.py` (mới): đo mọi chỉ số con trên nhiễu, PulseDB,
  sim và các phiên phần cứng.
- Selftest của `infer_service.py` trước đây dùng hình sin; giờ nó bị loại đúng (không có
  QRS), nên đã đổi sang dạng sóng có đỉnh R và xung PPG lệch.

**Cơ sở chọn ngưỡng** (đo ngày 2026-09-25, cửa sổ 10 s đã lọc):

| Chỉ số | Nhiễu (1500 cửa sổ) | PulseDB (30) | Sim | Ngưỡng |
|---|---|---|---|---|
| Skewness PPG | p10/p90 −0.61/+0.53 (trắng) | min 0.15, trung vị 0.72 | 0.92–1.55 | ≥ 0.0 |
| Kurtosis ECG | 2.2–4.9; hình sin 1.5 | — | 8–19 | ≥ 4.0 |
| Tỷ lệ mẫu dính biên | 0.00 | 0.00 | 0.00 | ≤ 0.20 |

- **Skewness không tách được nhiễu khỏi xung thật.** Hai phân bố chồng lên nhau; việc
  tách nhiễu vẫn do periodicity đảm nhận. Skewness chỉ dùng để bắt dạng sóng bị lật
  ngược hoặc đối xứng. Với ngưỡng 0, không cửa sổ PulseDB nào bị loại, và chỉ 0.8 %
  cửa sổ phần cứng có nhịp đều bị loại.
- **Kurtosis:** Li & Clifford dùng ngưỡng 5, nhưng các cửa sổ ECG phần cứng duy nhất
  qua được mọi kiểm tra khác chỉ đạt 5.2–6.2, quá sát. Ngưỡng 4.0 vẫn tách được sóng
  tuần hoàn trơn (< 3) khỏi QRS.
- Dữ liệu phiên phần cứng đã đi qua bộ lọc C trước khi lưu, nên chỉ dùng để đối
  chiếu, không dùng làm chuẩn.

**Tác động:**

- **Cửa sổ xấu không còn ra con số nào.** Ở phiên mới không còn `_lowq`; các phiên cũ
  vẫn được GUI cảnh báo như trước.
- Tỷ lệ chấp nhận:
  - PulseDB: 29/30. Cửa sổ nhịp không đều (periodicity 0.37) giờ **bị chặn**, không
    còn chỉ bị gắn cờ (xem O10, O11).
  - Sim: 391/393; 2 cửa sổ bị loại là 2 cửa sổ cuối phiên.
  - Phần cứng đã ghi: **0/307 với model ECG+PPG, 78/307 với model PPG-only**. Kết quả
    này khớp với O9: tín hiệu phần cứng tới nay chưa có nhịp tim nhận ra được.
- Features và dự đoán không đổi: golden chỉ đổi ở các mảng `*_quality` / `*_service`,
  và đã tái tạo có chủ đích. `verify_training_parity.py`: 0 mismatch.

**Kiểm chứng:**

- `test_bp_model.py` 100/100 check. Test mới `test_sqi_rejects_shape_and_saturation`
  kiểm tra PPG lật ngược, PPG bị cắt đỉnh, ECG hình sin, và việc PPG-only bỏ qua kênh
  ECG. Nhiễu trắng/hồng/nâu ở cả hai model đều ra `REJ`.
- `test_database`: bảng `window_quality`, NaN được ghi thành NULL, cột `sqi`.
- End-to-end với `sensor_sim`: SQI 0.98, `window_quality` có dòng `accepted = 1`,
  `bp_estimate.sqi` có giá trị.
- `scripts/build.sh --test`: 9/9 pass; build không có cảnh báo.

### 2026-09-25 · #11 · GUI hiển thị SQI và cửa sổ bị loại

**Commit:** *(xem commit "GUI: show the SQI and rejected windows, never a stale reading")*

**Lý do:** Sau #10, cửa sổ xấu không còn ra con số. Nếu GUI chỉ đọc `bp_estimate`,
nó sẽ giữ nguyên con số tốt gần nhất trong suốt quãng tín hiệu xấu, trông như đó là
kết quả hiện tại. Đây đúng là kiểu lỗi "con số tự tin, không có cảnh báo" mà dự án
đã gặp nhiều lần.

**Thay đổi:**

- `bpmon_gui/core.py`:
  - `WindowQuality`, `fetch_window_quality()`, `latest_window_quality_id()`,
    `rejection_rate()`.
  - `Estimate` có thêm trường `sqi` (None với phiên cũ).
  - Hàm export mới `export_quality_csv()`. `export_estimates_csv()` thêm cột `sqi`.
  - Mọi truy vấn đều chịu được file phiên cũ không có cột `sqi` hoặc bảng
    `window_quality`.
- `bpmon_gui/app.py`:
  - Nếu cửa sổ mới nhất bị loại: số SYS/DIA và kim đồng hồ chuyển về `--`, và banner
    hiện `SIGNAL REJECTED (SQI x.xx) — no estimate for this window: <lý do>`. Thẻ
    phân loại ghi "Signal rejected", còn dòng thời gian ghi
    "last estimate (not current)".
  - Biểu đồ xu hướng, trung bình và lịch sử vẫn giữ các ước lượng đã được chấp
    nhận, vì chúng vẫn đúng tại thời điểm đo.
  - Dòng trạng thái hiện SQI và tỷ lệ `n/N windows rejected` của phiên.
  - Khi export: thêm file `*_quality.csv` và ghi tỷ lệ loại vào log / hộp thoại.

**Kiểm chứng:** chạy `MainWindow` offscreen trên một `current_session.db` giả, theo
ba bước:

1. Cửa sổ được chấp nhận: hiện 121/79, SQI 0.91, không có banner.
2. Cửa sổ bị loại: hiện `-- --`, banner kèm lý do, "last estimate (not current)",
   "1/2 windows rejected".
3. Tín hiệu tốt trở lại: hiện 118/77, banner ẩn.

Ngoài ra:
- Export CSV đúng. Export từ phiên cũ `session_20260917_210649.db` vẫn chạy: `sqi`
  rỗng, `window_quality` bằng 0 dòng.
- `scripts/build.sh --test`: 9/9 pass.

**Tác động:** chỉ ảnh hưởng `bpmon_gui`. `patient_gui.py` chưa được cập nhật
(xem O12).

### 2026-10-03 · #12 · Model PPG-only vendored, GUI chỉ dùng PPG, merge `origin/main`

**Commit:** *(xem commit "Deploy the vendored PPG-only model and make the GUIs PPG-only" và commit merge `origin/main` ngay sau)*

**Lý do:** Board giờ chỉ có một tín hiệu PPG. Model mới từ repo huấn luyện cũng
chỉ dùng PPG. Nhánh `main` ở local chậm 19 commit so với `origin/main`. Bản
`origin/main` không build được: `sensor_sim.c` thiếu include sau lần sửa conflict
`ce5c2a3`. Ngoài ra `bp_worker.c` trên đó đòi reply 6 trường có SQI theo giao thức cũ.

**Thay đổi:**

- Model: `model_ai/bp_infer.py` (`BPEstimator`) và `model_ai/models/` được vendored
  nguyên khối. `bp_infer_service.py` chỉ làm phần chuyển đổi giao thức và bỏ qua
  nửa ECG. Mỗi lần suy luận dùng một khối 10 s riêng, không chồng nhau.
  Cửa sổ PPG xấu, hoặc phiên chưa hiệu chuẩn xong, nhận `ERR`, không nhận số.
- GUI (`bpmon_gui`, `patient_gui.py`, `tools/plot_data.py`):
  - Bỏ sóng ECG. CSV và `session_info` không còn cột ECG.
  - Nhịp tim tính từ đỉnh PPG. Nếu một khoảng giữa hai nhịp lệch quá 15% so với
    trung vị thì hiện `--`. Với nhiễu lọc thông dải: 0/300 cửa sổ ra số, so với
    59/300 ở ngưỡng 20%.
  - Đọc thông báo service in ra stderr. Khi PPG kém, hiệu chuẩn thất bại hoặc service
    không khởi động được: xoá SYS/DIA và hiện lý do trên banner. Khi đang hiệu chuẩn:
    chỉ ghi lên dòng trạng thái.
  - `_lowq` giờ nghĩa là cảnh báo của model (cuff ngoài phạm vi hoặc đã quá 240
    phút), không phải chất lượng tín hiệu. Đã sửa câu chữ cảnh báo cho đúng.
- Merge `origin/main`, ưu tiên bản mới nhất (local):
  - Mọi file conflict, và mọi file pipeline mà origin có sửa (C, GUI,
    `blood_pressure`, test): lấy bản local.
  - Các file origin chỉ thêm mới (báo cáo này, docs, `src/bpmon_ml/`, `models/`,
    scripts, `.agents/`, `bpmon_ctl.py`): giữ nguyên.
  - `.gitignore` của origin được giữ, thêm ngoại lệ cho `model_ai/example/*.csv`.
  - Không commit `data/raw/sessions/*.db` (dữ liệu đo).

**Kiểm chứng:**

- `scripts/build.sh --test` trên kết quả merge: 8/8 pass, gồm `test_bp_model` và
  `test_end_to_end`.
- Chạy GUI offscreen với `sensor_sim`, cuff 118/76: "Calibrating" → "anchor set" →
  121/73 ở giây thứ khoảng 50, BPM 72.
- Đưa giả thông báo "PPG kém", "đã phục hồi", "hiệu chuẩn thất bại" và một ước lượng
  `_lowq` vào GUI: hiển thị đúng từng trường hợp.
- `patient_gui.py`: export 9500 dòng, chỉ có cột `ppg`.
- Chưa chạy trên phần cứng thật.

**Tác động:** model, giao thức hiển thị và GUI đều đổi. Các tính năng trong O14 bị
bỏ. Code cũ trong O15 còn trong repo nhưng không chạy.

### 2026-10-05 · #13 · GUI giữ số đo cuối thay vì hiện "--"

**Commit:** chưa commit.

**Lý do:** người dùng yêu cầu khi đã có kết quả thì GUI chỉ hiện số, không hiện "--".
Trước đây (#11, #12), mỗi khi một cửa sổ bị từ chối vì PPG kém, SYS/DIA và đồng hồ bị
xoá về "--"/"---". Trong phiên đo thật 19:23 ngày 2026-10-05 có 4/26 cửa sổ như vậy,
nên số đo cứ nhấp nháy về "--".

**Thay đổi:**

- `bpmon_gui/app.py`:
  - Khi cửa sổ mới nhất không cho ra số (PPG kém, đang hiệu chuẩn, hiệu chuẩn thất
    bại), `_clear_latest_reading` giữ lại số hợp lệ gần nhất nhưng tô màu xám.
  - Dòng trạng thái ghi thêm "showing last valid reading from <giờ>". Nhãn trên cùng
    đổi thành "<giờ> — not current".
  - Ước lượng mới đến thì số trở lại màu đầy đủ.
  - BPM cũng giữ giá trị cuối, tô xám, khi không ước lượng được nhịp tim.
- `bpmon_gui/widgets.py`: `GaugeDial.set_reading(..., current=False)` vẽ số và cung
  màu mờ đi.
- "--" chỉ còn xuất hiện trước khi phiên có kết quả đầu tiên, vì lúc đó chưa có số nào.

**Vẫn giữ nguyên nguyên tắc của #11:** số cũ không được trông như số hiện tại. Nó
bị làm mờ, có ghi giờ và chữ "not current", và banner cảnh báo vẫn hiện.

**Kiểm chứng:** chạy GUI offscreen, nạp 3 ước lượng rồi đưa thông báo "low PPG quality":

- SYS/DIA giữ 122/78, màu xám, dòng trạng thái có giờ của số cuối.
- Có ước lượng mới thì số trở lại màu đỏ/xanh.

Chưa chạy lại trên phần cứng thật.

**Tác động:** chỉ thay đổi phần hiển thị của GUI. Pipeline, model và DB không đổi.

### 2026-10-05 · #14 · Bỏ tô xám số đo cũ (sửa lại #13)

**Commit:** chưa commit.

**Lý do:** người dùng không muốn GUI tô xám/làm mờ số đo.

**Thay đổi:**

- `bpmon_gui/widgets.py` trở về như trước #13: `GaugeDial` không còn chế độ mờ.
- `bpmon_gui/app.py`:
  - Bỏ hàm `set_reading_style`. SYS/DIA/BPM luôn hiện màu bình thường.
  - Vẫn giữ số hợp lệ gần nhất thay vì "--", như ở #13.
- Dấu hiệu duy nhất cho biết số đó không phải của cửa sổ hiện tại:
  - Dòng trạng thái: "showing last valid reading from <giờ>".
  - Nhãn trên cùng: "<giờ> — not current".
  - Banner cảnh báo.

**Kiểm chứng:** chạy GUI offscreen, đưa thông báo "low PPG quality". SYS/DIA giữ
122/78 với màu đỏ/xanh bình thường, dòng trạng thái có giờ của số cuối.

**Tác động:** số cũ trông giống hệt số mới. Người xem phải đọc dòng trạng thái mới biết
cửa sổ hiện tại bị loại. Đây là sự đánh đổi người dùng đã chọn.

### 2026-10-05 · #15 · Khôi phục `bp_infer_service.py`, bật được device offset

**Commit:** chưa commit.

**Lý do:**

- Lúc 19:42 bản `deploy/` mới (`VERSION.txt`: "bp_deploy 2026-10-05") được chép đè vào
  `model_ai/`. Bản này thêm `models/n130/device_offset.json` và tuỳ chọn
  `BPEstimator(..., device_offset=True)` / `--device-offset`.
- Thư mục `deploy/` không có `bp_infer_service.py`, nên khi chép đè cả thư mục thì file này
  bị xoá. Gateway sẽ không khởi động được model.
- Ngoài ra không có cách nào bật offset từ pipeline.

**Thay đổi:**

- Khôi phục `model_ai/bp_infer_service.py` từ `HEAD`.
- Không sửa code vendored: `bp_infer.py`, `models/`, `README.md` và `VERSION.txt` của
  `model_ai/` để nguyên như bản `deploy/` (kể cả kiểu xuống dòng CRLF của `bp_infer.py`).
- `bp_infer_service.py`:
  - Biến môi trường mới `BP_DEVICE_OFFSET`: rỗng hoặc `0` là tắt (mặc định), `1` là bật.
    Mọi giá trị khác là lỗi khởi động.
  - Nếu bật offset mà thư mục model không có `device_offset.json` thì báo lỗi khởi động.
    Ví dụ `models/full`, được chọn khi cuff SBP > 130.
  - Dòng khởi động trên stderr luôn ghi trạng thái, ví dụ:
    `model models/n130, device offset ON (P3 SBP -7.25; P4 DBP +2.66)` hoặc `... OFF`.
- `./blood_pressure`: thêm cờ `--device-offset`; launcher in ra "Device offset: ON/OFF".
- `bpmon_shared/core.py`: `build_environment` / `start_gateway` nhận thêm `device_offset`.
  Nếu để `None` thì giữ biến môi trường kế thừa, nên `patient_gui.py` không đổi hành vi.
- `bpmon_gui/app.py`:
  - Thêm ô "Apply device offset" ở trang Record. Ô được tick sẵn nếu khởi động với
    `BP_DEVICE_OFFSET=1`, và bị khoá khi đang đo.
  - Process log ghi "[gui] Device offset: ON/OFF".
- `README.md`: thêm dòng `BP_DEVICE_OFFSET` vào bảng biến môi trường.

**Kiểm chứng:**

- Chạy service với PPG tổng hợp:
  - Tắt offset, không cuff: SBP 118,0, DBP 63,8. Bật: SBP 110,7, DBP 63,8
    (P3: SBP −7,25).
  - Có cuff 118/78: tắt cho DBP 75,9, bật cho DBP 78,5 (P4: DBP +2,66). SBP không đổi.
  - `BP_DEVICE_OFFSET=yes` → lỗi khởi động. `BP_MODEL_DIR=models/full` + offset → lỗi
    khởi động.
- `scripts/build.sh --test`: 8/8 pass, gồm `test_bp_model` và `test_end_to_end`.
- GUI offscreen: ô tick đúng theo biến môi trường; `build_environment` đặt
  `BP_DEVICE_OFFSET` thành 0/1 tương ứng.
- Chưa chạy một phiên đo thật với offset bật.

**Tác động:**

- Mặc định tắt, nên nếu không bật thì kết quả giống trước.
- Khi bật, phiên có cuff có DBP cao hơn 2,66 mmHg; phiên không cuff có SBP thấp hơn
  7,25 mmHg.
- Offset mới fit trên 2 người, nên chỉ là ước lượng sơ bộ. Giới hạn chính xác không đổi:
  SBP MAE khoảng 9 mmHg khi có cuff, trong khi AAMI/ISO 81060-2 yêu cầu trong khoảng
  5 mmHg.
