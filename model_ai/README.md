# Gói deploy: ước lượng SBP/DBP từ PPG (model A, ensemble 3 seed, ONNX)

Thư mục này **độc lập**, không cần repo train. Chép nguyên thư mục `deploy/` xuống board là chạy được.

```
deploy/
├── bp_infer.py            # tiền xử lý + SQI + suy luận ONNX + hiệu chuẩn cuff (streaming & CLI)
├── requirements.txt       # numpy, scipy, onnxruntime (+ pandas cho CLI)
├── models/
│   ├── n130/              # MẶC ĐỊNH: train trên SBP ≤ 130
│   │   ├── encoder.onnx   # 1.5 MB
│   │   ├── head.onnx      # 0.37 MB
│   │   └── conformal.json # bán kính khoảng 90% theo Δt kể từ lần hiệu chuẩn
│   └── full/              # train toàn dải SBP 70–220 (dùng khi người dùng có thể > 130)
└── example/               # 3 phút PPG cảm biến thật + 1 lần cuff
```

## Cài đặt trên board
Yêu cầu Linux có Python 3.8+ (ví dụ Raspberry Pi 4/5 64-bit, Jetson, các board ARM chạy Linux):
```
pip install -r requirements.txt
python bp_infer.py --ppg example/sample_ppg.csv --cuff example/sample_cuff.csv --out out.csv
```
- Trên PC (CPU, 1 luồng), mỗi khối 10 s xử lý mất khoảng **12 ms**. Board ARM chậm hơn nhiều lần nhưng vẫn
  dư so với nhịp 1 khối / 10 s.
- RAM cần khoảng 100 MB, chủ yếu cho onnxruntime và scipy.
- **Vi điều khiển** (ESP32, STM32…) không chạy được bản này: không có Python/onnxruntime, và model có LSTM.
  Muốn chạy trên MCU phải chuyển model sang TFLite Micro hoặc viết lại bằng C. Phương án thực tế: MCU chỉ
  đọc cảm biến rồi gửi PPG qua BLE/UART về điện thoại hoặc board Linux chạy gói này.

## Đặc tả đầu vào

| Mục | Yêu cầu |
|---|---|
| PPG | 1 kênh, PPG thô (chưa lọc), **125 Hz**. Tần số khác thì CLI tự resample; dùng `BPEstimator` thì gọi `to_125hz()` trước |
| Khối | 1250 mẫu = 10 s, liên tiếp, không chồng lấn |
| Cực tính | Đỉnh tâm thu hướng **lên**. Nếu cảm biến cho tín hiệu ngược (đỉnh hướng xuống) thì đổi dấu trước khi đưa vào; khi bị ngược, SQI sẽ loại phần lớn khối |
| Cuff | (t, SBP, DBP), t cùng đồng hồ với PPG. Đo ở **tay không đeo cảm biến PPG** |

## Dùng trong code (streaming)
```python
from bp_infer import BPEstimator
est = BPEstimator("models/n130")          # hoặc "models/full"

# mỗi lần đo cuff:
est.add_cuff(sbp=114, dbp=74, t_cuff=t_now)

# mỗi 10 s:
r = est.push_block(block_1250_samples, t_start)
if r["sqi_ok"]:
    print(r["sbp"], r["dbp"], r["sbp_lo"], r["sbp_hi"], r["mode"], r["canh_bao"])
```

Các trường kết quả `push_block` trả về:

| Trường | Ý nghĩa |
|---|---|
| `sqi_ok` | Khối có đạt chất lượng không. Khối kém thì không có trường `sbp`/`dbp` |
| `sbp`, `dbp` | Dự đoán, mmHg (trung bình ensemble 3 seed) |
| `*_lo`, `*_hi` | Khoảng 90% conformal, fit trên VAL |
| `*_sigma` | Độ bất định của ensemble |
| `mode` | `P3` = chưa hiệu chuẩn; `P4` = có mốc cuff |
| `dt_min` | Số phút kể từ lần hiệu chuẩn |
| `canh_bao` | Cảnh báo: chưa hiệu chuẩn / cuff ngoài phạm vi / quá 240 phút từ lần hiệu chuẩn |

**Cơ chế hiệu chuẩn:** sau khi gọi `add_cuff`, mốc được tạo từ 3 cửa sổ PPG đạt SQI gần thời điểm đo nhất,
trong phạm vi ±2 phút. Thường đó là 3 khối ngay trước lần đo, đã có sẵn trong bộ đệm. Nếu bộ đệm chưa đủ 3
khối, mốc chờ thêm các khối tiếp theo. Mốc chỉ áp dụng cho các khối đến sau nó (nhân quả). Mỗi lần đo cuff
mới sẽ thay mốc cũ.

## Độ chính xác kỳ vọng
Số đo trên TEST VitalDB, người mới, SBP ≤ 130, đơn vị mmHg:

| Hiệu chuẩn | SBP MAE | DBP MAE |
|---|---|---|
| Không cuff (P3) | 8.8, nhưng gần như chỉ đoán mức trung bình dân số; **không dùng làm số đo** | 7.3 |
| 1 lần | 9.0 | 6.0 |
| Mỗi 60 phút | 7.7 | 5.1 |
| Mỗi 30 phút | 6.6 | 4.3 |

- SBP **không đạt** chuẩn AAMI (SD ≤ 8); DBP đạt khi có hiệu chuẩn.
- **Không phải thiết bị y tế.** Chỉ dùng cho nghiên cứu hoặc theo dõi xu hướng.

## Kiểm chứng
- ONNX khớp PyTorch, sai lệch tối đa 3e-5 mmHg trên 3000 cặp VAL.
- `bp_infer.py` khớp `predict.py` của repo (sai lệch < 1e-3 mmHg) khi không có cuff hoặc cuff ở đầu phiên:
  `python -m tests.test_deploy`.
- Khi có cuff giữa phiên, `bp_infer.py` lấy mốc từ các khối **trước** lúc đo (vì chạy streaming), còn
  `predict.py` (offline) lấy các khối gần nhất ở cả 2 phía. Trên phiên cảm biến 30 phút, cuff mỗi 5 phút,
  MAE SBP/DBP của `bp_infer.py` là 2.87/2.15, của `predict.py` là 2.62/1.89.
