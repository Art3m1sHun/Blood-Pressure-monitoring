# Báo cáo thay đổi dự án Blood-Pressure-monitoring

Báo cáo này ghi lại **mọi thay đổi** của dự án, từ lúc mở đến khi đóng dự án.
Mỗi lần có thay đổi thì thêm một mục mới vào **Nhật ký** (mới nhất ở cuối) và
cập nhật mục **Việc còn mở**. Không sửa hay xoá các mục cũ. Nếu một kết luận cũ
sai thì ghi bổ sung ở mục mới.

> **Giới hạn độ chính xác.** Từ 2026-12-23, code trong repo dùng mô hình ECG + PPG (`model_ai/`,
> bản 61). Với 1 lần đo cuff, SBP MAE là 9.0 mmHg trong 15 phút đầu và tăng dần đến 12.8 mmHg sau
> 2–4 giờ (cross-validation trên dữ liệu huấn luyện; chưa có số trên tập test). Trên chính cảm biến
> này, 47 người ngồi yên, 2–13 phút sau khi đo cuff: SBP MAE 8.2 mmHg, **kém hơn việc chỉ lặp lại số
> cuff (6.5 mmHg)**. Trước đó: 9.0 mmHg với model PPG-only (#12, TEST VitalDB, SBP ≤ 130), 9.64 mmHg
> (#8–#11) và 9.70 mmHg (trước 2026-09-24); các số này đo trên dữ liệu khác nhau nên không so trực
> tiếp được. AAMI/ISO 81060-2 yêu cầu ≤ 5 mmHg. Dự án chỉ dùng cho giáo dục/nghiên cứu, **không phải
> thiết bị đo huyết áp**.

## Thông tin chung

| Mục | Giá trị |
|---|---|
| Repo | `Blood-Pressure-monitoring`, nhánh `main` (từ 2026-12-24 gồm mọi nhánh khác), bản phát hành gần nhất `v1.0.0` (2026-12-24) |
| Repo huấn luyện | `../model_ai_bp` (nhánh `dev`) |
| Phần cứng | Raspberry Pi (aarch64), ADS1115, ECG + PPG (từ 2026-12-23 mô hình cần cả hai), 125 Hz, cửa sổ 10 s, mỗi lần gửi mô hình 22 s |
| Model đang deploy | Trong repo từ 2026-12-23: `model_ai/61_siamese_r_*` (ECG + PPG, xem `model_ai/README.md`), có trong tag `v1.0.0`. Service `bp-monitor` (`~/bp-deploy`) vẫn chạy model của #12 cho đến khi chạy `scripts/mode.sh release`. Từ #12: `model_ai/bp_infer.py` + `model_ai/models/{n130,full}` (PPG-only, encoder/head ONNX, vendored). `models/PPG-ECG-model` và `models/PPG-model` còn trong repo nhưng không được gateway dùng nữa (xem O15). |
| Kiểm thử | `scripts/build.sh --test` (CTest), `scripts/verify_training_parity.py` |

## Việc còn mở

| # | Việc | Ghi chú |
|---|---|---|
| O1 | ~~Quality gate để lọt cửa sổ nhiễu thuần~~ | **Đã xong ở #9** (`03ebbe5`). |
| O2 | Chưa có số đo cuff đi kèm tín hiệu | `bpmon_ml.evaluation` đã có sẵn, nhưng hệ thống chưa ghi số đo cuff cùng thời điểm với tín hiệu nên chưa đánh giá được độ chính xác trên thiết bị thật. **Đã có một phần:** 48 phiên ngồi yên có số cuff, thu từ 2026-12-06 bằng gói v4 (`~/Desktop/bp_pi_v4/data_train`); kết quả ở mục 2026-12-23. Còn thiếu phiên có huyết áp thay đổi thật (O25). |
| O3 | ~~Có model PPG-ECG mới (90 đặc trưng) chưa deploy~~ | **Đã deploy ở #8** (`814944b`). |
| O4 | Dữ liệu session trong lịch sử git | 8 file `sessions/*.db` (36 MB) đã ngừng track nhưng vẫn còn trong lịch sử. Muốn xoá hẳn cần `git filter-repo` và force-push. |
| O5 | Chưa có `scripts/train.py` / `evaluate.py` | Code huấn luyện nằm ở `model_ai_bp` và dùng đường dẫn Windows (`D:/UIT/...`). Cần quyết định có đưa về repo này không. |
| O6 | Domain shift giữa cảm biến và PulseDB | Biên độ và dạng sóng từ ADS1115 khác dữ liệu train (PulseDB đã chuẩn hoá). Chưa đo mức ảnh hưởng. |
| O7 | `refactor.sh` đã chạy xong | Có thể xoá khỏi repo. |
| O8 | Nhánh `dev` chưa push | Toàn bộ commit bên dưới mới chỉ có ở local. |
| O9 | Tín hiệu phần cứng thật chưa có nhịp tim nhận ra được | Theo gate mới (#9), cả 25/108 cửa sổ phần cứng từng "đạt" đều trông như nhiễu; phần còn lại vốn đã `_lowq`. Cần kiểm tra điện cực, kẹp PPG, nối đất và mạch ADS1115 (xem checklist điện cực trong `report.txt`) trước khi đánh giá thêm. **Cập nhật 2026-12-23:** với điện cực và kẹp PPG gắn đúng, 172/179 cửa sổ của 48 phiên thật đạt kiểm tra tín hiệu của mô hình mới. |
| O10 | Một cửa sổ PulseDB nhịp không đều bị gắn `_lowq` | 1/30 cửa sổ PulseDB (periodicity 0.37) bị gắn cờ. Chấp nhận được vì cờ chỉ cảnh báo, không chặn kết quả. Cần xem lại nếu dùng thiết bị cho người rối loạn nhịp. |
| O11 | **Từ #10 cửa sổ nhịp không đều bị chặn hẳn** | Cửa sổ PulseDB ở O10 giờ không còn ra số. Người rung nhĩ hoặc nhịp không đều có thể không nhận được kết quả nào. Nếu cần, có thể thêm kiểm tra riêng cho nhịp không đều (ví dụ template-matching) thay cho periodicity. |
| O12 | ~~`patient_gui.py` (GUI cũ) chưa biết cửa sổ bị loại~~ | **Đã xong ở #12**: GUI này đọc thông báo của service và xoá con số cũ khi cửa sổ bị từ chối. |
| O13 | Ngưỡng SQI chưa được kiểm chứng trên tín hiệu thô từ board | Dữ liệu phiên đã lưu là tín hiệu đã qua bộ lọc C. Cần ghi một phiên có điện cực tốt và một phiên cố ý tháo điện cực để xác nhận lại ngưỡng. Từ #12 ngưỡng là `SQI_TH` trong `model_ai/bp_infer.py`. Từ 2026-12-23 ngưỡng là `TH` trong `model_ai/sqi.py` và kiểm tra cả ECG. Trên 48 phiên có điện cực tốt, 172/179 cửa sổ ngay trước lần đo cuff đạt; còn thiếu phiên cố ý tháo điện cực. |
| O14 | Tính năng của #10–#11 và các commit cùng đợt bị bỏ khi merge (#12) | Gồm: bảng `window_quality` và cột `bp_estimate.sqi`, nhập nhân khẩu học, nút chuyển model, `--no-auto-start` / `--stop` của GUI, thư mục `data/raw/sessions/`. Các tính năng này gắn với giao thức và model cũ. Nếu cần thì làm lại trên model mới. |
| O15 | Code và model cũ còn trong repo nhưng không chạy | `src/bpmon_ml/`, `models/`, `scripts/verify_training_parity.py`, `tests/python/test_feature_parity.py`, `test_evaluation.py` (chưa đăng ký với CTest). `bpmon_ctl.py` import `bpmon_gui.core`, module không còn tồn tại, nên chạy sẽ lỗi. Cần quyết định xoá hay chuyển sang model mới. |
| O16 | Hiệu chuẩn cố định khi tự khởi động (#17) | Service `bp-monitor` (và `scripts/autostart.sh`) phát lại cùng một `--calib` ở mỗi lần bật máy, hiện là 118/76, và coi lúc khởi động là lúc đo cuff. Số đo cũ vì vậy bị coi như mới: cảnh báo 30 phút và giới hạn 240 phút của mô hình đều đếm từ lúc bật máy, và khoảng 90 % in ra hẹp hơn thực tế. Cần đổi sang số cuff mới trước mỗi phiên bằng `scripts/cuff.sh S/D` (từ 2026-12-24; trước đó phải cài lại service), hoặc thêm cách nhập cuff khi khởi động. |
| O17 | Mất điện giữa phiên thì dữ liệu dồn sang phiên sau | Chỉ khi bấm Stop and Export thì `current_session.db` mới được xuất ra `sessions/` rồi xoá. Nếu rút điện, lần boot sau gateway ghi tiếp vào file cũ, nên hai phiên bị trộn khi xuất. |
| O18 | Đóng cửa sổ bằng nút X vẫn lưu phiên | `closeEvent` hỏi "Stop without exporting and close?" nhưng gọi `controller.stop()`, tức là gửi SIGINT, nên gateway vẫn xuất phiên ra `sessions/` (chỉ không có CSV). Câu hỏi đó gây hiểu nhầm. Nút Quit Without Saving (#19) mới thật sự không lưu. |
| O19 | K = 1 chưa kiểm chứng trên cảm biến thật (#26) | Kết quả K = 1 ≈ K = 3 chỉ đo trên VitalDB (SQI chỉ loại 0.5% cửa sổ). Trên cảm biến đeo, một cửa sổ mốc nhiễu mà vẫn qua SQI sẽ lệch cả phiên. Cần vài phiên có số cuff thật để so K = 1 với K = 3 trước khi coi mặc định này là an toàn. Quay lại K = 3: sửa `K_ANCHOR` ở `model_ai/bp_infer.py` (và cập nhật lại test). Mô hình từ 2026-12-23 cũng chỉ dùng **một** cửa sổ mốc cho mỗi lần đo cuff nên rủi ro này vẫn còn; `K_ANCHOR` không còn. |
| O20 | `sensor_iio` (#27, #28) chưa chạy được trên phần cứng thật | Lúc viết, ADS1115 không hiện trên `i2cdetect -y 1` và overlay `ads1115` chưa bật trong `config.txt`, nên chỉ kiểm thử được với cây sysfs giả (từ #28 dựng theo mã nguồn driver rpi-6.18.y). Cần: nối ADC, thêm `dtoverlay=ads1115,cha_enable,cha_cfg=5`, `sudo scripts/iio_setup.sh`, rồi `./blood_pressure --iio` và xem dòng "IIO sampling: ... worst interval error" khi thoát. Chế độ này chỉ có PPG; cột ECG là 0. Từ 2026-12-23 chế độ này chỉ ghi tín hiệu, không ra SBP/DBP, vì mô hình cần cả ECG. |
| O21 | Chưa dùng ngắt ALERT/RDY của ADS1115 | Driver mainline `ti-ads1015` không dùng RDY làm trigger dữ liệu, và board không nối chân này. Muốn lấy mẫu theo ngắt của ADC cần nối ALERT/RDY vào GPIO và viết driver riêng (hoặc patch), không phải cấu hình. |
| O22 | GUI không còn thu thập thông tin bệnh nhân (#31) | `patient_gui.py` là GUI duy nhất có form tên, tuổi, giới tính, cân nặng, chiều cao (ghi vào CSV export). `docs/literature_review.md` đề xuất dùng tuổi/giới/BMI làm đặc trưng. Nếu cần, thêm form vào `bpmon_gui`, hoặc lấy lại file cũ bằng `git show HEAD~:patient_gui.py` (trước commit xoá). |
| O23 | Độ trễ PPG 0.448 s của mô hình mới dựa trên 4 bản ghi ngắn | `model_ai/device.json`. Nếu độ trễ thật lệch 96 / 192 ms thì SBP MAE tăng khoảng 0.13 / 0.49 mmHg (số của gói mô hình). Cần đo lại khi có thêm bản ghi sạch, và mỗi khi đổi thứ tự hoặc thời gian đọc ECG → PPG trong `read_sensor.c`. |
| O24 | Khởi động dưới 10 s chưa đạt, chưa có số đo chính xác | Lần khởi động thử lúc 23:52 ngày 2026-12-23 chạy được nhưng `revert` đã xoá số đo; suy từ giờ ghi file thì khoảng 13–15 s từ lúc cấp điện. Từ 2026-12-24 script có thêm tham số kernel và `gpu_mem=16`, và giữ số đo. Cần chạy `apply`, `sudo reboot '0 tryboot'`, `confirm`, rồi đọc `/var/lib/boot_speed/` (`boots.txt`, `kernel_steps.txt`, `systemd.log`) để biết bước nào còn chậm. Phiên của lần thử đó có một khoảng 8 s không có mẫu, chưa rõ nguyên nhân: xem lại ở lần thử tới. |
| O25 | Mô hình không hơn việc lặp lại số cuff khi ngồi yên | 47 người, 92 lần đo: SBP MAE 8.2 so với 6.5 mmHg, tương quan giữa thay đổi đoán và thay đổi thật chỉ 0.12. Mô hình PPG-only cũ cũng vậy (7.7 mmHg). Cần các phiên có huyết áp thay đổi thật (đứng dậy, vận động, nhiều giờ) để biết mô hình có ích ở đâu, trước khi tin vào con số hiển thị. |
| O26 | Đường ESP32 → serial → Pi (#33) chưa chạy trên phần cứng thật, và không ra SBP/DBP | Mới kiểm thử với cổng serial giả; sketch Arduino chưa được biên dịch. Cần: nạp `firmware/esp32_ppg`, nối ADS1115 vào ESP32, chạy `./blood_pressure --serial /dev/ttyUSB0`, xem dòng `serial_bridge: ...` (số GAP, khung hỏng) và so biên độ PPG với `bin/sensor`. Từ 2026-12-24 chế độ này chỉ ghi tín hiệu: nó gửi hai tín hiệu PPG, còn mô hình cần ECG thật. Muốn có SBP/DBP qua ESP32 thì phải nối ECG vào AIN0, đo lại độ trễ PPG (`model_ai/device.json`, O23), rồi mới bỏ `BP_NO_ECG`. Khi mở cổng USB, ESP32 thường tự reset (DTR); cầu nối xử lý bằng `#BOOT`. |
| O27 | Image Yocto (`meta-blood-pressure/`) chưa build trọn vẹn và chưa chạy trên Pi thật | Mới kiểm bằng `bitbake -n`, tải/giải nén và chạy giả lập (mục 2026-12-24). Cần: build trên máy có mạng đầy đủ, ghi thẻ, rồi kiểm Wi-Fi, SSH, I2C, OLED, `bp-cuff`, và số GAP trong `gateway.log`. Độ trễ PPG 0.448 s được đo trên Raspberry Pi OS (xem O23); nên đo lại trên kernel của image này. |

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

### 2026-10-07 · #16 · Biến môi trường `BP_THREADS` cho onnxruntime

**Lý do:**

- Người dùng hỏi lượng tử hoá INT8 có làm tăng MAE/SD không, và có cách nào tăng tốc
  không. Đo trên Pi 5 (4 lõi), model `n130` và `full`, 48 cửa sổ đạt SQI (30 PulseDB +
  18 khối của `model_ai/example/sample_ppg.csv`). Chỉ so INT8 với FP32 (σq), không so với
  cuff. Script và model INT8 nằm ở scratchpad, không đưa vào repo:
  - INT8 động (chỉ trọng số): SD chênh lệch SBP/DBP khoảng 0,3–1,5 mmHg, lệch trung bình
    ≤ 0,3 mmHg với `n130` (tới −1,7 SBP ở P3 với `full`). Nhưng encoder **chậm hơn**:
    107 ms so với 35 ms của FP32.
  - INT8 tĩnh (Conv/MatMul, cả activation): 21 ms, nhưng SD chênh lệch tới 2,8 (`n130`)
    và 4,2 mmHg (`full`), lệch hệ thống 1–3,7 mmHg, max tới 14 mmHg. Không dùng.
  - Kết luận: không lượng tử hoá. Với SD SBP khoảng 8 mmHg, σq 1,5 chỉ đưa SD lên khoảng
    8,14, nhưng cũng không đem lại lợi ích về tốc độ.
- Thời gian mỗi khối 10 s là 39 ms (lọc + SQI 2,9 ms, encoder 35 ms, head 0,16 ms), tức
  khoảng 0,4% một lõi. Cách tăng tốc duy nhất không đổi kết quả là thêm luồng: encoder
  còn khoảng 23 ms với 2 luồng. 4 luồng dao động 19–31 ms vì tranh lõi.

**Thay đổi:**

- `model_ai/bp_infer_service.py`: biến môi trường `BP_THREADS` (mặc định 1), truyền vào
  tham số `threads` sẵn có của `BPEstimator`. Không sửa code vendored. Giá trị không phải
  số nguyên dương là lỗi khởi động. Dòng khởi động trên stderr thêm `threads N`.
- `tests/python/test_bp_model.py`: thêm `test_threads_option` (parse, giá trị sai báo lỗi,
  1 và 2 luồng cho cùng kết quả).
- `README.md`: thêm dòng `BP_THREADS` vào bảng biến môi trường.

**Kiểm chứng:**

- `python tests/python/test_bp_model.py`: PASS 68 checks.
- `scripts/build.sh --test`: 8/8 pass.
- `BP_THREADS=2` → `bp_infer_service: model models/n130, device offset OFF, threads 2`;
  `BP_THREADS=x` → `ERR startup: BP_THREADS must be a positive integer, got 'x'`.

**Tác động:**

- Mặc định 1 luồng nên hành vi không đổi. Muốn nhanh hơn thì chạy
  `BP_THREADS=2 ./blood_pressure ...`.
- Không ảnh hưởng độ chính xác. Giới hạn vẫn như cũ: SBP MAE khoảng 9 mmHg khi có cuff,
  AAMI/ISO 81060-2 yêu cầu trong khoảng 5 mmHg.

### 2026-10-07 · #17 · Tự khởi động GUI và tự bắt đầu ghi khi boot

**Lý do:** Người dùng muốn khi bật Pi thì tự chạy bản Release với `--fullscreen --calib 118/78`
và tự ghi dữ liệu, không cần bấm.

**Thay đổi:**

- `bpmon_gui/app.py`: cờ `--autostart` gọi `start_acquisition()` ngay khi vòng sự kiện
  chạy, giống như bấm Start Acquisition. Lỗi nhập liệu vẫn hiện ở trang Record như cũ.
- `bp_gui.py`: cập nhật docstring.
- `blood_pressure`: thêm cờ `--autostart`, chuyển tiếp cho GUI.
- `scripts/autostart.sh` (mới):
  - `install <cờ>`: ghi `~/.config/autostart/bp-monitor.desktop`. Desktop Raspberry Pi
    (auto-login, labwc + `lxsession-xdg-autostart`) chạy file này khi đăng nhập.
  - `remove`: xoá file đó.
  - `run <cờ>`: nếu `build/` không phải Release, hoặc thiếu binary, thì chạy
    `scripts/build.sh --release`; sau đó `exec ./blood_pressure <cờ>`. Log ghi vào
    `~/.cache/bp-monitor/autostart.log`.
  - Từ chối tham số có khoảng trắng, dấu nháy, `$`, `%`... để dòng `Exec=` không bị hiểu sai.
- `README.md`: thêm mục "Starting at boot", ghi rõ hai rủi ro O16 và O17.
- Đã cài trên máy này:
  `scripts/autostart.sh install --fullscreen --calib 118/78 --autostart`.

**Kiểm chứng:**

- GUI offscreen với `--calib 118/78 --fullscreen --autostart`, sensor giả lập: gateway tự
  khởi động, log ghi "Cuff reference: SBP 118 / DBP 78", sensor kết nối, service vào
  giai đoạn hiệu chuẩn. Không còn process sót lại sau khi dừng. File phiên test đã xoá.
- `install` / `remove` / `run` với HOME tạm: file `.desktop` đúng, tham số chứa
  `"; rm"` bị từ chối, `run` ghi log.
- Bản build hiện tại là Release.
- **Chưa thử khởi động lại Pi thật.**

**Tác động:**

- Chỉ chạy khi đã `install`. `./blood_pressure` không có `--autostart` thì giữ nguyên hành vi.
- Xem O16: số cuff cố định ở mỗi lần boot có thể cho ra số "đã hiệu chuẩn" sai mà không
  có cảnh báo, đúng kiểu lỗi mà dự án đã gặp nhiều lần. Giới hạn chính xác không đổi:
  SBP MAE khoảng 9 mmHg khi có cuff, AAMI/ISO 81060-2 yêu cầu trong khoảng 5 mmHg.

### 2026-10-07 · #18 · Nút "Stop and Discard" ở trang Record

**Lý do:** Người dùng muốn dừng hẳn việc thu mà không lưu dữ liệu.

**Thay đổi:**

- `bpmon_gui/app.py`:
  - Thêm nút **Stop and Discard** cạnh Stop and Export. Nút chỉ bật khi đang thu.
  - Khi bấm, GUI hỏi xác nhận (mặc định "No") rồi dừng gateway và sensor như Stop and
    Export, sau đó xoá dữ liệu của phiên. Process log ghi từng file đã xoá. GUI trở về
    trạng thái Idle; cửa sổ không đóng.
  - Nút Start Acquisition nằm một hàng riêng, hai nút Stop ở hàng dưới. Để ba nút cùng một
    hàng thì chữ bị cắt.
- `bpmon_shared/core.py`: hàm `discard_session_files(exclude)`. Hàm xoá các
  `sessions/session_*.db` mới sinh ra trong phiên (gateway tự xuất khi nhận SIGINT) và
  `current_session.db` nếu còn, kèm file `-wal`/`-shm`. Các phiên có từ trước khi bấm
  Start không bị đụng tới.
- `README.md`: cập nhật mô tả trang Record và mục "Starting at boot".

**Kiểm chứng:** Chạy GUI offscreen với sensor giả lập, `--autostart`, sau 15 s bấm
Stop and Discard (xác nhận Yes):

- Gateway dừng, file phiên vừa xuất bị xoá, không còn `current_session.db`.
- Danh sách `sessions/` giống hệt trước khi chạy.
- Nút Start bật lại. Không còn process gateway/sensor.
- Đã xem ảnh chụp trang Record: chữ trên các nút không bị cắt.

**Tác động:**

- Không đổi hành vi của Stop and Export.
- Discard xoá cả dữ liệu sót trong `current_session.db` từ một lần mất điện trước đó
  (O17), vì dữ liệu đó nằm chung file với phiên hiện tại.

### 2026-10-07 · #19 · Nút "Quit Without Saving"

**Lý do:** Người dùng cần một nút thoát hẳn chương trình mà không lưu dữ liệu. Khi chạy
`--fullscreen` thì cửa sổ không có thanh tiêu đề để đóng.

**Thay đổi:**

- `bpmon_gui/app.py`:
  - Thêm nút **Quit Without Saving** ở trang Record, dưới hai nút Stop. Nút luôn bật.
  - Khi bấm, GUI hỏi xác nhận (mặc định "No"). Nếu đang thu thì dừng và xoá dữ liệu phiên
    giống Stop and Discard, rồi đóng chương trình. Nếu đang ở trạng thái Idle thì chỉ đóng,
    không xoá gì.
  - Nếu không xoá được file thì báo lỗi và không đóng, để người dùng biết dữ liệu còn
    sót lại.
  - Phần dừng + xoá được tách thành `_discard_running_session()`, dùng chung cho cả
    Stop and Discard và nút mới.
- `README.md`: cập nhật mô tả trang Record.
- Ghi O18: nút X của cửa sổ vẫn lưu phiên dù câu hỏi nói là không. Lỗi này có từ trước,
  chưa sửa.

**Kiểm chứng:** Chạy GUI offscreen với sensor giả lập, `--autostart`, sau 15 s bấm Quit
Without Saving (xác nhận Yes):

- Cửa sổ đóng, ứng dụng thoát với mã 0.
- File phiên vừa xuất bị xoá, không còn `current_session.db`, `sessions/` giống hệt trước.
- Không còn process gateway.
- Đã xem ảnh chụp trang Record: chữ trên các nút không bị cắt.

### 2026-10-07 · #20 · Ra số đo mỗi 5 s thay vì 10 s

**Lý do:**

- Người dùng thấy SBP/DBP ra quá chậm.
- Đo trên sensor giả lập với cuff: bấm Start → số đầu tiên sau 40 s → sau đó 10 s một số.
  Bản thân bước suy luận chỉ mất khoảng 39 ms.
- Phần chờ là do cấu trúc: cần 3 cửa sổ sạch 10 s để làm mốc hiệu chuẩn, cộng thêm một
  cửa sổ 10 s cho mỗi số đo.
- Người dùng chọn cách giữ nguyên cách hiệu chuẩn, chỉ cho cửa sổ trượt chồng lấn để ra
  số mỗi 5 s.

**Thay đổi:**

- `include/bpmon/config.h`: `BP_INFER_STRIDE` = `BP_WINDOW_SAMPLES / 2` (625 mẫu).
  Gateway gửi 10 s tín hiệu gần nhất mỗi 5 s.
- `model_ai/bp_infer_service.py`:
  - Khi đang hiệu chuẩn, cửa sổ nào chồng lên cửa sổ sạch trước đó thì bị bỏ qua (trả
    `ERR calibrating`). So sánh theo thời điểm cửa sổ đến, cho phép lệch 0,5 s.
  - Nhờ vậy mốc vẫn là 3 khối 10 s riêng biệt (30 s tín hiệu khác nhau), giống lúc train.
  - Cửa sổ bị SQI loại thì không chặn cửa sổ tiếp theo.
  - Code vendored (`bp_infer.py`) không sửa.
- `bpmon_gui/app.py`: `AVERAGE_WINDOW` 7 → 14 và `TREND_WINDOW` 14 → 28, để giữ cùng
  khoảng thời gian như trước (70 s và 140 s).
- `patient_gui.py`: chữ "updated every 10 s" → "every 5 s".
- `blood_pressure`: sửa thông báo lúc chạy. Thông báo cũ "~10 s" sai khi có cuff.
- `README.md`, `CLAUDE.md`, chú thích trong `tests/integration/test_end_to_end.sh`: cập nhật
  mô tả, không còn ghi "không chồng lấn, mỗi 10 s".
- `tests/python/test_bp_model.py`: thêm `test_overlapping_windows_during_calibration`.
  - Mốc gồm 3 cửa sổ không chồng lấn; không ra số trước 40 s; có số ở 40, 45, 50, 55 s.
  - Cửa sổ sạch ngay sau một cửa sổ bị loại vẫn được tính vào mốc.
  - Khi tắt logic bỏ qua, test này báo 3 lỗi, nên test thật sự kiểm tra được thay đổi.

**Kiểm chứng:**

- `python tests/python/test_bp_model.py`: PASS 81 checks.
- `scripts/build.sh --test`: 8/8 pass, gồm `test_end_to_end`.
- Chạy `./blood_pressure --no-gui --sim --calib 118/78`: mốc đặt lúc 30 s, số đầu tiên lúc
  40 s, sau đó đúng mỗi 5 s (121,1/74,4–74,8). File phiên test đã xoá.

**Tác động:**

- Số đầu tiên vẫn đến sau khoảng 40 s khi có cuff, hoặc 10 s khi không có cuff. Sau đó số
  ra gấp đôi.
- Hai số liền nhau dùng chung 5 s tín hiệu nên tương quan mạnh. Độ chính xác không tăng.
- Số dòng `bp_estimate` trong mỗi phiên tăng gấp đôi. Phiên cũ (mỗi 10 s) và phiên mới
  (mỗi 5 s) có mật độ khác nhau khi so sánh.
- Các số MAE trong `model_ai/README.md` được đo trên khối không chồng lấn. Cửa sổ chồng lấn
  không làm sai số của từng số đo thay đổi, nhưng chưa có kiểm chứng riêng.
- Giới hạn chính xác không đổi: SBP MAE khoảng 9 mmHg khi có cuff, AAMI/ISO 81060-2 yêu
  cầu trong khoảng 5 mmHg.

### 2026-10-07 · #21 · Hoàn tác #20, quay lại mỗi 10 s

**Lý do:** Người dùng yêu cầu bỏ thay đổi ra số mỗi 5 s và giữ như cũ.

**Thay đổi:** Hoàn tác toàn bộ #20, chưa từng commit:

- `BP_INFER_STRIDE` trở lại `BP_WINDOW_SAMPLES`.
- Bỏ logic bỏ qua cửa sổ chồng lấn trong `bp_infer_service.py`.
- GUI trở lại `AVERAGE_WINDOW` 7 và `TREND_WINDOW` 14.
- `patient_gui.py`, `blood_pressure`, `README.md`, `CLAUDE.md`,
  `tests/integration/test_end_to_end.sh` trở lại như trước #20.
- Bỏ `test_overlapping_windows_during_calibration`.

Các thay đổi #16–#19 giữ nguyên.

**Kiểm chứng:**

- `config.h`, `CLAUDE.md`, `patient_gui.py` và `test_end_to_end.sh` không còn khác `HEAD`.
- Phần khác `HEAD` còn lại của `bp_infer_service.py` chỉ là `BP_THREADS` (#16).
- `scripts/build.sh --test`: 8/8 pass.

**Tác động:** Hệ thống ra số như trước #20: số đầu tiên sau khoảng 40 s khi có cuff, sau
đó mỗi 10 s.

### 2026-10-07 · #22 · GUI không hiện nhịp tim với PPG từ board thật

**Lý do:**

- Người dùng báo ô BPM/Pulse không có số. Tôi đọc `current_session.db` (chế độ chỉ đọc)
  khi GUI đang chạy với sensor thật: **0/48** cửa sổ 8 s ra nhịp tim, trong khi model vẫn
  cho số đo bình thường (119,9/77,4 và 119,6/76,9, đã hiệu chuẩn).
- Nguyên nhân: mỗi nhịp PPG của board có một gò rộng đi lên chậm, rồi tới đỉnh nhọn khoảng
  0,3 s sau. Gò này vượt ngưỡng 60% biên độ. Bộ dò cũ (ngưỡng + thời gian trơ 0,3 s) đếm
  nó thành một nhịp riêng, nên các khoảng cách nhịp lẫn 0,3 s với 0,85 s, không qua phép
  kiểm tra "mọi khoảng cách trong ±15% trung vị", và GUI không bao giờ hiện số.
- Lỗi chỉ xảy ra dưới khoảng 70 bpm. Nhịp nhanh hơn thì khoảng cách gò–đỉnh nhỏ hơn
  0,3 s và bị thời gian trơ che đi. Sensor giả lập không có gò này nên không tái hiện được.

**Thay đổi:**

- `bpmon_shared/core.py`:
  - `estimate_pulse_rate` chọn đỉnh theo **độ nổi (prominence)**: đỉnh phải nổi lên ít nhất
    50% biên độ 5–95% so với đáy hai bên. Hai đỉnh gần hơn 0,3 s thì giữ đỉnh cao hơn.
    Gò rộng nằm trên sườn lên của nhịp nên độ nổi nhỏ và bị loại.
  - Viết bằng Python thuần (`_prominent_peaks`), cùng định nghĩa với
    `scipy.signal.find_peaks`. GUI không cần thêm thư viện.
  - Giữ nguyên các điều kiện từ chối: ít nhất 4 nhịp, mọi khoảng cách trong ±15%, nhịp
    40–180 bpm.
- `tests/python/test_pulse_rate.py` (mới, đăng ký CTest với nhãn `unit`):
  - Dùng một nhịp thật của board (22 điểm) kéo giãn thành 50–110 bpm, cộng thêm xung sạch
    45–170 bpm.
  - Tín hiệu phẳng, tín hiệu dưới 3 s và 200 cửa sổ nhiễu đều không được ra số.
  - Với bộ dò cũ, test báo lỗi ở 50, 60 và 69 bpm.
- `README.md`: sửa đoạn nhịp tim. Đoạn cũ ghi sai là tính từ ECG với khoảng 40–200 bpm.

**Kiểm chứng:**

- Peak list giống `scipy.signal.find_peaks` ở cả 260/260 cửa sổ.
- Số cửa sổ ra nhịp tim:
  - PPG thật đang chạy: 0/48 → 40/48 (59–74 bpm, trung vị 68). Khoảng cách nhịp đo tay
    0,82–0,94 s, tức khoảng 64–73 bpm.
  - `model_ai/example/sample_ppg.csv`: 120/162 → 137/162.
  - Sensor giả lập: 50/50, không đổi.
- Nhiễu đã qua bộ lọc 0,5–8 Hz: 0/312 cửa sổ ra số.
- Mỗi lần tính mất khoảng 1,3 ms.
- `test_pulse_rate` và `test_bp_model` đều pass qua CTest. Chưa chạy lại toàn bộ
  `scripts/build.sh --test`, vì gateway đang chạy dùng `bin/`.

**Tác động:**

- Cần khởi động lại GUI để dùng code mới.
- Nhịp tim chỉ để tham khảo và không đi vào model.

### 2026-10-07 · #23 · SYS, DIA và BPM hiện cùng lúc

**Lý do:** Người dùng muốn 3 chỉ số hiện cùng một lúc.

Trước đây:

- BPM cập nhật liên tục mỗi lần GUI đọc mẫu PPG, nên đã có số ngay từ vài giây đầu.
- SYS/DIA phải chờ model, khoảng 40 s khi có cuff, sau đó mỗi 10 s.

**Thay đổi** (`bpmon_gui/app.py`):

- Nhịp tim mới nhất đáng tin được lưu vào `self.pulse_rate`, nhưng không ghi thẳng vào ô
  BPM nữa.
- Khi có số đo BP mới, nhịp tim lúc đó được gắn với số đo ấy (`self.estimate_bpm`). Ô BPM,
  SYS và DIA đổi cùng lúc trong `_refresh_estimate_views`.
- Ô "Pulse" trong khung trung bình là trung bình nhịp tim của 7 số đo gần nhất, giống
  cách tính Systolic/Diastolic.
- Nhãn nhịp tim ở góc khung sóng PPG vẫn cập nhật liên tục, vì nó mô tả sóng đang chạy.
- Nếu lúc có số đo mà chưa từng có nhịp tim đáng tin, ô BPM giữ nguyên. Không bịa số.
- `README.md`: ghi lại cách hiển thị này.

**Kiểm chứng:** Chạy GUI offscreen với sensor giả lập, cuff 118/78:

- Lúc 20 s và 30 s (đang hiệu chuẩn): SYS, DIA, BPM và Pulse đều `--`, khung sóng ghi
  72 bpm.
- Lúc 46 s (số đo đầu tiên): SYS 121, DIA 75, BPM 72, Pulse 72.
- `sessions/` không đổi, không còn process sót lại.

**Tác động:**

- BPM có số muộn hơn (cùng lúc với số đo BP đầu tiên) và đổi mỗi 10 s thay vì liên tục.
- Không ảnh hưởng model hay dữ liệu lưu.

### 2026-10-07 · #24 · GUI vừa màn hình 7 inch 1024×600

**Lý do:** Người dùng muốn tối ưu hiển thị cho màn 7 inch 1024×600. Chụp GUI ở 1024×600
và 1024×768 với sensor giả lập thì thấy:

- Cột trái của Dashboard phải cuộn. Ở 600 px, ô Pulse bị cắt; ở 768 px, khung Ranges bị
  cắt.
- Kích thước tối thiểu của cửa sổ là 1000×680, cao hơn màn hình.
- Nhãn "Live"/"Elevated" có một khung chữ nhật thừa bên trong.
- Process log lẫn cảnh báo GPU của onnxruntime, mã màu ANSI và dòng trống.

**Thay đổi:**

- `bpmon_gui/widgets.py`:
  - `StatPill(compact=True)`: nhãn và số trên cùng một dòng.
  - `Badge` dùng selector `QFrame#badge`. `QLabel` cũng là `QFrame`, nên rule `QFrame` cũ
    vẽ thêm khung quanh chữ.
- `bpmon_gui/app.py`:
  - Dashboard: ba ô trung bình dùng dạng gọn. Bảng Ranges chuyển sang đầu trang History,
    mỗi mục gồm tên ở trên, khoảng giá trị ở dưới, để 5 mục vừa một hàng.
  - Kích thước tối thiểu 1000×680 → 1000×580.
  - Trang Record: rút gọn chú thích cuff, giữ nguyên ý (một lần đo cuff ngay trước Start;
    để trống thì chỉ là trung bình dân số, không phải số đo của bệnh nhân). Giảm lề khung
    form, rút gọn nhãn "Apply device offset (fitted on 2 people only)".
  - `clean_log_line()`: bỏ mã ANSI, dòng trống, dòng chỉ có tiền tố `[gateway]`, và cảnh
    báo "GPU device discovery failed".
    - Chỉ lọc phần hiển thị trong log. `parse_model_notice` vẫn nhận dòng gốc.
- `README.md`: cập nhật bảng các trang và ghi chú màn hình.

**Kiểm chứng:**

- Chụp cả 3 trang ở 1024×600 và 1024×768, có số đo thật từ sensor giả lập.
  - Không trang nào phải cuộn hay bị cắt chữ.
  - Cửa sổ giữ đúng 1024 px; kích thước tối thiểu theo nội dung là 805×566.
  - Trước khi sửa hàng Ranges, cửa sổ bị đẩy ra 1060 px.
- `clean_log_line`: dòng cảnh báo GPU và `[gateway] ` rỗng bị bỏ; dòng thường giữ nguyên.
- `sessions/` không đổi sau các lần chạy thử.

**Tác động:**

- Chỉ thay đổi giao diện.
- Màn hình vẫn đang xuất 1024×768. Đặt về 1024×600 (độ phân giải gốc của màn) là việc
  riêng, chưa làm.

### 2026-10-11 · #25 · Cập nhật CLAUDE.md

**Thay đổi:**

- Bỏ ghi chú đã lỗi thời về `.claude/settings.local.json` (`Bash(make *)`) và về việc
  `patient_gui.py` cần `sensor_app`/`make`.
- Thêm: `./blood_pressure` mở GUI PyQt5 theo mặc định (`--no-gui` để chạy terminal),
  `bpmon_ctl.py`, `bpmon_shared/core.py`.
- Thêm quy tắc ghi nhật ký vào `docs/bao_cao_thay_doi.md` và quy tắc GUI (không làm mờ số
  huyết áp cuối).
- Ghi tên macro thật `BP_FS_HZ` / `BP_WINDOW_SAMPLES` trong `config.h`.

**Tác động:**

- Chỉ sửa tài liệu, không đổi mã.

### 2026-10-11 · #26 · Deploy bản `bp_deploy` mới: `K_ANCHOR` 3 → 1

**Lý do:** Đánh giá offline trên TEST VitalDB cho thấy K = 1 không kém K = 3 (ΔMAE SBP −0.49 mmHg, CI95 [−1.18, +0.09]; `reports/K_ANCHOR_REPORT.md` ở repo train). Thời gian hiệu chuẩn giảm từ 30 s xuống 10 s.

**Thay đổi:**

- `model_ai/` được cập nhật từ repo train: `bp_infer.py` (`K_ANCHOR = 1`), `README.md`, `VERSION.txt` (`bp_deploy 2026-10-11`), `example/sample_out.csv`. Trọng số ONNX và `conformal.json` **không đổi** (md5 trùng bản cũ).
- Số đầu tiên của phiên có cuff giờ ra ở khối thứ 2 (~20 s) thay vì khối thứ 4 (~40 s).
- `tests/python/test_bp_model.py`: test mốc dùng `bp_infer.K_ANCHOR` thay vì số 3 cố định.
- Chữ "3 clean windows / ~40 s" được sửa trong `bpmon_gui/app.py`, `bp_infer_service.py` (docstring), `CLAUDE.md`, `README.md`, comment của `test_end_to_end.sh`.

**Kiểm tra:** `bp_infer_service.py --selftest` chạy được; `test_bp_model.py` 66 check đạt; `scripts/build.sh --test` 9/9 đạt (gồm test end-to-end 20.7 s). Lần chạy đầu của `test_bp_model.py` có 2 check lỗi do còn giả định 3 khối; đã sửa ở trên.

**Tác động:**

- Độ chính xác với một lần hiệu chuẩn cuff vẫn là SBP MAE 9.0 mmHg (chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); đây không phải thiết bị đo huyết áp.
- Rủi ro mới: chỉ 1 cửa sổ mốc, nếu nhiễu mà vẫn qua SQI thì cả phiên lệch mà không có cảnh báo. Xem O19. Chưa thêm hậu tố trạng thái (như `calibrated_fast`) vào `status`; chờ bạn quyết định.

### 2026-10-15 · #27 · Đọc ADS1115 qua IIO subsystem của kernel (`bin/sensor_iio`)

**Lý do:** `bin/sensor` đọc I2C từ user space và ngủ đến mốc 8 ms; khi hệ thống bận, thread bị trễ thì thời điểm lấy mẫu trễ theo. Chuyển phần lấy mẫu xuống kernel để đồng hồ lấy mẫu không phụ thuộc lịch của process. Lọc, SQLite và gửi mạng giữ ở user space.

**Điều chỉnh so với ý định ban đầu (ngắt "dữ liệu mới"):** driver mainline `ti-ads1015` (hỗ trợ ADS1115) **không** dùng chân ALERT/RDY làm trigger dữ liệu; nó chỉ chạy ở chế độ triggered-buffer với trigger ngoài, và `docs/gpio_calib_filter_review.md` ghi board này không nối ALERT/RDY (comparator tắt). Vì vậy đồng hồ lấy mẫu là trigger `iio-trig-hrtimer` 125 Hz chạy trong kernel, không phải ngắt từ ADC. Mỗi bản ghi mang timestamp lấy lúc trigger nổ (trước khi đọc I2C). Muốn lấy mẫu theo ngắt của ADC: xem O21.

**Thay đổi:**

- `src/sensor/read_sensor_iio.c` → `bin/sensor_iio`: tìm thiết bị IIO `ads1115`, trigger `bpmon-hrtimer`, bật 2 kênh + timestamp, kiểm tra kiểu dữ liệu `le:s16/16>>0` / `le:s64/64>>0` (khác thì từ chối, không đoán), đặt `sampling_frequency` = `BP_FS_HZ`, buffer kernel 256 bản ghi (~2 s), đọc `/dev/iio:deviceN` bằng `poll()`. Giao thức TCP tới gateway giữ nguyên (`"<ecg> <ppg>\n"`, `GAP`).
- Phát hiện mất mẫu bằng **timestamp của kernel** (`include/bpmon/iio_scan.h`, `src/sensor/iio_scan.c`): khoảng cách ≥ 1.5 chu kỳ → gửi một `GAP` trước mẫu kế tiếp, giữ đúng hợp đồng "gap sentinel". Thêm phát hiện mới so với `bin/sensor`: buffer kernel tràn cũng thành `GAP` chứ không mất im lặng. Không có dữ liệu 3 s → thoát lỗi (tương đương "10 lỗi I2C liên tiếp" của `bin/sensor`).
- `scripts/iio_setup.sh` (chạy bằng `sudo`, mỗi lần boot): nạp module, tạo trigger qua configfs, cấp quyền ghi các thuộc tính sysfs cần thiết cho nhóm `i2c` để sensor chạy không cần root.
- `./blood_pressure --iio` (đặt `BP_SENSOR=iio`; `bpmon_shared/core.py` chọn `bin/sensor_iio`, áp dụng cho cả GUI lẫn `--no-gui`).
- Giữ nguyên `bin/sensor`. Hai đường loại trừ nhau: khi driver kernel đã gắn vào chip (overlay `ads1115`), `/dev/i2c` không mở được ADC nữa.
- Kênh mặc định `in_voltage4` (AIN0-GND, ECG) và `in_voltage5` (AIN1-GND, PPG), gain ±4.096 V, 860 SPS, giống `bin/sensor`; đổi bằng `BP_IIO_ECG_CH` / `BP_IIO_PPG_CH`.
- Test: `tests/c/test_iio_scan.c` (6 nhóm: liên tục, jitter, mất 1 mẫu, tạm dừng dài, timestamp không tăng, giải mã bản ghi); `tests/integration/test_sensor_iio.py` chạy `sensor_iio` trên cây sysfs giả + luồng bản ghi có khoảng trống cố ý, kiểm tra số dòng, đúng 1 `GAP` đúng vị trí, hệ số scale, các thuộc tính đã cấu hình, buffer được tắt khi thoát, và từ chối kiểu dữ liệu lạ.

**Kiểm tra:** `scripts/build.sh --test` 11/11 đạt (gồm 2 test mới). **Chưa chạy trên phần cứng thật** (xem O20): ADS1115 không hiện trên `i2cdetect -y 1` lúc làm và overlay chưa bật, nên chưa xác nhận driver thật có xuất đúng bố cục bản ghi 16 byte (2×s16, đệm, s64) như giả định, cũng chưa đo jitter thật.

**Tác động:**

- Không đổi đường ước lượng: vẫn đưa tín hiệu thô vào model, 125 Hz, cửa sổ 1250 mẫu.
- Độ chính xác của model không đổi (SBP MAE 9.0 mmHg với 1 lần hiệu chuẩn cuff, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); đây không phải thiết bị đo huyết áp. Lấy mẫu đều hơn không làm model chính xác hơn tự động.
- Hai kênh vẫn được chuyển đổi tuần tự trong cùng một lần trigger (cách nhau cỡ 1-2 ms), như `bin/sensor`.

### 2026-10-15 · #28 · Sửa `sensor_iio` cho đúng driver thật: chỉ PPG

**Lý do:** Kiểm tra lại #27 với module `ti-ads1015.ko` đang cài và mã nguồn `drivers/iio/adc/ti-ads1015.c` (nhánh rpi-6.18.y) cho thấy #27 dựa trên giả định sai về driver; trên phần cứng thật nó sẽ không chạy. Test của #27 vẫn đạt vì cây sysfs giả được dựng theo đúng các giả định sai đó.

1. Driver chỉ buffer **một** kênh (`validate_scan_mask = iio_validate_scan_mask_onehot`; handler chỉ đọc `find_first_bit` của scan mask). Không lấy được ECG và PPG cùng lúc qua buffer.
2. AIN0-GND là `in_voltage0`, AIN1-GND là `in_voltage1` (`.channel = _chan`). #27 dùng `in_voltage4`/`in_voltage5`, không tồn tại.
3. `scan_index` = địa chỉ mux (AIN1 = 5, timestamp = 8). #27 đòi 0/1/2 nên sẽ từ chối thiết bị thật.
4. Timestamp lấy bằng `iio_get_time_ns()` lúc push, sau khi đọc I2C trong threaded handler, không phải trong hard-IRQ trước khi đọc như comment #27 ghi.

**Quyết định (bạn chọn):** chế độ `--iio` chỉ lấy PPG; cột ECG gửi hằng số `0.0` để giữ giao thức `"<ecg> <ppg>"`. Model chỉ dùng PPG và GUI không đọc ECG.

**Thay đổi:**

- `read_sensor_iio.c`: một kênh `in_voltage1` (`BP_IIO_PPG_CH`), tắt mọi kênh khác trước khi bật (driver từ chối kênh thứ hai), kiểm tra kênh đứng trước timestamp thay vì so index cố định. Từ chối nếu `in_voltage1_sampling_frequency` < 475 SPS: khi buffer chạy, driver để ADC ở chế độ liên tục và mỗi trigger đọc kết quả chuyển đổi mới nhất, nên kết quả có thể cũ tới 1 chu kỳ chuyển đổi (860 SPS: ≤ 1.2 ms; mặc định của driver khi overlay không đặt rate là 128 SPS: tới 7.8 ms, gần trọn chu kỳ lấy mẫu 8 ms).
- `iio_scan.h/.c`: bản ghi một kênh (s16, đệm, s64), sửa comment về timestamp.
- `scripts/iio_setup.sh`: overlay `dtoverlay=ads1115,cha_enable,cha_cfg=5`; cấp thêm quyền cho `in_voltage*_sampling_frequency`.
- `test_sensor_iio.py`: cây giả theo đúng driver (tên kênh vi sai/đơn cực, index 0..8, có sẵn một kênh khác đang bật), kiểm tra chỉ một kênh được bật, cột ECG = 0, từ chối data rate 128 SPS.

**Kiểm tra:** `scripts/build.sh --test` 11/11 đạt. Vẫn chưa chạy trên phần cứng thật (O20).

**Tác động:** Ở chế độ `--iio`, cột `ecg` trong SQLite và trong session xuất ra không có tín hiệu (toàn 0). `bin/sensor` không đổi. Độ chính xác của model không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-10-15 · #29 · Đo và giảm latency

**Lý do:** Bạn yêu cầu latency nhỏ nhất có thể.

**Cách đo:** Chạy `bin/gateway` thật (cổng 1299, thư mục tạm, không đụng vào GUI đang chạy), gửi PPG mẫu (`model_ai/example/sample_ppg.csv`) đúng 125 Hz trong 45 s, ghi thời điểm gửi từng mẫu, poll `current_session.db` mỗi 2 ms, ghi thời điểm gateway in kết quả. Chặng TCP đo riêng bằng cặp socket loopback cùng nhịp (gateway không ghi thời điểm nhận).

**Kết quả trước khi sửa:**

| Chặng | Latency |
|---|---|
| Sensor → gateway (TCP loopback) | trung vị 0.04 ms, nhưng có đỉnh 5.4 ms do Nagle |
| Mẫu → đọc được trong SQLite | trung vị 497 ms, tối đa 995 ms (commit mỗi 125 mẫu) |
| Mẫu cuối cửa sổ → có kết quả SBP/DBP (gồm model) | 40–54 ms |
| Kết quả → đọc được trong SQLite | ~4 ms (đã commit ngay từ trước) |
| GUI poll | mẫu 250 ms, kết quả 1000 ms |
| Cố hữu theo model | cửa sổ 10 s; số đầu tiên ở giây 20 (khối 1 làm mốc hiệu chuẩn, K = 1) |

**Thay đổi:**

- `src/sensor/sensor_client_common.c`: bật `TCP_NODELAY` cho cả `sensor`, `sensor_iio`, `sensor_sim`. Đo loopback: tối đa 5.39 ms → 0.16 ms.
- `src/core/database.c`: `DB_BATCH_SIZE` 125 → 13 (~100 ms).
- `bpmon_gui/app.py`: `ESTIMATE_POLL_MS` 1000 → 200.

**Kết quả sau khi sửa (đo lại cùng cách):** mẫu → SQLite trung vị 49 ms, p99 98 ms, tối đa 99 ms, không tăng dần trong 45 s (storage theo kịp 10 commit/s trên thẻ SD với `synchronous` mặc định). Mẫu cuối cửa sổ → kết quả 54–59 ms. `scripts/build.sh --test` 11/11 đạt.

**Chưa làm / giới hạn:**

- Cửa sổ 10 s và mốc ở giây 20 là của model, không giảm được nếu không train lại (#20 thử 5 s, #21 đã hoàn tác).
- `SAMPLE_POLL_MS` (250 ms) chưa giảm: mỗi lần poll GUI vẽ lại và tính lại nhịp tim trên toàn bộ lịch sử, chưa đo chi phí CPU trên Pi.
- Commit thường hơn nghĩa là ghi thẻ SD nhiều hơn (10 lần/s thay vì 1 lần/s); chưa đo độ hao mòn.
- Chặng ADC → sensor của `sensor_iio` chưa đo được vì chưa có phần cứng (O20).
- Độ chính xác của model không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-10-15 · #30 · Rút ngắn thời gian tới số huyết áp đầu tiên: ~22–23 s → 20.3 s

**Lý do:** Bạn thấy từ lúc Start đến số đầu tiên mất khoảng 20 s và muốn giảm.

**Phân tích (log phiên thật, tính từ lúc gateway khởi động):** sensor kết nối ở 1.9 s vì GUI chờ cố định 2 s (`QTimer.singleShot(2000)`); mốc hiệu chuẩn ở 12.0 s; số đầu tiên ở 22.0 s; GUI còn chờ tới lần poll kế (trước #29 là 1 s). Phần 20 s là của model: khối 10 s đầu làm mốc (K = 1), và `bp_infer.py` chỉ áp mốc cho khối bắt đầu sau khi khối mốc kết thúc (`anchor["t_end"] <= t0`), nên số đầu tiên sớm nhất là sau 2 khối.

**Thay đổi:** `bpmon_gui/app.py` khởi động sensor ngay khi gateway in `Gateway listening on port` thay vì chờ 2 s. Gateway in dòng này sau `listen()`, nên kết nối đến sớm được kernel giữ trong backlog đến khi `accept`, không mất mẫu. Có dự phòng 5 s nếu không thấy dòng này, gắn với phiên hiện tại để timer của phiên trước không khởi động sensor vào phiên sau.

**Kiểm tra:** chạy GUI offscreen (bản sao trong thư mục tạm, cổng 1300, sensor giả, không đụng GUI đang chạy): sensor khởi động ở 0.21 s, mốc ở 10.28 s, số đầu tiên hiện trên GUI ở **20.29 s**. `scripts/build.sh --test` 11/11 đạt.

**Đã cân nhắc, không làm (bạn chọn dừng ở 20 s):** bước 1120 mẫu (~19 s, trái ràng buộc `BP_INFER_STRIDE`); dùng lại mốc phiên trước (~10 s, nguy cơ số sai mà vẫn gắn nhãn `calibrated` khi đổi người/vị trí kẹp); hiện số `population` ở 10 s (sai số khoảng gấp đôi, trái quy tắc không trả số population trong phiên có hiệu chuẩn).

**Tác động:**

- 20 s chỉ đạt khi khối 10 s đầu sạch. Trên cảm biến thật, nếu khối đầu không qua SQI (ví dụ lúc mới đặt ngón tay), mốc chờ tới khối sạch kế tiếp, mỗi lần thêm 10 s.
- `patient_gui.py` (GUI Tkinter cũ) vẫn chờ cố định 2 s; chưa sửa.
- Độ chính xác của model không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-10-15 · #31 · Xoá GUI Tkinter cũ (`patient_gui.py`)

**Lý do:** Bạn muốn chỉ giữ GUI mới nhất (PyQt5, `bp_gui.py` + `bpmon_gui/`).

**Thay đổi:**

- Xoá `patient_gui.py` (1009 dòng, `git rm`).
- `bpmon_shared/core.py` giữ nguyên phần code: mọi tên mà GUI cũ import (`BUILD_HINT`, `CURRENT_DB`, `ExportResult`, `GATEWAY_BIN`, `SENSOR_BIN`, ...) vẫn được chính `core.py` dùng, nên không có code chết. Chỉ sửa docstring của `core.py` và `bpmon_shared/__init__.py`.
- Bỏ mục "Tkinter version" trong `README.md`; sửa `CLAUDE.md`, chú thích trong `requirements.txt`.
- Không sửa các tài liệu lịch sử nhắc tới file này (`docs/literature_review.md`, `docs/refactor_plan.md`, `refactor.sh`, các mục cũ của nhật ký này).

**Kiểm tra:** `scripts/build.sh --test` 11/11 đạt; không còn file `.py`/`.sh` nào import `patient_gui`.

**Tác động:**

- Mất form thông tin bệnh nhân (tên, tuổi, giới tính, cân nặng, chiều cao); GUI PyQt5 không có form này. Xem O22.
- Ghi chú "`patient_gui.py` vẫn chờ cố định 2 s" ở #30 không còn áp dụng.

### 2026-11-01 · Đồng bộ băng lọc PPG phía C với mô hình (0.7–10 Hz)

**Lý do:** Bạn muốn gom về một mô hình lọc. Trước đây C lọc PPG 0.5–8 Hz còn `bp_infer.py` lọc 0.7–10 Hz.

**Thay đổi:** `PPG_BAND_LO_HZ/HI_HZ` trong `include/bpmon/config.h` đổi từ 0.5/8.0 sang 0.7/10.0 (Butterworth bậc 4, giống mô hình). Cập nhật nhãn `PPG_BAND` ở `bpmon_shared/core.py`, chú thích `worker_threads.c` và `README.md`. ECG giữ 0.5–40 Hz (mô hình bỏ qua ECG, băng ECG khác bản chất).

**Giữ nguyên:** mô hình vẫn nhận tín hiệu **thô**; đầu ra bộ lọc C không bao giờ đưa vào mô hình. Bộ lọc C vẫn là một chiều (có trễ pha), còn mô hình dùng `sosfiltfilt` pha 0 — hai bên cùng thông số nhưng không giống hệt về pha.

**Không sửa:** `scripts/verify_training_parity.py`, `src/bpmon_ml/`, `models/PPG-model/` (đường huấn luyện/mô hình khác, dùng 0.5–8 Hz), `report.txt` và các tài liệu lịch sử.

**Tác động:** độ chính xác mô hình không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-01 · Đường huấn luyện cũ (`src/bpmon_ml/`, `models/`): giữ 0.5–8 Hz, chỉ đánh dấu

**Lý do:** Bạn yêu cầu thống nhất cả đường huấn luyện, nhưng ONNX trong `models/PPG-model` được huấn luyện với PPG 0.5–8 Hz và repo huấn luyện (`../model_ai_bp`) không có trên máy này. Đổi băng mà không huấn luyện lại làm đặc trưng lệch trọng số, mô hình có thể ra số sai mà không báo lỗi. Bạn chọn chỉ đánh dấu.

**Thay đổi:** chỉ thêm ghi chú "LEGACY BAND" vào docstring `src/bpmon_ml/preprocessing/filters.py`. Không đổi băng ở `filters.py`, `calib_residual.py`, `models/PPG-model/board_infer_example.py`, `scripts/verify_training_parity.py`.

**Hiện trạng:** đường chạy thật (`model_ai/`, vendored) dùng 0.7–10 Hz, khớp với bộ lọc C. Đường `src/bpmon_ml/` chưa được nối vào gateway, vẫn là 0.5–8 Hz.

**Việc còn lại:** muốn thống nhất thật thì phải huấn luyện lại với 0.7–10 Hz rồi mới đổi băng và chạy lại `scripts/verify_training_parity.py`.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-01 · Xoá code và model không đóng góp cho mô hình đang chạy (`model_ai/`)

**Lý do:** Bạn yêu cầu xoá những phần không đóng góp cho mô hình. Theo lựa chọn của bạn, xoá đường cũ `bpmon_ml` + `models/` và mã chết `src/filter.c`. Đây là việc xử lý O15 và O7. Mục "Đường huấn luyện cũ: chỉ đánh dấu" ngay phía trên không còn áp dụng.

**Đã xoá (`git rm`, khôi phục được từ git):**

- `src/bpmon_ml/` (21 file), `models/` (PPG-model, PPG-ECG-model, ONNX 0.5–8 Hz).
- `scripts/verify_training_parity.py`, `scripts/measure_sqi_thresholds.py` (import `bpmon_ml`).
- `tests/python/test_feature_parity.py`, `test_evaluation.py`, `fixtures/feature_golden.npz` (chưa đăng ký với CTest).
- `refactor.sh`, `docs/refactor_plan.md` (refactor đã xong).
- `src/filter.c`, `include/bpmon/filter.h` (không được build).
- `pyproject.toml` (chỉ đóng gói `bpmon_ml`).

**Sửa kèm:** `requirements.txt` bỏ `-e .` và đổi chú thích; `CLAUDE.md` bỏ ghi chú về `src/filter.c`.

**Không sửa:** `report.txt`, `docs/literature_review.md`, `docs/gpio_calib_filter_review.md` và các mục cũ của nhật ký này vẫn nhắc tới các file đã xoá, vì là tài liệu lịch sử.

**Kiểm tra:** `scripts/build.sh --clean --test` build sạch, 11/11 test đạt.

**Tác động:** không còn đường huấn luyện/đặc trưng cũ trong repo; muốn huấn luyện lại phải dùng repo huấn luyện bên ngoài. Độ chính xác mô hình không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-01 · Bật ECG trên GUI và xuất CSV (đầu vào ECG + PPG)

**Lý do:** Bạn yêu cầu bật ECG và làm lại GUI để hiển thị thêm ECG. Phía C (sensor, gateway, DB, bộ lọc ECG 0.5–40 Hz) đã mang sẵn ECG, chỉ có GUI và `core.py` bỏ qua.

**Thay đổi:**

- `bpmon_shared/core.py`: `fetch_samples` trả `(id, timestamp, ppg, ecg)`; `export_signal_csv` thêm cột `ecg`; thêm `ECG_BAND = "0.5-40 Hz"`; sửa docstring.
- `bpmon_gui/app.py`: thêm thẻ sóng ECG phía trên thẻ PPG trên Dashboard (cùng kích thước, màu xanh lục), cập nhật và xoá theo phiên như PPG.
- `tools/plot_data.py`: sửa unpack cho khớp bộ 4 phần tử.
- Phát hiện mất tín hiệu: nếu biên độ đỉnh-đỉnh ECG trong 2 s cuối < `ECG_MIN_SPAN_V` = 0.05 V thì thẻ ECG ghi "no signal". Lý do: GUI tự co giãn biên độ, đường phẳng (điện cực rời, hoặc `sensor_iio` gửi ECG = 0.0) nếu không có cảnh báo sẽ bị kéo giãn thành nhiễu trông như tín hiệu. Ngưỡng 0.05 V chưa đo trên phần cứng thật; chỉnh nếu biên độ ECG thật nhỏ hơn.

**Không đổi:** mô hình `model_ai/` vẫn chỉ dùng PPG và bỏ qua ECG; mọi số SYS/DIA không phụ thuộc ECG. Mô hình PPG-ECG đã bị xoá ở mục trước.

**Kiểm tra:** `scripts/build.sh --test` 11/11 đạt. GUI chạy offscreen với DB mẫu: ECG và PPG đều vẽ 300 mẫu, "no signal" hiện đúng với tín hiệu phẳng, bố cục vừa 1024x600, CSV có cột `ecg`. Chưa chạy trên cảm biến ECG thật.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-01 · Chống lệch giữa ECG và PPG: lọc pha 0 theo khối trong gateway

**Lý do:** Bạn yêu cầu hai tín hiệu không lệch nhau. `bin/sensor` đã đọc cả ECG (AIN0) lẫn PPG (AIN1) từ ADS1115 nên không cần sửa phần đọc. Nguồn lệch thật là bộ lọc C một chiều: ECG (0.5–40 Hz) và PPG (0.7–10 Hz) có độ trễ pha khác nhau.

**Đo trên bộ lọc cũ (một chiều):** chênh pha PPG so với ECG là −6 ms ở 1.5 Hz, +13 ms ở 2 Hz, +32 ms ở 5 Hz; chênh trễ nhóm (group delay) lớn hơn, khoảng 60–80 ms ở 1.5–2 Hz. Lưu ý: lượt trước tôi nêu "45–80 ms" là chênh trễ nhóm; chênh pha thuần nhỏ hơn, nhưng đều lớn so với sai số vài ms cần cho PAT (~200 ms). Chênh vì I2C giữa hai lần đọc (ECG rồi PPG, ~2 ms, dưới 1 mẫu = 8 ms) là không đáng kể, chưa sửa.

**Thay đổi:**

- Mới `include/bpmon/zero_phase.h`, `src/dsp/zero_phase.c`: lọc xuôi rồi ngược (như `sosfiltfilt` của mô hình) theo khối 1125 mẫu, chỉ phát phần giữa; phát mỗi 125 mẫu (1 s). Trừ trung bình khối trước khi lọc để bậc DC 1.65 V không gây dao động đầu khối.
- `config.h`: `BP_STORE_PAD_SAMPLES` = 500 và `BP_STORE_HOP_SAMPLES` = 125, thay `BP_FILTER_WARMUP_SAMPLES` (cùng ý nghĩa: bỏ 4 s đầu chứa quá độ của bộ lọc thông cao 0.5 Hz).
- `gateway`: thay `ecg_filter`/`ppg_filter` bằng `store_stream`; khi gặp `GAP` thì bỏ phần đang chờ.
- `tests/c/test_zero_phase.c` (mới, đã đăng ký CTest): lệch pha ECG/PPG < 0.1 mẫu ở 1.5/2/5 Hz (bộ lọc cũ cho 6–32 ms), loại DC ngay từ mẫu đầu, độ trễ và số mẫu phát, reset khi gap, từ chối thiết kế sai.

**Kiểm chứng cuối-cuối (sensor giả + gateway, thư mục tạm):** khoảng R→đỉnh PPG đo trên dữ liệu lưu là 232 ms; giá trị đúng theo mã sensor giả là 228 ms (PAT 220 ms + chênh vị trí đỉnh 8 ms), sai khác nằm trong độ phân giải 8 ms/mẫu.

**Đánh đổi:**

- Dữ liệu lưu và đồ thị GUI trễ 4–5 s so với thời gian thực; GUI để trống ~5 s đầu mỗi phiên rồi cập nhật mỗi giây.
- Khi dừng hoặc gặp `GAP`, tối đa ~5 s mẫu chưa phát bị bỏ (file CSV mất đoạn cuối); sau `GAP` lại mất thêm ~4 s đầu.
- Biên độ trên GUI giảm: lọc hai chiều bình phương đáp ứng (−6 dB tại tần số cắt), giống `sosfiltfilt` của mô hình.

**Không đổi:** mô hình vẫn nhận tín hiệu thô, chỉ dùng PPG. `bin/sensor_iio` vẫn chỉ có PPG (driver kernel buffer một kênh), ECG gửi 0.0; không đọc đồng bộ hai kênh qua đường này được. `scripts/build.sh --test` 12/12 đạt.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-01 · #32 · Sửa comment và docstring sai về băng tần bộ lọc

**Lý do:** Hai chú thích không còn đúng từ khi đổi sang model PPG-only (#12): chúng nói băng tần 0.5–8 Hz là băng tần của model, trong khi model đang deploy lọc PPG ở 0.7–10 Hz (`model_ai/bp_infer.py`).

**Thay đổi:**

- `src/gateway/worker_threads.c`: comment nói rõ band-pass C (ECG 0.5–40 Hz, PPG 0.5–8 Hz) chỉ dùng cho lưu trữ và plot, và PPG đã lưu khác với tín hiệu model nhận. Bỏ luôn cụm "QRS ... model actually keys on" vì model không dùng ECG.
- `src/bpmon_ml/preprocessing/filters.py`: docstring nói rõ băng tần này thuộc model ECG+PPG `calib_residual`, gateway không dùng module này.
- Chỉ sửa chú thích, không đổi hành vi.

**Kiểm tra:** `git diff` chỉ có thay đổi trong comment/docstring; `filters.py` parse được bằng `ast.parse`. Không chạy lại build và CTest.

**Tác động:** Không đổi kết quả ước lượng. Băng tần PPG của band-pass C vẫn khác của model (0.5–8 Hz so với 0.7–10 Hz); đây là điều được ghi rõ, chưa phải quyết định đổi.

### 2026-11-04 · Bộ lọc notch 50 Hz cho ECG (lưu/vẽ)

**Lý do:** Bạn yêu cầu bộ lọc nhiễu ECG. ECG đã có band-pass 0.5–40 Hz pha 0 (loại trôi đường nền và nhiễu cao tần); phần bổ sung là notch chống nhiễu lưới điện.

**Thay đổi:**

- `signal_filter.[ch]`: thêm `filter_chain_append_notch()` (biquad notch RBJ), `SF_MAX_SECTIONS` 4 → 5.
- `zero_phase.[ch]`: `zp_stream_create` thêm tham số `ecg_notch_hz` (0 = tắt); notch chỉ gắn vào chuỗi ECG, chạy xuôi-ngược nên không lệch pha giữa ECG và PPG.
- `config.h`: `ECG_NOTCH_HZ` = 50 (lưới điện Việt Nam), `ECG_NOTCH_Q` = 30. `gateway/main.c` truyền vào.
- `tests/c/test_zero_phase.c`: thêm `test_mains_notch` (giảm thêm ≥ 40 dB tại 50 Hz, 10 và 25 Hz gần như không đổi); test độ lệch pha cũ chạy lại với notch, vẫn < 0.1 mẫu.

**Lưu ý trung thực:** band-pass 0.5–40 Hz hiện có đã giảm ~46 dB tại 50 Hz (đo bằng `scipy.signal.sosfreqz`, hai chiều), nên notch chỉ là biên an toàn, chưa thấy lợi ích rõ trên dữ liệu thật. Hài bậc hai của lưới điện (100 Hz) bị gập phổ vào ~25 Hz khi lấy mẫu 125 Hz và không lọc được bằng phần mềm. Chưa có bộ khử xung đột biến (điện cực bật, cử động); chưa làm vì ngưỡng chưa đo trên ECG thật, dễ cắt nhầm đỉnh R.

**Không đổi:** mô hình vẫn chỉ nhận PPG thô; SBP/DBP không phụ thuộc thay đổi này. `scripts/build.sh --test` 12/12 đạt. Chưa chạy trên cảm biến ECG thật.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-06 · #33 · Đọc PPG qua ESP32, gửi sang Pi bằng serial

**Lý do:** Bạn muốn ESP32 đọc hai tín hiệu PPG rồi đưa sang Raspberry Pi bằng đường có dây. Chọn UART/USB serial thay vì I2C hoặc SPI: Pi làm slave I2C/SPI thì khó giữ 125 Hz đều (và Pi có lỗi clock-stretching khi đọc slave I2C).

**Thay đổi:**

- `firmware/esp32_ppg/esp32_ppg.ino` (mới): đọc ADS1115 AIN0 và AIN1 (±4.096 V, 860 SPS, đơn vị volt, giống `src/sensor/read_sensor.c`) theo `esp_timer` 125 Hz, gửi mỗi mẫu một khung `$seq,aux,ppg*HH`. `seq` tăng theo mỗi tick dù mẫu có gửi được hay không, nên mẫu bị mất để lại một lỗ hổng trong `seq`. Khi khởi động gửi `#BOOT`.
- `tools/serial_bridge.py` (mới, chỉ dùng thư viện chuẩn): đọc serial, kiểm tra checksum, đổi `seq` bị thiếu thành các dòng `GAP`, rồi gửi `"<aux> <ppg>\n"` tới gateway. Khung hỏng, trùng, tụt `seq`, ESP reset (`#BOOT`) hoặc im lặng quá 1 s đều dẫn tới `GAP`, để cửa sổ đang gom bị bỏ thay vì bị rút ngắn mà vẫn gắn nhãn 10 s.
- `blood_pressure`: thêm `--serial DEV` và `--baud N`; `--serial` ép chế độ `--no-gui`.
- `tests/python/test_serial_bridge.py` (mới) và đăng ký CTest `test_serial_bridge`.

**Ánh xạ kênh:** kênh `aux` (AIN0) vào khe "ecg" của gateway: được lọc, lưu và vẽ, nhưng **model không dùng** (model PPG-only chỉ đọc khe thứ hai). Kênh `ppg` (AIN1) là kênh model ước lượng. Muốn dùng cả hai PPG để ước lượng thì phải sửa `model_ai/bp_infer_service.py` (không sửa `bp_infer.py` vendored) và kiểm chứng riêng, chưa làm.

**Kiểm tra:** `tests/python/test_serial_bridge.py` đạt; chạy cầu nối với pty giả làm ESP và server TCP giả làm gateway, đầu ra đúng (`#BOOT` → 1 `GAP`, mẫu thiếu → `GAP`, khung sai checksum bị loại). Sketch Arduino **chưa được biên dịch** và chưa chạy trên ESP32 thật. Chưa chạy lại toàn bộ CTest.

**Tác động:** Không đổi gateway, model hay đường `bin/sensor`. Độ chính xác của model không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp. Xem O23 *(nay là O26: khi gộp nhánh, số O23 đã dùng cho việc khác)*.

### 2026-11-19 · Mặc định tắt GUI, chỉ mở khi dùng `--gui`

**Lý do:** Bạn muốn `./blood_pressure` không tự bật GUI; chỉ hiện GUI khi chủ động chạy app.

**Thay đổi:**

- `blood_pressure`: `USE_GUI` mặc định 0 (chạy terminal). `--gui` mở GUI; `--fullscreen` và `--autostart` tự bật GUI.
- `scripts/autostart.sh run`: thêm `--gui` để mục tự khởi động khi đăng nhập vẫn mở GUI.
- `README.md`: cập nhật lệnh và bảng tuỳ chọn.

**Không đổi:** đường ước lượng, mô hình, dữ liệu.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Bỏ GUI mặc định, hiển thị SBP/DBP trên OLED I2C

**Lý do:** Pi Zero 2 W chỉ có ~415 MB RAM, GUI + model làm swap gần đầy (358/414 MB, iowait ~44%) nên chậm. Bạn muốn bỏ GUI và hiện SBP/DBP trên màn OLED I2C (0x3c, bus 1; ADS1115 ở 0x48 cùng bus, không xung đột địa chỉ).

**Thay đổi:**

- `tools/oled_display.py` (mới): driver SSD1306/SH1106 128x64 qua smbus2 + Pillow, đọc ước lượng từ `current_session.db` (chỉ đọc, không thêm kết nối ghi). Hiện `SBP/DBP`, banner `NOT CALIBRATED` / `LOW CONFIDENCE`, và chữ `NO UPDATE ...` khi quá 30 s chưa có số mới; số cuối giữ nguyên kiểu chữ. OLED không thấy các câu `ERR ...` của model (chúng nằm trong log gateway), nên cửa sổ bị từ chối chỉ lộ ra qua bộ đếm "ago".
- `blood_pressure`: `--oled` bật (mặc định bật nếu có `/dev/i2c-1`), `--no-oled` tắt; chế độ terminal là mặc định, GUI chỉ khi `--gui`. `BP_OLED_CTRL=sh1106`, `BP_OLED_FLIP=1`, `BP_OLED_BUS`, `BP_OLED_ADDR` để chỉnh.
- `scripts/autostart.sh`: bỏ `--gui`, mục đăng nhập chạy pipeline terminal + OLED.
- `scripts/optimize_pi.sh` (mới): tắt PackageKit, Avahi, Bluetooth, rpcbind/NFS, udisks2, ModemManager; giữ ssh, NetworkManager, wayvnc, lightdm, cron và USB gadget (`serial-getty@ttyGS0`, dwc2). `.venv` (system-site-packages) cài scipy, onnxruntime, matplotlib; `blood_pressure` tự tìm `.venv`.

**Chưa kiểm chứng:** chưa xác nhận bằng mắt trên màn OLED thật (lệnh ghi I2C không lỗi); chưa biết chip là SSD1306 hay SH1106. Gợi ý giảm CMA (`dtoverlay=vc4-kms-v3d,cma-128`) chưa áp dụng.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.


### 2026-11-19 · Tự chạy khi đăng nhập, kèm `--calib 118/76`

**Lý do:** Bạn muốn bật máy là hệ thống tự chạy, tự dùng lệnh calib.

**Thay đổi:** `scripts/autostart.sh install --calib 118/76` ghi `~/.config/autostart/bp-monitor.desktop`; mỗi lần đăng nhập chạy pipeline terminal + OLED, log ở `~/.cache/bp-monitor/autostart.log`. Chạy thử 45 s với cảm biến thật: gateway, OLED, sensor lên bình thường; không có ngón tay trên cảm biến nên model đúng khi từ chối (`low PPG quality`), không ra số.

**Lưu ý trung thực:** 118/76 là giá trị ví dụ, không phải cuff đo của bạn. Model coi mỗi lần khởi động là thời điểm đo cuff nên số 118/76 bị dùng lại mọi lần bật máy; sau 240 phút kết quả bị gắn `_lowq`. Cần cài lại bằng số cuff thật: `scripts/autostart.sh install --calib SBP/DBP`.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Xoá GUI và plot

**Lý do:** Bạn muốn bỏ các phần nặng, chỉ giữ phần cần thiết; hiển thị đã chuyển sang OLED I2C.

**Thay đổi:** xoá `bpmon_gui/`, `bp_gui.py`, `bpmon_ctl.py`, `tools/plot_data.py`, `assets/fonts/`, `design/` (còn trong lịch sử git). `blood_pressure` bỏ `--gui`, `--no-gui`, `--plot`, `--fullscreen`, `--autostart`, `--no-autostart` và khối khởi động PyQt5. `requirements.txt` bỏ PyQt5/matplotlib, thêm smbus2/Pillow. `.venv` gỡ matplotlib. Cập nhật `README.md`, `CLAUDE.md`, `bpmon_shared/` (giữ lại vì OLED dùng).

**Kiểm tra:** `bash -n` đạt; chạy giả lập 40 s khởi động gateway, OLED và sensor bình thường (chưa kịp ra số trong 40 s). `ctest`: các test C chạy, `test_bp_model` và `test_end_to_end` bị Skipped; chạy tay `test_bp_model.py` quá 180 s timeout trên Pi Zero 2 W (đang thiếu RAM) — chưa xác nhận đạt.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Màn hình khởi động và màn chờ kết quả trên OLED

**Lý do:** Bạn muốn biết khi nào hệ thống khởi động và có màn chờ trước khi ra kết quả.

**Thay đổi:** `tools/oled_display.py` có thêm: (1) màn khởi động `BP Monitor / Starting...` hiện ngay khi tiến trình OLED chạy; quá 40 s không có mẫu thì gợi ý kiểm tra dây cảm biến; (2) màn chờ `Reading signal` với thanh tiến độ theo số mẫu thật (đủ 1250 mẫu = 10 s) rồi `Analysing / Waiting for result`; (3) `NO SIGNAL` khi 5 s không có mẫu mới, và `SENSOR STOPPED` thay dòng "updated" khi đang hiện số cũ. Số cuối vẫn giữ nguyên kiểu chữ, chỉ báo bằng chữ.

**Giới hạn:** OLED chỉ biết số mẫu và số ước lượng trong DB, không biết trạng thái hiệu chuẩn hay các câu `ERR ...` của model; thanh tiến độ là theo cửa sổ 10 s, không dự đoán thời điểm ra số. Mới kiểm tra hình bằng ảnh dựng trên máy, chưa xem trên màn thật.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Bỏ dòng "updated ... ago" trên OLED

**Lý do:** Bạn thấy dòng cuối cùng không cần thiết khi số đang mới.

**Thay đổi:** `tools/oled_display.py` không vẽ gì ở dòng dưới khi số còn mới. Giữ lại chữ cảnh báo `NO UPDATE ...` (quá 30 s chưa có số mới) và `SENSOR STOPPED` (5 s không có mẫu), vì số cũ trông giống số mới là đúng kiểu lỗi "số tự tin nhưng sai" của dự án.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Chỉnh màn khởi động OLED

**Thay đổi:** `tools/oled_display.py`: bỏ dòng `research use only`; chữ `Starting` to hơn (cỡ 18) và đưa lên cao; chữ giữ yên, chỉ dấu chấm động (trước đó cả chữ xê dịch khi thêm chấm); gợi ý khi quá 40 s không có mẫu rút còn `no sensor data` vì dòng cũ bị cắt ở mép màn.

**Lưu ý:** dòng cảnh báo độ chính xác không còn trên màn khởi động; vẫn có `NOT CALIBRATED` / `LOW CONFIDENCE` trên màn kết quả. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Quy trình chuyển debug / release

**Lý do:** Bạn muốn chuyển giữa bản debug và release mà không làm hỏng service đang chạy.

**Thay đổi:** `scripts/mode.sh` (mới: `status`, `debug`, `release [NHÁNH]`); `README.md` có mục "Chuyển giữa bản debug và bản release"; `scripts/install_service.sh` thêm `SuccessExitStatus=130 143` (trước đó `systemctl stop` báo `failed` vì mã thoát 130 của SIGINT; không ảnh hưởng dữ liệu, phiên vẫn được lưu). Service đã cài trước đây cần cài lại để nhận dòng này.

**Chưa kiểm chứng:** `mode.sh release` và `mode.sh debug` chưa chạy thật (cần `sudo`); mới kiểm tra cú pháp và `status`.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Phát hiện ECG mất điện cực / bão hòa

**Lý do:** Chụp ECG thô 25 s (electrode chưa dán): 89 % mẫu nằm sát 3.208 V, 10 % sát 0 V, 10 s cuối cố định ở 3.207–3.208 V, tức AD8232 bão hòa, không có ECG. Đưa sóng này qua band-pass + notch cho ra đường cong mượt trông "sạch" nhưng không có thông tin tim (đúng kiểu lỗi "số tự tin nhưng sai"). Kết luận trước đó về nhiễu 50 Hz (đỉnh nhỏ, 0.7 % biên độ) đáng ngờ vì đo trên sóng bão hòa; cần đo lại khi đã dán điện cực.

**Thay đổi:**

- `include/bpmon/ecg_quality.h`, `src/dsp/ecg_quality.c` (mới): phân loại mỗi khối 1 s ECG thô: `FLAT` (biên độ đỉnh–đỉnh < 0.02 V, gồm cả ECG = 0.0 của `sensor_iio`), `RAILED` (≥ 50 % mẫu ở ≥ 3.15 V hoặc ≤ 0.05 V), còn lại `OK`. Chỉ báo khi 3 khối liên tiếp giống nhau để không nhấp nháy; có báo khi hồi phục.
- `config.h`: `ECG_RAIL_HI_V`, `ECG_RAIL_LO_V`, `ECG_RAIL_FRACTION`, `ECG_FLAT_RANGE_V`, `ECG_QUALITY_BLOCK`, `ECG_QUALITY_CONFIRM_BLOCKS` (hằng số theo phần cứng: ADS1115 ±4.096 V, AD8232 trên 3.3 V, đo thực tế rail 0 V và 3.208 V).
- `worker_threads.c`: luồng `data` đẩy ECG thô vào bộ phát hiện và `write_log` khi trạng thái đổi (xuất hiện trong `journalctl -u bp-monitor`).
- `tests/c/test_ecg_quality.c`: 7 test (ECG thật không bị gắn cờ, ghim ở rail, ECG = 0.0, sóng vuông giữa hai rail, 1 s xấu không nhấp nháy, hồi phục, NaN).

**Kiểm tra:** `ctest`: 11/13 đạt, `test_bp_model` và `test_end_to_end` Skipped. Chạy giả lập 25 s: không có cảnh báo sai. Chưa chạy trên cảm biến thật (service đang chạy bản cũ; cần `scripts/mode.sh release`).

**Giới hạn:** chỉ ghi log, chưa gắn cờ trong DB (đổi schema SQLite có rủi ro với một writer duy nhất) và chưa hiện trên OLED; sóng ECG lưu vẫn là sóng đã lọc. Chưa chỉnh bộ lọc ECG (chờ đo lại sau khi dán điện cực).

**Tác động:** ECG không đi vào model nên SBP/DBP không đổi. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-19 · Bộ lọc ECG mới 0.67–30 Hz (chọn trên ECG thật)

**Lý do:** Bạn muốn ECG sạch nhất; chưa có điện cực nên dùng file `p066424.mat` (cửa sổ PulseDB: 102 cửa sổ × 1250 mẫu, 125 Hz, có `ECG_RPeaks` đánh dấu sẵn) làm ECG chuẩn.

**Phương pháp:** lấy 60 cửa sổ ECG thật, cộng nhiễu giống phần cứng (trôi đường nền 0.03–0.35 Hz, hum 50 Hz, nhiễu cơ, hum 25 Hz do aliasing), so các bộ lọc bằng 3 số: nhiễu còn lại, méo của ECG sạch (so với lọc rất nhẹ 0.5–40 Hz), và F1 phát hiện đỉnh R so với đánh dấu sẵn.

| Bộ lọc | Nhiễu còn lại | Méo ECG sạch | R-peak F1 |
| --- | --- | --- | --- |
| Không lọc | – | – | 0.424 |
| 0.5–40 + notch (cũ) | 0.064 | 0.0001 | 0.915 |
| **0.67–30 + notch (mới)** | **0.038** | **0.0115** | **0.995** |
| 0.67–25 + notch | 0.027 | 0.0190 | 0.999 |
| 1.0–30 + notch | 0.0375 | 0.0221 | 0.997 |

**Thay đổi:** `config.h`: `ECG_BAND_LO_HZ` 0.5 → 0.67, `ECG_BAND_HI_HZ` 40 → 30. Giữ notch 50 Hz (đo cho thấy notch hầu như không thêm gì vì low-pass đã giảm 50 Hz; giữ làm lớp dự phòng). Cập nhật chú thích, README, `bpmon_shared/core.py`. `tests/c/test_zero_phase.c`: `test_mains_notch` đòi "notch giảm thêm 40 dB" nên hỏng khi low-pass 30 Hz tự giảm 50 Hz sâu hơn; đổi thành "50 Hz < −40 dB tổng và notch không làm xấu thêm".

**Giới hạn trung thực:**
- ECG trong file là ECG ICU của một người (70 tuổi), nhiễu là nhiễu giả lập; chưa kiểm trên nhiễu thật của AD8232 vì chưa có điện cực. Cần đo lại khi có ECG thật.
- Đánh giá dùng Butterworth của scipy; chưa chạy lại chính chuỗi C trên bộ dữ liệu này (test C đạt 13/13 trừ 2 test Skipped).
- ECG chỉ lưu và hiển thị, model PPG-only nên SBP/DBP không đổi.
- Số liệu `0.67–30` này không nói gì về chất lượng ECG khi điện cực chưa dán; bộ phát hiện bão hòa ở mục trước vẫn là chốt chặn.

**Tác động:** độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-20 · Đường ống thời gian thực C++17 (ECG/PPG → PTT) và tuning hệ thống

**Lý do:** Bạn yêu cầu bản thiết kế tối ưu cho Pi Zero 2 W: ghim nhân, `SCHED_FIFO`, hàng đợi SPSC không khoá, ADS1115 luân phiên AIN0/AIN1, mốc thời gian từng kênh để tính PTT.

**Thay đổi (chưa commit theo yêu cầu của bạn):** thư mục `rt/` (driver `ioctl`, `SpscRingBuffer`, biquad, bộ dò R-peak và chân xung PPG, `--selftest`, `Makefile -O3 -march=armv8-a+crc -mtune=cortex-a53`), `scripts/rt_setup.sh` (apply/status/revert), `docs/rt_blueprint.md` (cấu hình `config.txt`/`cmdline.txt`, lệnh kiểm chứng), `.gitignore` bỏ qua sản phẩm build của `rt/`. Không sửa pipeline C đang chạy và không sửa `~/bp-deploy`.

**Phát hiện trong quá trình làm:**
- 860 SPS là tốc độ chuyển đổi, không phải tốc độ mỗi kênh: một cặp ECG+PPG tốn ~3.5 ms nên tối đa ~285 Hz/kênh; chu kỳ đặt 4 ms (250 Hz).
- Bù trễ bằng "độ trễ nhóm tại một tần số" là sai (PPG: 42.6 ms nhưng điểm chân xung chỉ dịch 16 ms; PTT lệch −40 ms). Đã đổi sang hiệu chuẩn độ dịch thực của điểm đặc trưng bằng nhịp mẫu lúc khởi tạo.
- Bộ lọc PPG theo băng của model (HP 0.7 Hz) làm chân xung dịch tới 29 ms tuỳ hình dạng xung; dùng HP 0.2 Hz, LP 20 Hz cho đường PTT (độ phân tán ~3 ms).
- Kernel không bật `CONFIG_NO_HZ_FULL` nên không dùng `nohz_full`; không phải `PREEMPT_RT`; 4 nhân dùng chung một vùng xung nhịp.

**Kiểm tra:** biên dịch sạch với `-Wall -Wextra -Wpedantic -Wshadow`; `make check-auto` đạt; `make test`: sai lệch PTT −0.1 đến +1.2 ms (tối đa 2.3 ms) trên tín hiệu tổng hợp. **Chưa chạy trên phần cứng:** tốc độ thực, độ trễ thức dậy, tác động của OLED lên nhịp lấy mẫu, `rt_setup.sh` và các cấu hình boot chưa thử (service đang giữ ADS1115; cần dừng `bp-monitor` trước).

**Tác động:** không đổi pipeline huyết áp. PTT chưa được đối chiếu với huyết áp và ECG chưa có điện cực. Độ chính xác model không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-20 · Chạy rt_pipeline trên phần cứng, thêm chốt chặn ECG

**Kết quả đo (service đã dừng):** bus I2C đang 100 kHz (chưa áp `i2c_arm_baudrate`), nên chu kỳ 4 ms không đạt: 125.0 Hz/kênh, mọi chu kỳ đều trễ. Độ trễ thức dậy tốt (trung bình 13.4 µs, p99 50 µs, tối đa 375 µs, chưa `isolcpus`). Với `--period-us 6000`: 164.9 Hz/kênh, 1 % chu kỳ trễ (không ghim nhân).

**Phát hiện:** ECG chưa có điện cực (76 % mẫu ở mức nguồn) nhưng lần chạy đầu vẫn in 137 giá trị PTT vô nghĩa vì bộ dò R-peak chạy trên sóng vuông: đúng kiểu lỗi "số tự tin nhưng sai" của dự án.

**Thay đổi:** `rt/ptt_dsp.*`: chốt chặn ECG thô (phẳng / ≥ 50 % ở mức nguồn → không xuất PTT, xoá trạng thái), loại PTT khi RR ngoài 0.3–2.0 s hoặc PTT > 0.9·RR; `rt/rt_pipeline.cpp`: thêm `--period-us`, in thông báo khi trạng thái ECG đổi, thêm hai ca ECG rác vào self-test. `docs/rt_blueprint.md` mục 6 ghi số đo.

**Kiểm tra:** self-test đạt (PTT lệch −0.1…+1.2 ms; 2 ca ECG rác ra 0 giá trị). Phần cứng, chu kỳ 6 ms: 0 nhịp, 0 PTT, 29 khối ECG xấu.

**Còn lại:** áp `i2c_arm_baudrate=400000` rồi đo lại ở 4 ms; chạy lại có `SCHED_FIFO` ở 6 ms; ECG thật khi có điện cực. Service `bp-monitor` đang dừng (chưa bật lại). Chưa commit theo yêu cầu.

**Tác động:** pipeline huyết áp không đổi. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.


### 2026-11-25 · Dựng lại `~/bp-deploy` sau khi thư mục bị mất

**Phát hiện khi kiểm tra:** service `bp-monitor` lặp khởi động lại (lần 122) với `status=200/CHDIR` vì `~/bp-deploy` không còn tồn tại (worktree `prunable`); không có gateway, cảm biến hay OLED nào chạy. Không rõ ai xoá và khi nào.

**Xử lý:** `git worktree prune`; tạo worktree tạm `~/bp-deploy.new` từ nhánh `deploy`, đưa lên `26f9e33` (`merge --ff-only feat/oled`, chỉ thêm `rt/`, `scripts/rt_setup.sh` và tài liệu so với bản đang chạy trước đó), build release ở đó, rồi `git worktree move` vào `~/bp-deploy` (build ở thư mục tạm để service không tự build chen vào). Đã xoá `build/` trong worktree vì nó ghi đường dẫn tạm; lần `scripts/mode.sh release` tới sẽ build lại từ đầu. Service tự lên lại không cần `sudo`.

**Kiểm tra sau khi dựng lại:** service `active`; gateway, cảm biến, OLED và model đang chạy; governor `performance` (do service đặt); 52.6 °C, `throttled=0x0`; khoảng 100 MB RAM khả dụng. PPG bị model từ chối vì chất lượng (`pulse looks inverted`, `beats are irregular`), nhiều khả năng do chưa đặt ngón tay.

**Chưa kiểm chứng:** log trạng thái ECG của gateway không xuất hiện trong journal; có thể ECG đang hợp lệ (bộ phát hiện chỉ báo khi đổi trạng thái) hoặc log không tới journal, chưa phân biệt được.

**Tác động:** không đổi mã. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-25 · Màn hình khởi động OLED hình robot lập phương

**Lý do:** Bạn muốn màn khởi động đẹp hơn, ví dụ robot hình lập phương.

**Thay đổi:** `tools/oled_display.py`: màn khởi động vẽ robot lập phương (khối đẳng cự, ăng-ten có đèn nhấp nháy, mắt nhìn quanh và chớp mỗi ~3.2 s, nhún lên xuống 1–2 px) cạnh chữ `BP Monitor` và `Starting...` (chữ đứng yên, chỉ dấu chấm động). Khi quá 40 s không có mẫu, robot đổi mắt thành dấu ×, miệng phẳng và hiện `no sensor`. Hoạt hình chạy 4 khung/giây chỉ trong lúc màn khởi động đang hiện, các màn khác vẫn 1 lần/giây. `Oled.show()` chỉ gửi dải cột đã đổi trong từng trang thay vì cả khung: trung bình 19 % so với gửi đủ (~27 ms thay vì ~105 ms ở bus 100 kHz), vì bus này dùng chung với ADS1115.

**Kiểm tra:** ảnh dựng của các khung; bộ nhớ màn hình giả lập dựng lại khớp từng khung; mọi màn khác vẫn vẽ được. **Chưa xem trên màn thật** (service đang giữ OLED). Chưa commit; muốn đưa lên bản chạy cần commit, đưa sang `deploy` (`scripts/mode.sh release`) và khởi động lại service.

**Tác động:** chỉ hiển thị. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-25 · Rút ngắn thời gian khởi động

**Số đo trước khi sửa:** `systemd-analyze` = 7.1 s kernel + 24.6 s userspace = 31.7 s; `bp-monitor` chỉ bắt đầu chạy ở giây 31.1 vì khai báo `After=multi-user.target`, nên phải chờ chuỗi `NetworkManager` (6.1 s) → `wayvnc` (3.1 s). Các mục chậm khác: `cloud-init-main` 4.5 s, `NetworkManager-wait-online` 2.2 s.

**Thay đổi:** `scripts/boot_speed.sh` (apply / status / revert): (1) `bp-monitor` đổi sang `After=local-fs.target systemd-modules-load.service` và chờ tối đa 10 s cho `/dev/i2c-1`, nên màn OLED khởi động hiện sớm hơn nhiều; (2) tắt `cloud-init` (`/etc/cloud/cloud-init.disabled`; chỉ làm thiết lập lần đầu); (3) tắt `wayvnc` và `wayvnc-control` (chạy không màn hình); (4) tắt `NetworkManager-wait-online`. Không đụng ssh, NetworkManager, wpa_supplicant, `serial-getty@ttyGS0`, `dwc2`/`g_serial`. `scripts/install_service.sh` dùng cùng mẫu unit để lần cài lại không làm mất cải tiến. Kiểm tra: `bash -n`, `systemd-analyze verify` trên bản sao của unit (sạch); đã tìm và sửa một chú thích cuối dòng không hợp lệ trong unit.

**Chưa kiểm chứng:** hiệu quả thật chỉ đo được sau lần khởi động lại (cần so `systemd-analyze` và mốc `ActiveEnterTimestampMonotonic` của `bp-monitor`). Tiết kiệm ước tính chỉ là ước tính vì các dịch vụ chạy chồng nhau. Pi không có đồng hồ pin: ngay sau khi bật, ngày giờ là mốc lưu lúc tắt máy cho đến khi NTP đồng bộ (trước đây `bp-monitor` cũng chạy trước NTP).

**Tác động:** không đổi mã đo. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-25 · Cảm biến chết lúc khởi động sớm: tự khởi động lại + chờ ADS1115

**Phát hiện:** sau `boot_speed.sh`, `bp-monitor` lên ở giây 15.5 (trước là 31.1; tổng khởi động 24.0 s thay vì 31.7 s) nhưng `bin/sensor` gặp 10 lỗi I2C liên tiếp (~80 ms) ngay giây đầu (`ads1115 read: Input/output error`) và thoát; service vẫn `active`, gateway và OLED chạy, **không có cảm biến và không đo gì**, không ai biết. ADS1115 đọc bình thường ngay sau đó (`i2cget` 5/5), nên đây là lỗi tạm thời lúc khởi động; nguyên nhân gốc chưa xác định. Việc khởi động sớm làm lộ điểm yếu này (trước đây chạy sau giây 31 nên không gặp).

**Thay đổi:**
- `blood_pressure`: tự khởi động lại cảm biến (chờ 3 s) khi nó thoát trong lúc gateway còn chạy, thay vì `wait` gateway một mình. Gateway đã chấp nhận cảm biến nối lại và bỏ cửa sổ đang dở khi mất kết nối, nên chỉ mất vài giây dữ liệu, không ra số sai.
- Chờ đến khi ADS1115 thật sự trả lời (`i2cget`, tối đa 10 s, không bao giờ làm service không lên) thay vì chỉ chờ file `/dev/i2c-1`. `scripts/boot_speed.sh apply` thay khối cũ thay vì chèn thêm (chạy lại an toàn, cập nhật bản đã cài); `scripts/install_service.sh` dùng cùng mẫu.

**Kiểm tra:** chạy giả lập trên cổng riêng: giết cảm biến giữa chừng (mã 143) thì tự lên lại với PID mới và nối lại gateway; dừng bằng SIGTERM sạch, không sót tiến trình, phiên được lưu. `systemd-analyze verify` sạch; áp khối chờ hai lần chỉ còn đúng một khối.

**Chưa kiểm chứng:** chưa khởi động lại máy với bản mới (cần commit, `scripts/mode.sh release`, `sudo scripts/boot_speed.sh apply`); chưa biết vì sao bus I2C lỗi lúc đó. Bản đang chạy trên máy vẫn là bản cũ nên hiện không có cảm biến cho đến khi khởi động lại service.

**Tác động:** không đổi pipeline đo. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-11-25 · Đo và giảm độ trễ nạp model

**Đo (Pi Zero 2 W, đang thiếu RAM do phiên Claude, nên số hơi xấu hơn lúc chạy thật):** `import scipy.signal` mất 21.4 s thực, trong đó chỉ 11.4 s là CPU (user 8.7 + sys 2.7), ~10 s còn lại là chờ đọc thẻ SD / đổi trang; `numpy` 1–3 s, `onnxruntime` 3 s. `bp_infer.py` (bản gốc, không sửa) import cả `scipy.signal` và `scipy.stats` nên không nạp bớt được. Lúc chạy thật, model sẵn sàng sau ~16 s kể từ khi gateway bắt đầu (journal: 15.66 s → 31.78 s).

**Thay đổi:** `model_ai/bp_infer_service.py`: một luồng nền nạp trước `onnxruntime` trong lúc luồng chính nạp scipy, nên thời gian chờ đĩa của hai lần nạp chồng lên nhau. Nuốt lỗi import trong luồng nền; `BPEstimator` vẫn import lại nên lỗi thật vẫn hiện đúng chỗ như trước. Không đụng `bp_infer.py` và `models/` (bản gốc).

**Kết quả:** đo riêng import: tuần tự 18.4 / 17.3 s, song song 16.6 / 15.3 s. `bp_infer_service.py --selftest` (đầy đủ hơn, có tạo phiên onnxruntime): trước 36.8 / 27.1 s, sau 25.0 / 21.6 s; kết quả đầu ra giống hệt (`118.0 63.8 population`) nên không đổi số học.

**Giới hạn trung thực:** đây chỉ rút ngắn nạp model, không phải độ trễ từ lúc bật tới lúc có số. Phần lớn độ trễ đó mang tính cấu trúc: cần 2 cửa sổ 10 s (khối sạch đầu đặt điểm hiệu chuẩn, khối sau mới ra số) cộng với việc PPG bị loại khi chất lượng thấp (đã quan sát tới ~74 s). Chưa chạy `tests/python/test_bp_model.py` (quá 180 s trên máy này khi đang tải). Số đo lúc máy bận, chưa lặp lại khi tắt phiên Claude. Chưa commit; muốn đưa lên bản chạy cần commit và `scripts/mode.sh release`.

**Tác động:** không đổi mô hình hay kết quả. Độ chính xác không đổi (SBP MAE 9.0 mmHg, chưa đạt AAMI/ISO 81060-2 ≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-12-23 · Nối mô hình mới cần cả ECG và PPG (`model_ai/`, bản 61)

**Lý do:** Bạn thay mô hình trong `model_ai/` và yêu cầu sửa cách thu tín hiệu, đưa input vào và lấy output ra, **không thay đổi mô hình**. Bốn file `61_siamese_r_encoder/head/config_2026-12-04` và `intervals.json` giữ nguyên từng byte.

**Khác biệt so với mô hình trước:** cần ECG **và** PPG (trước chỉ PPG); lọc pha 0 cần thêm 10 s trước và 1 s sau cửa sổ 10 s; PPG phải làm trễ 0.448 s; bắt buộc có số cuff (không còn chế độ trung bình dân số); trả thêm khoảng 90 %.

**Thay đổi:**

- `model_ai/`: thêm phần tiền xử lý đi cùng mô hình (`preprocess.py`, `sqi.py`, `rpeak_channel.py`, `runtime.py`, `stream.py`, `device.json`), chép nguyên từ `~/deploy_v4`. `bp_infer_service.py` viết lại để nối gói này với gateway. `README.md` mới mô tả đầu vào, đầu ra và sai số.
- Đưa input vào: mỗi 10 s gateway gửi một đoạn liền mạch 22 s (2750 mẫu thô) kèm thời điểm của mẫu cuối. Mỗi đoạn tự đủ dữ liệu, nên bỏ một cửa sổ hay mất mẫu không làm hai đoạn rời nhau bị ghép lại. Giao thức có nhãn `BPW2`: gateway và service khác phiên bản thì dừng với thông báo thay vì đọc nhầm nhau.
- Lấy output ra: service trả SBP, DBP, nửa độ rộng khoảng 90 % và trạng thái; terminal in cả khoảng 90 %. Cơ sở dữ liệu giữ nguyên cấu trúc.
- Không đủ điều kiện thì không có số, kèm lý do: tín hiệu xấu (nêu rõ kiểm tra nào hỏng), chưa có số cuff, đang hiệu chuẩn, cuff quá 240 phút, kết quả vô lý. OLED hiện `NO RESULT` và việc cần làm (`check electrodes`, `check PPG sensor`, ...) khi chưa có số nào.
- Service dừng ngay lúc khởi động nếu thư mục có nhiều hơn một bộ mô hình, thiếu `device.json`, số cuff vô lý hoặc chỉ có một nửa.
- `blood_pressure`: bỏ `--device-offset` (tính cho mô hình cũ); báo rõ khi thiếu `--calib` hoặc dùng `--iio` (chỉ có PPG) thì không có SBP/DBP. `scripts/build.sh` và `blood_pressure` tìm `.venv/bin/python` trước.
- Test: `test_bp_model.py` viết lại (67 phép kiểm), `test_gateway_windows.py` mới (32 phép kiểm, dùng mô hình giả để xem gateway gửi đúng mẫu nào).

**Kiểm tra:** service cho kết quả giống hệt lớp `StreamingBP` của gói mô hình chạy liên tục trên 10 cửa sổ. Cảm biến giả lập: số đầu tiên sau ~35 s. Cảm biến và OLED thật chạy 50 s: 4625 mẫu ở 125.00 Hz, cả 3 cửa sổ bị từ chối vì ECG và PPG đều không đạt, OLED báo đúng như vậy.

**Chưa kiểm chứng:** chưa chạy trực tiếp trên người với tín hiệu sạch (gateway + cảm biến thật ra số); mới chạy service trên các bản ghi thật, xem mục "Đo mô hình trên chính cảm biến này" bên dưới.

**Tác động:** số đầu tiên cần khoảng 32 s tín hiệu sạch (trước ~20 s). Một lần đo cuff: SBP / DBP MAE 9.0 / 5.6 mmHg đến 15 phút, 10.4 / 6.4 đến 30 phút, 11.5 / 6.9 đến 1 giờ, 11.8 / 6.9 đến 2 giờ, 12.8 / 7.2 đến 4 giờ. Chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-23 · Giữ đúng trục thời gian giữa các mẫu ECG và PPG

**Lý do:** mô hình mới dùng khoảng thời gian từ đỉnh R của ECG tới sóng PPG. Trước đây, mỗi lần `bin/sensor` bị chậm (ví dụ OLED chiếm bus I2C) thì lịch lấy mẫu dời đi mà không báo: tốc độ thật 124.4–124.8 Hz nhưng ghi là 125 Hz.

**Thay đổi:**

- `sensor_client_common.c`: chậm dưới 200 ms (`BP_STALL_LIMIT_SAMPLES`) thì đuổi kịp lịch cũ; chậm hơn thì gửi `GAP` và bắt đầu lịch mới. Áp dụng cho mọi chương trình đọc cảm biến.
- `worker_threads.c`: gateway tự thêm một `GAP` ở dữ liệu đầu tiên của mỗi kết nối và bỏ dòng dở dang khi mất kết nối.
- `tests/c/test_sensor_pace.c` mới.

**Đính chính mục 2026-11-25 "Cảm biến chết lúc khởi động sớm":** mục đó ghi rằng gateway "bỏ cửa sổ đang dở khi mất kết nối, ... không ra số sai". **Điều này sai.** Kiểm tra trên code cũ cho thấy khi cảm biến khởi động lại, gateway ghép mẫu mới vào cửa sổ đang dở, nên một cửa sổ "10 s" có thể chứa hai đoạn cách nhau vài giây mà không có cảnh báo. Lỗi còn trong bản đang chạy ở `~/bp-deploy` cho đến khi deploy bản này.

**Kiểm tra:** `bin/sensor` với ADS1115 thật: 125.00 Hz trong 20 s; dừng tiến trình 100 ms thì đuổi kịp, không có `GAP`; dừng 400 ms thì có đúng 1 `GAP`. Ảnh hưởng của một lần chậm lên SBP dự đoán, tính trên 14 bản ghi thật / 56 cửa sổ (trung vị / p90, mmHg):

| Một lần chậm | Lịch cũ (dời lịch) | Lịch mới (đuổi kịp) |
|---|---|---|
| 40 ms | 0.7 / 2.5 | 0.2 / 0.8 |
| 70 ms | 0.9 / 2.8 | 0.5 / 1.9 |
| 120 ms | 1.0 / 2.2 | 0.8 / 2.6 |
| 200 ms | 1.2 / 3.1 | 1.2 / 2.8 |

Lịch mới tốt hơn khi chậm ngắn (lần chậm nhất đo được trong 9 phút chạy có OLED là 68 ms); từ 120 ms trở lên hai cách gần như nhau.

**Tác động:** mẫu lưu trong cơ sở dữ liệu đúng 125 Hz hơn. Đây là độ ổn định của số dự đoán, không phải độ chính xác: sai số vẫn là 9.0–12.8 mmHg, chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-12-23 · Khởi động: tắt dịch vụ thừa, mục tiêu dưới 10 s từ lúc cấp điện

**Lý do:** Bạn muốn tắt các dịch vụ không cần thiết và từ lúc bật máy đến lúc bắt đầu chạy phải dưới 10 s. "Bắt đầu chạy" ở đây là lúc lấy mẫu đầu tiên; số SBP/DBP đầu tiên vẫn cần thêm khoảng 32 s tín hiệu sạch.

**Số đo lần khởi động hiện tại (giây sau khi kernel bắt đầu):** systemd 6.7, dịch vụ đầu tiên 11.3, lấy mẫu 17.2. Phần firmware trước kernel chưa đo được vì cần `sudo`; theo tài liệu của Raspberry Pi cho dòng chip này thì khoảng 7 s.

**Thay đổi:**

| Việc | Vì sao nhanh hơn |
|---|---|
| `bp-monitor` chỉ chờ phân vùng gốc ghi được | Trước đó chờ mọi phân vùng, swap và udev |
| `bp-monitor-prepare` (`scripts/boot_prepare.sh`, mới) đặt xung nhịp CPU, bật bus I2C, hiện màn hình khởi động trên OLED và chờ ADS1115 | Chạy song song với bước kiểm tra ổ đĩa thay vì nối tiếp |
| Lưu lại cách chia swap | Mỗi lần bật máy hệ thống tính lại bằng Python; mọi dịch vụ phải chờ 2–3 s. Swap giữ nguyên |
| Không dùng initramfs, kernel không nén | Kernel tự gắn được thẻ SD; firmware giải nén chậm |
| Không dò camera, màn DSI, HAT | Bỏ các bước dò của firmware |
| `blood_pressure` dò cổng của gateway mỗi 20 ms thay vì 200 ms | Bớt tối đa 0.2 s |

- Dịch vụ tắt thêm: in ấn (`cups`), ổ mạng NFS, màn hình splash (`plymouth-start`; giữ `plymouth-quit` vì initramfs cũng khởi động splash và cần nó để kết thúc), cập nhật EEPROM (chỉ Pi 4/5), hai bài kiểm tra đồ hoạ, `e2scrub`, các hẹn giờ `apt` và `man-db`, và cấu hình bàn phím console (chỉ khi bàn phím là US). Đã tắt từ trước: `wayvnc`, `NetworkManager-wait-online`, `cloud-init`. Không đụng ssh, NetworkManager, `wpa_supplicant`, bước kiểm tra phân vùng gốc và cổng serial qua USB.
- `scripts/boot_speed.sh` viết lại, có `apply`, `confirm`, `status`, `revert`. File khởi động mới được **chạy thử một lần** bằng cơ chế `tryboot` của Raspberry Pi; `config.txt` chỉ đổi khi chạy `confirm` trong chính lần khởi động thử đó. Nếu lần thử hỏng, rút điện rồi cắm lại là máy lên bằng file cũ.
- `scripts/install_service.sh`: thêm `refresh` (viết lại service đã cài, giữ người dùng, thư mục, biến môi trường và số cuff).

**Kiểm tra (chưa có gì được cài vào hệ thống):**

- `tests/integration/test_boot_speed.sh` (mới, 99 phép kiểm) chạy cả bốn lệnh trên một bản sao giả của hệ thống; bốn bản script cố ý làm hỏng đều bị phát hiện.
- Chạy `apply` trên bản sao của `config.txt`, `cmdline.txt`, kernel và service thật: chỉ các dòng dự kiến thay đổi. Mọi driver cần để gắn thẻ SD (`sdhost-bcm2835`, DMA, xung nhịp, GPIO, ext4) đều nằm sẵn trong kernel. `systemd-analyze verify` sạch.
- Cách chia swap lưu lại giống hệt bản hệ thống đang dùng; 0.08 s so với 2.9 s khi tính bằng Python.
- Bước chuẩn bị chạy trên phần cứng thật mất 0.17–0.35 s. Khi thử lần đầu, gửi cả màn hình trong một lệnh `i2ctransfer` làm treo bus I2C; đã khôi phục ngay, ADS1115 đọc lại bình thường, và script nay gửi từng gói riêng (3 lần chạy liên tiếp không lỗi).
- Bộ test đầy đủ: 16/16 đạt.

**Chưa kiểm chứng:** chưa chạy `apply` thật và chưa khởi động lại, vì cần `sudo` và khởi động lại sẽ ngắt phiên làm việc. Ước tính lấy mẫu ở giây 5.7–6.4 sau khi kernel bắt đầu, tức khoảng **9–10.5 s sau khi cấp điện: sát mục tiêu, chưa chắc đạt**. `confirm` in bảng trước/sau và lưu các bước còn chậm.

**Đánh đổi:** không tự nhận camera và màn DSI; HDMI chỉ có hình sau khi kernel nạp driver; không in ấn, không gắn ổ NFS, không tự làm mới danh sách gói `apt`. Sau khi cập nhật kernel máy vẫn khởi động được nhưng chậm hơn, cần chạy lại `apply`. `revert` trả mọi thứ về như cũ.

**Tác động:** không đổi mô hình hay kết quả. Sai số vẫn là 9.0–12.8 mmHg, chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); không phải thiết bị đo huyết áp.

### 2026-12-23 · Đo mô hình trên chính cảm biến này: chưa hơn việc lặp lại số cuff

**Lý do:** tài liệu ghi mô hình "chưa kiểm chứng trên cảm biến này", nhưng trên máy đã có 49 phiên của nhóm phát triển thu bằng `bin/sensor` từ 2026-12-06, có số đo cuff. Mô hình có từ 2026-12-04 nên không được huấn luyện trên các phiên này.

**Cách đo:** phiên của T006–T060 (nhóm test khoá không có phiên nào và không đụng tới; T001–T005 bị loại vì hằng số trễ PPG được ước lượng từ đó). Mỗi phiên: lấy lần đo cuff đầu làm mốc, gửi các đoạn 22 s qua `bp_infer_service.py` như gateway, rồi so trung bình của các cửa sổ trong 30 s trước mỗi lần bơm sau đó với số cuff của lần đó. Mô hình cũ chạy trên cùng các cửa sổ. Khoảng tin cậy 95 % tính theo người.

**Kết quả (47 người, 92 lần đo, 2–13 phút sau lần đo đầu; 90 lần ngồi yên, 1 lần đứng, 1 lần sau khi giậm chân):**

| Cách ước lượng | SBP MAE | DBP MAE |
|---|---|---|
| Chỉ lặp lại số cuff | 6.5 [4.8 – 8.4] | 3.3 [2.6 – 4.1] |
| Mô hình PPG-only cũ | 7.7 [6.2 – 9.5] | 4.2 [3.5 – 5.1] |
| Mô hình ECG + PPG mới | 8.2 [6.3 – 10.3] | 4.1 [3.4 – 5.0] |

- Mô hình mới kém hơn việc lặp lại số cuff: SBP +1.7 [0.3 – 3.4], DBP +0.8 [0.1 – 1.5] mmHg.
- Mới so với cũ: không thấy khác biệt, SBP +0.5 [−0.7 – 1.6], DBP −0.1 [−0.8 – 0.4] mmHg.
- Tương quan giữa thay đổi đoán và thay đổi thật: 0.12 (SBP), 0.23 (DBP). Trong 19 lần SBP thật đổi từ 10 mmHg trở lên, mô hình đoán đúng chiều 53 %, ngang với đoán ngẫu nhiên.
- Khoảng 90 % chứa 91 % số đo SBP, 98 % số đo DBP. Kiểm tra tín hiệu cho qua 172/179 cửa sổ.
- Lấy mốc ngay trước khi bơm cuff thay vì ngay sau đó: SBP 8.0 mmHg, kết luận không đổi.

**Giới hạn:** ngồi yên trong 13 phút nên huyết áp thật ít đổi, và chênh lệch giữa hai lần đo có cả sai số của máy đo cuff. Kết quả không cho biết mô hình có theo được thay đổi lớn hay không (O25). Script chấm điểm chỉ dùng một lần, không lưu trong repo; công cụ chính thức là `evaluate_sessions.py` của gói v4, cũng in cột so với lần cuff trước.

**Phát hiện thêm:** hai file phiên làm `evaluate_sessions.py` dừng giữa chừng: T052 (đã được lưu lại bằng phần mềm bảng tính nên dòng đầu bị tách cột) và T053 (dòng cuối toàn byte 0). Tôi không sửa hai file này; T052 không có trong kết quả trên.

**Tác động:** không đổi mã. Cập nhật README, `model_ai/README.md`, `CLAUDE.md`. Chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Tối ưu thêm: khởi động, RAM và ghi thẻ SD

**Lý do:** Bạn hỏi còn tối ưu được gì không, rồi đồng ý làm các mục đề nghị. Không tắt USB, vì cổng serial qua cáp USB là đường vào dự phòng khi mất Wi-Fi.

**Số đo trước khi sửa** (bản đang cài ở `~/bp-deploy`; máy ở cấu hình khởi động gốc vì `revert` đã chạy lúc 23:56 ngày 2026-12-23):

| Chỗ | Số đo |
|---|---|
| Từ lúc kernel chạy đến mẫu đầu tiên | 29.4 s: kernel và initramfs 5.3, systemd tính swap và đọc cấu hình 4.7, ổ đĩa và swap 3.8, cloud-init 5.4, NetworkManager 6.7, wayvnc 3.0, monitor 0.5 |
| Khoảng dừng trong kernel | 1.15 s ở phần tracing, 0.53 s trước driver USB |
| Ghi thẻ SD | 133 KB/s (khoảng 11 GB/ngày) cho 4.8 KB/s dữ liệu |
| RAM | Linux thấy 415 MB, firmware giữ 64 MB |
| CPU | 8.4 % của một nhân cho cả bốn tiến trình: không cần tối ưu |
| Nhịp lấy mẫu | 356 998 mẫu, trung vị 8.00 ms, 99.9 % dưới 12.5 ms, dài nhất 25 ms: không cần tối ưu |

Lần khởi động thử lúc 23:52 chạy được, nhưng ước tính 9–10.5 s ở mục "Khởi động" ngày 2026-12-23 có lẽ quá lạc quan (O24). Lần bật máy sau `revert` chậm hơn trước (29.4 so với 17.2 s) vì `revert` bỏ luôn cả lần tối ưu đầu tiên; nay script và README nói rõ điều này.

**Thay đổi:**

- `scripts/boot_speed.sh`:
  - Tham số kernel `initcall_blacklist=trace_eval_init`, bỏ khoảng dừng 1.15 s. Kernel 6.18.50 điền tên cho các file tracing ở chế độ nền và giữ khoá `event_mutex`; bước `init_kprobe_trace` chờ khoá đó dù không có gì để làm. Kernel đã sửa lỗi này ngày 2026-11-30 (["tracing: skip boot kprobe setup when no events were requested"](https://github.com/raspberrypi/linux/commit/31c378b8ef)). Với tham số này tracing vẫn dùng được, chỉ hiện số thay cho một số tên.
  - `gpu_mem=16` (thay vì 64): Linux có thêm 48 MB và firmware nạp bản nhỏ. Không thêm nếu thiếu `start_cd.elf`; `confirm` chỉ giữ nếu firmware thật sự dùng nó trong lần thử.
  - Tắt tự đăng nhập trên màn hình HDMI và các dịch vụ âm thanh của phiên người dùng: khoảng 23 MB RAM.
  - `revert` giữ lại số đo. `confirm` lưu thêm nhật ký kernel và systemd của lần thử, `apply` lưu nhật ký firmware (bản firmware nhỏ không ghi nhật ký). `status` in RAM Linux dùng được.
- `src/core/database.c`: `DB_BATCH_SIZE` 13 → 250 (2 s). Con số 13 chọn cho GUI (#29), nay đã bỏ. Biên dịch sẽ báo lỗi nếu lô dài quá 3 s, vì OLED coi 5 s không có mẫu mới là cảm biến đã dừng.
- README (trước đó ghi 125 mẫu mỗi lô trong khi mã là 13), `CLAUDE.md`.

**Kiểm tra:**

- 16/16 test đạt, chạy trong lúc monitor đang đo thật; phiên đó không có khoảng hở nào quá 50 ms.
- `test_boot_speed` tăng từ 99 lên 134 phép kiểm; bốn bản script cố ý làm hỏng đều bị phát hiện.
- Trên bản sao `config.txt` và `cmdline.txt` thật: chỉ các dòng dự kiến thay đổi, và bỏ thay đổi thì về đúng từng byte.
- Gateway cũ và mới chạy song song 30 s với cảm biến giả lập: ghi 133 và 15 KB/s.

**Chưa kiểm chứng:** chưa chạy `apply` bản này trên máy thật. Thời gian giảm được (khoảng 1 s) và 48 MB RAM là dự kiến, và vẫn chưa chắc xuống dưới 10 s.

**Đánh đổi:** mất điện đột ngột thì mất tối đa 2 s dữ liệu cuối (trước là 0.1 s); số SBP/DBP vẫn được ghi ngay. Cắm màn hình HDMI thì phải đăng nhập. Không có âm thanh, giải mã video phần cứng và 3D của firmware.

**Tác động:** không đổi mô hình hay kết quả. Khi ngồi yên, mô hình vẫn sai nhiều hơn việc lặp lại số cuff (SBP MAE 8.2 so với 6.5 mmHg), chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Phát hành v1.0.0

**Lý do:** Bạn yêu cầu commit và đánh tag release.

**Nội dung:** tag `v1.0.0` trên nhánh `feat/oled`, là tag đầu tiên của repo và lấy theo `VERSION 1.0.0` trong `CMakeLists.txt`. Bản này gồm các mục ngày 2026-12-23 và 2026-12-24 ở trên: mô hình ECG + PPG, giữ đúng trục thời gian, khởi động, RAM và ghi thẻ SD. Nhánh `main` không đổi.

**Kiểm tra:**

- Xuất đúng nội dung git sẽ chứa ra một thư mục trống, build release và chạy test ở đó: 16/16 đạt.
- Bốn file mô hình trong git giống gói mô hình gốc từng byte.
- Không có dữ liệu người đo hay thông tin đăng nhập trong commit. Mã định danh thẻ SD thật trong `test_boot_speed.sh` đã thay bằng mã giả.

**Chưa làm:** chưa cài bản này lên máy (`scripts/mode.sh release`) và chưa khởi động thử với script mới (O24).

**Tác động:** không đổi mô hình hay kết quả. Khi ngồi yên, mô hình vẫn sai nhiều hơn việc lặp lại số cuff (SBP MAE 8.2 so với 6.5 mmHg), chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Lệnh ngắn để đổi số cuff, và file gom các lệnh

**Lý do:** Bạn hỏi có phải số cuff cố định là 118/76 không, rồi đồng ý thêm một lệnh ngắn để đổi, và muốn có một file chứa các lệnh cần dùng. Số 118/76 không nằm trong mô hình: nó được lưu trong service đã cài và dùng lại ở mỗi lần bật máy. Trước đây muốn đổi phải cài lại service từ `~/bp-deploy` với `--python`. Thiếu `--python` thì máy chỉ ghi tín hiệu, không ra SBP/DBP; chạy từ thư mục khác thì service chuyển sang dùng bản đang phát triển.

**Thay đổi:**

- `scripts/cuff.sh S/D` (mới): chỉ thay số cuff trong service đã cài rồi khởi động lại nó, vì mô hình coi lúc khởi động là lúc đo cuff. Vì vậy lệnh khởi động lại cả khi số không đổi. Chạy từ thư mục nào cũng được, tự hỏi mật khẩu `sudo`. Không có tham số thì in số đang lưu.
- Số không thể đúng (ngoài 50–260 / 25–160, hoặc gõ ngược SBP và DBP) bị từ chối trước khi đụng tới service. Giới hạn này giống của gói mô hình; test sẽ báo nếu hai bên lệch nhau.
- Service đang dừng (ví dụ sau `scripts/mode.sh debug`) thì lệnh chỉ lưu số và cho biết cách bật lại, để không tranh cổng và cảm biến với bản đang debug.
- `docs/cac_lenh.md` (mới): đổi số cuff, cài bản mới, khởi động nhanh, xem tình trạng; mỗi lệnh ghi rõ lúc nào dùng. README, `CLAUDE.md` và `install_service.sh` trỏ tới lệnh mới. Cập nhật O16.
- `tests/integration/test_cuff.sh` (mới, 81 phép kiểm).

**Kiểm tra:** sáu bản cố ý làm hỏng đều bị test phát hiện. Trên bản sao của service đang cài trên máy: chỉ đúng một dòng thay đổi, `systemd-analyze verify` không báo lỗi, và số mới còn nguyên sau khi `boot_speed.sh` viết lại service.

**Chưa kiểm chứng:** chưa chạy thật trên service của máy, vì cần `sudo` và sẽ ngắt phiên đang đo.

**Tác động:** không đổi mô hình. Lệnh không phát hiện được số gõ nhầm mà vẫn hợp lý (ví dụ 135 thành 125), nên nó in cả số cũ và số mới. Độ chính xác như cũ: chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg), khi ngồi yên còn kém việc lặp lại số cuff; chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Gộp mọi nhánh vào `main`

**Lý do:** Bạn yêu cầu gộp toàn bộ nhánh về `main` và xử lý conflict.

**Các nhánh:** `main`, `application`, `fix-file-hardware` và `feat/ppg-ecg` đã nằm trọn trong `feat/oled`, nên `main` chỉ việc tiến tới `feat/oled`. Chỉ `docs/filter-band-comments` có commit riêng (#32 và #33), và là lần gộp thật duy nhất.

**Conflict và cách xử lý:**

| File | Cách xử lý |
|---|---|
| `blood_pressure` | Giữ bản hiện tại, thêm `--serial` và `--baud`. Không đưa lại các tuỳ chọn của GUI và plot đã xoá ngày 2026-11-19. Cầu nối serial được tự khởi động lại như các cảm biến khác |
| `src/gateway/worker_threads.c` | Hai bên cùng sửa một chú thích. Giữ mô tả bộ lọc hiện tại, thêm ý của #32: mô hình không dùng tín hiệu đã lọc này |
| `src/bpmon_ml/preprocessing/filters.py` | Giữ nguyên việc đã xoá (2026-11-01); #32 chỉ sửa chú thích trong file này |
| `docs/bao_cao_thay_doi.md` | Giữ cả hai bên. #32 và #33 đặt đúng theo ngày; O23 của nhánh kia đổi thành O26 vì trùng số |

**Lỗi không hiện thành conflict:** #33 viết cho mô hình chỉ dùng PPG và gửi PPG thứ hai vào ô ECG. Mô hình hiện tại đọc ô đó như ECG thật. Thử với tín hiệu mô phỏng: PPG thứ hai **vẫn qua được kiểm tra chất lượng** và 7/8 cửa sổ ra số "calibrated", nhìn không khác gì đo thật. Vì vậy:

- `--serial` nay chỉ ghi tín hiệu. `blood_pressure` đặt `BP_NO_ECG=1`, service từ chối mọi cửa sổ, terminal báo rõ và OLED hiện `No ECG signal / recording only`.
- Chú thích trong `tools/serial_bridge.py` và `firmware/esp32_ppg` sửa theo. Rút cáp USB thì cầu nối báo một dòng thay vì in cả traceback mỗi 3 s.
- `tests/integration/test_serial_mode.py` (mới): cổng serial giả, gateway và mô hình thật. `test_bp_model.py` thêm phép kiểm cho cả hai chiều: không chặn thì ra số, chặn thì không.

**Kiểm tra:** xuất nội dung sau khi gộp ra một thư mục trống, build release và chạy test ở đó: 19/19 đạt. Bản `blood_pressure` cố ý gỡ phần chặn cho ra ngay "SBP=119.2 (calibrated)" từ hai tín hiệu PPG, và test mới bắt được. Bốn file mô hình không đổi. Nhật ký của cả hai bên còn đủ, chỉ thêm ghi chú số O26 vào #33.

**Chưa kiểm chứng:** chưa chạy với ESP32 thật và sketch chưa được biên dịch (O26). Các nhánh cũ vẫn còn, không xoá nhánh nào.

**Tác động:** không đổi mô hình hay kết quả của đường đo ECG + PPG. Độ chính xác như cũ: SBP MAE 9.0–12.8 mmHg, khi ngồi yên 8.2 so với 6.5 mmHg của việc lặp lại số cuff, chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Layer Yocto cho Raspberry Pi Zero 2 W

**Lý do:** Bạn yêu cầu một `meta-blood-pressure` để build image Yocto cho Pi Zero 2 W.

**Thay đổi:** thư mục mới `meta-blood-pressure/` (Yocto scarthgap 5.0 LTS, máy `raspberrypi0-2w-64`), hướng dẫn trong `meta-blood-pressure/README.md`. Không sửa code C, Python hay mô hình; recipe lấy ứng dụng ở tag `v1.0.0`.

- `blood-pressure-image`: ứng dụng, Wi-Fi, SSH chỉ bằng khoá (không có mật khẩu root), service tự chạy khi bật máy.
- scarthgap không có scipy và onnxruntime, nên layer cài wheel aarch64 từ PyPI (scipy 1.15.3, onnxruntime 1.23.2), có SHA-256. Chỉ dùng được với Python 3.12.
- `bp-cuff S/D`: nhập số cuff. **Khác bản trên Raspberry Pi OS:** số này chỉ dùng cho một lần chạy và bị xoá khi máy khởi động lại hay service chạy lại, nên số cũ không bị coi là vừa đo (lỗi của O16 không có ở đây). Đổi lại, mỗi lần bật máy phải nhập số mới mới có SBP/DBP.
- `tools/oled_display.py` tìm font ở `truetype/dejavu/`, Yocto cài ở `truetype/`. Không xử lý thì chương trình lặng lẽ dùng font mặc định rất nhỏ; recipe thêm liên kết cho đúng chỗ.

**Kiểm tra:**

- `bitbake -n blood-pressure-image` với các layer scarthgap thật: đủ toàn bộ tác vụ, không thiếu recipe nào.
- bitbake tải, kiểm checksum và giải nén được cả ba recipe. Hàm `do_install` của từng recipe chạy đúng khi gọi trực tiếp.
- Trên rootfs arm64 giả lập CPU Cortex-A53 (Ubuntu 24.04: cùng Python 3.12, glibc 2.39, numpy 1.26.4): chạy `--sim` dưới user `bpmon`. Có số cuff thì ra 4 ước lượng; không có thì 0 ước lượng và báo lý do. Cả hai đều xuất phiên ra `sessions/`.

**Chưa kiểm chứng:** chưa build được image hoàn chỉnh, vì mạng của môi trường làm việc chặn các máy chủ chứa mã nguồn gcc, glibc... Vì vậy bước đóng gói (package QA) của các recipe và image trên Pi thật đều chưa chạy (O27).

**Tác động:** không đổi mô hình hay độ chính xác: SBP MAE 9.0–12.8 mmHg, khi ngồi yên 8.2 so với 6.5 mmHg của việc lặp lại số cuff, chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Image Yocto lưu số cuff như bản trên Raspberry Pi OS

**Lý do:** Bạn yêu cầu, để bật máy là có SBP/DBP mà không phải SSH vào nhập lại số cuff. Thay cho cách làm "một lần chạy" ở mục trước.

**Thay đổi:** `bp-cuff S/D` lưu số vào `/etc/bp-monitor.calib` thay vì `/run`, và service không còn xoá số khi dừng. Service đang dừng thì lệnh chỉ lưu số, giống `scripts/cuff.sh`. File được ghi rồi đổi tên và `sync`, để rút điện giữa chừng không làm hỏng số đang lưu. Image mới ghi vẫn chưa có số nào, không đặt sẵn 118/76.

**Kiểm tra:** chạy `bp-cuff` với `systemctl` giả (lưu, xem, đổi số, số sai, service đang dừng, service không khởi động lại được) và `systemd-analyze verify`. Chưa chạy trên Pi thật (O27).

**Tác động:** hạn chế của O16 nay có cả ở image này: số cũ, hay số của người khác, được coi như vừa đo ở mỗi lần bật máy, làm lệch kết quả mà OLED không báo; cảnh báo 30 phút và giới hạn 240 phút đều đếm từ lúc bật máy. Cần nhập số mới trước mỗi phiên. Độ chính xác của mô hình không đổi: SBP MAE 9.0–12.8 mmHg, khi ngồi yên 8.2 so với 6.5 mmHg của việc lặp lại số cuff, chưa đạt AAMI/ISO 81060-2 (≤ 5 mmHg); chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Image Yocto: vào Pi bằng cáp USB, không cần Wi-Fi

**Lý do:** Bạn debug bằng USB và không muốn nối Wi-Fi.

**Thay đổi:** recipe mới `bp-usb-console`: Pi hiện trên máy tính như một cổng nối tiếp (`g_serial`, `ttyGS0`), tự đăng nhập root. Bật bằng `ENABLE_DWC2_PERIPHERAL = "1"`, là mặc định trong `local.conf` mẫu. Wi-Fi và khoá SSH thành tuỳ chọn. udev khởi động phần đăng nhập khi cổng xuất hiện, vì bật theo cách thông thường thì nó bị bỏ qua nếu driver USB chưa sẵn sàng.

**Bảo mật:** không có mật khẩu qua cáp USB; ai cắm được cáp cũng vào được bằng quyền root.

**Kiểm tra:** `bitbake -n` với image có tuỳ chọn này (tắt đi thì recipe không vào image, và bitbake cảnh báo nếu cũng không có Wi-Fi), chạy `do_install`, `systemd-analyze verify`, `udevadm verify`; kernel 6.6 của Pi có sẵn `dwc2` và `g_serial`. Chưa thử với cáp và Pi thật (O27).

**Tác động:** không đổi mô hình hay kết quả đo; vẫn chỉ dùng cho giáo dục/nghiên cứu, không phải thiết bị đo huyết áp.

### 2026-12-24 · Layer Yocto: sửa lỗi build `pseudo` trên Ubuntu 20.04

**Lý do:** Lần build đầu tiên của bạn (server Ubuntu 20.04) dừng ở `pseudo-native`: `conflicting types for 'wrap_open_tree_attr'`. pseudo 1.9.12 dùng `struct mount_attr` mà không khai báo; header của kernel cũ hơn 5.12 cũng không có.

**Thay đổi:** `recipes-devtools/pseudo/pseudo_git.bbappend` thêm một dòng khai báo `struct mount_attr;`. Nếu mã nguồn pseudo đổi khiến không chèn được thì build dừng và báo rõ.

**Kiểm tra:** đoạn C rút gọn từ log cho ra đúng hai kiểu lỗi đó, và hết lỗi khi có khai báo, cả với header mới. Lệnh `sed` chèn đúng chỗ trong mã nguồn pseudo 1.9.0 của Ubuntu; bitbake nhận bbappend. Chưa biên dịch được pseudo 1.9.12 ở đây vì mạng chặn máy chủ của Yocto.

**Tác động:** chỉ ảnh hưởng công cụ trên máy build, không đổi ứng dụng, mô hình hay kết quả đo.
