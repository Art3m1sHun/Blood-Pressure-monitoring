# Mô hình ước lượng huyết áp từ ECG và PPG (bản 61, 2026-12-04)

> **Chỉ dùng cho giáo dục và nghiên cứu, không phải thiết bị đo huyết áp.** Với một lần đo cuff,
> sai số trung bình (MAE) của SBP là 9.0 mmHg trong 15 phút đầu và tăng dần đến 12.8 mmHg sau 2–4 giờ
> (đo trên dữ liệu huấn luyện, chia theo người; chưa có số trên tập test). AAMI/ISO 81060-2 yêu cầu sai
> số trung bình trong khoảng 5 mmHg. **Trên chính cảm biến này, ở người ngồi yên, mô hình sai nhiều hơn
> việc chỉ lặp lại số cuff**: xem [Trên cảm biến của máy này](#trên-cảm-biến-của-máy-này).

## Các file

| File | Vai trò |
|---|---|
| `61_siamese_r_encoder_2026-12-04.onnx`, `61_siamese_r_head_2026-12-04.onnx`, `61_siamese_r_config_2026-12-04.json` | Mô hình |
| `intervals.json` | Khoảng 90 % và sai số theo thời gian kể từ lần đo cuff |
| `preprocess.py`, `sqi.py`, `rpeak_channel.py`, `runtime.py`, `stream.py`, `device.json` | Tiền xử lý, kiểm tra tín hiệu và chạy mô hình; chép nguyên từ gói triển khai v4 |
| `bp_infer_service.py` | Phần nối với gateway. **Chỉ file này được sửa trong repo** |

## Đầu vào

Mô hình cần **cả ECG và PPG**, tín hiệu thô chưa lọc, 125 Hz, cùng một lần đo cuff.

Mỗi 10 s, gateway gửi một đoạn liền mạch 22 s (2750 mẫu):

```text
10 s trước đó | cửa sổ 10 s được tính | 1 s sau đó      + tối đa 1 s dự phòng cho độ trễ PPG
```

- Bộ lọc pha 0 cần phần trước và phần sau; chỉ cửa sổ 10 s ở giữa đi vào mô hình.
- Mỗi cửa sổ thành 3 kênh: ECG (0.5–40 Hz), PPG (0.5–8 Hz), mỗi kênh đưa về khoảng 0–1, và thời gian
  kể từ đỉnh R gần nhất.
- PPG được làm trễ 0.448 s (`device.json`) để khớp cách hai tín hiệu lệch nhau trong dữ liệu huấn luyện.
  Con số này ước lượng từ 4 bản ghi ngắn bằng chính `bin/sensor`, nên đổi thứ tự đọc ECG → PPG hoặc
  thời gian chờ trong `src/sensor/read_sensor.c` thì phải đo lại.
- Đoạn nào có lỗ hổng (`GAP`) thì gateway bỏ, không ghép hai đoạn rời nhau.

## Đầu ra

Mô hình dự đoán **mức thay đổi so với lần đo cuff**, rồi cộng vào số cuff. Mỗi cửa sổ cho SBP, DBP và
khoảng 90 %:

```text
SBP: 119.4 mmHg   DBP: 74.2 mmHg   (calibrated)   90% range: SBP 100-139, DBP 62-86
```

| Trạng thái | Nghĩa |
|---|---|
| `calibrated` | Có số cuff, đo chưa quá 30 phút |
| `calibrated_lowq` | Số cuff đã quá 30 phút; sai số lớn hơn |

Không có số khi:

| Thông báo (`ERR ...`, xem `gateway.log`) | Việc cần làm |
|---|---|
| `low signal quality: ecg_...` | Kiểm tra điện cực |
| `low signal quality: ppg_...` | Kiểm tra vị trí và áp lực của cảm biến PPG; nếu PPG bị ngược thì đặt `BP_PPG_INVERT=1` |
| `low signal quality: heart_rate_mismatch` | Nhịp tim từ ECG và PPG lệch nhau quá 15 nhịp/phút: giữ yên |
| `no cuff reading` | Chạy lại với `--calib SBP/DBP` |
| `calibrating` | Chờ: cửa sổ sạch đầu tiên làm mốc cho số cuff, cửa sổ sau đó mới ra số |
| `calibration failed` | Không có cửa sổ sạch trong 2 phút đầu, hoặc số cuff đã quá 240 phút: đo cuff rồi chạy lại |

Số đầu tiên cần khoảng 32 s tín hiệu sạch. Thời điểm đo cuff được tính là **lúc khởi động chương trình**,
nên chỉ dùng số vừa đo. Không có số cuff thì không có kết quả: mô hình này không có chế độ trung bình dân số.

## Độ chính xác

### Trên dữ liệu huấn luyện

Một lần đo cuff, cross-validation theo người (`intervals.json`):

| Thời gian kể từ lần đo cuff | SBP MAE | DBP MAE | Khoảng 90 % của SBP / DBP |
|---|---|---|---|
| đến 15 phút | 9.0 mmHg | 5.6 mmHg | ±20 / ±12 mmHg |
| 15–30 phút | 10.4 mmHg | 6.4 mmHg | ±23 / ±14 mmHg |
| 30–60 phút | 11.5 mmHg | 6.9 mmHg | ±25 / ±15 mmHg |
| 1–2 giờ | 11.8 mmHg | 6.9 mmHg | ±25 / ±14 mmHg |
| 2–4 giờ | 12.8 mmHg | 7.2 mmHg | ±27 / ±15 mmHg |

- Kênh đỉnh R gần như không đổi sai số: 8.10 mmHg so với 8.15 mmHg khi không có (đo lại cuff mỗi 30 phút).
- Nếu độ trễ ECG–PPG thật lệch 96 ms hoặc 192 ms so với 0.448 s thì SBP MAE tăng khoảng 0.13 hoặc 0.49 mmHg.

### Trên cảm biến của máy này

Đo ngày 2026-12-23 trên 47 người trong nhóm phát triển (T006–T060), thu bằng `bin/sensor`, ngồi yên. Mô
hình nhận một lần đo cuff rồi được so với 92 lần đo sau đó 2–13 phút. Tín hiệu đi qua đúng
`bp_infer_service.py`, như khi chạy thật:

| Cách ước lượng | SBP MAE [khoảng tin cậy 95 %] | DBP MAE [khoảng tin cậy 95 %] |
|---|---|---|
| Chỉ lặp lại số cuff, không dùng mô hình | 6.5 mmHg [4.8 – 8.4] | 3.3 mmHg [2.6 – 4.1] |
| Mô hình PPG-only trước đó | 7.7 mmHg [6.2 – 9.5] | 4.2 mmHg [3.5 – 5.1] |
| **Mô hình này** | **8.2 mmHg [6.3 – 10.3]** | **4.1 mmHg [3.4 – 5.0]** |

- **Mô hình kém hơn việc lặp lại số cuff**: SBP thêm 1.7 mmHg [0.3 – 3.4], DBP thêm 0.8 mmHg [0.1 – 1.5].
- So với mô hình trước, không thấy khác biệt: SBP +0.5 mmHg [−0.7 – 1.6], DBP −0.1 mmHg [−0.8 – 0.4].
- Mức thay đổi mô hình đoán gần như không đi theo thay đổi thật: hệ số tương quan 0.12 (SBP) và 0.23 (DBP).
- Khoảng 90 % chứa đúng 91 % số đo SBP và 98 % số đo DBP, tức là độ rộng của khoảng là hợp lý.
- Lấy cửa sổ mốc ngay trước khi bơm cuff thay vì ngay sau đó: SBP 8.0 mmHg, kết luận không đổi.

Khi ngồi yên, huyết áp ít thay đổi nên lặp lại số cuff là cách khó vượt qua. Phép đo này **không cho biết**
mô hình có theo được thay đổi lớn hay không; muốn biết cần các phiên có huyết áp thay đổi thật (đứng dậy, vận
động, hoặc kéo dài nhiều giờ).

## Kiểm tra

```bash
.venv/bin/python model_ai/bp_infer_service.py --selftest
```

```bash
ctest --test-dir build -R test_bp_model --output-on-failure
```

## Khi thay mô hình

Thư mục phải có đúng một file `*encoder*.onnx`, một `*head*.onnx` và một `*config*.json` cùng phiên bản;
nếu không, service dừng ngay với thông báo thay vì ghép nhầm. Thay cả các file tiền xử lý đi cùng, rồi chạy
bộ test: nó so độ dài đoạn tín hiệu trong `include/bpmon/config.h` với yêu cầu của `stream.py`.
