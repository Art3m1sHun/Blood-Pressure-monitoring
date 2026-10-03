# Rà soát GPIO/I2C, hiệu chuẩn (calibration), và bộ lọc tín hiệu

**Ngày:** 2026-08-27
**Phạm vi:** cấu hình phần cứng (GPIO/I2C tới ADS1115), bộ lọc ECG/PPG (C và
Python), và phương pháp hiệu chuẩn — đối chiếu với tài liệu ngành có trích
nguồn. Đây là tài liệu **rà soát + khuyến nghị, không sửa code.**

Companion: `docs/literature_review.md` (đã có nghiên cứu sâu về data leakage,
đánh giá calibration-based/-free, personalization — không lặp lại ở đây, chỉ
tham chiếu). Trích dẫn số dùng chung `docs/references.bib`, các entry mới bổ
sung ở cuối file đó, đánh số tiếp từ [14].

---

## 0. Tóm tắt cho người bận

| # | Phát hiện | Mức độ | Việc cần làm |
| --- | --- | --- | --- |
| 1 | Không có tài liệu wiring GPIO vật lý (SDA/SCL, ADDR, LO+/LO-) — đã gây sự cố thật (G2) | **Cao** | Viết sơ đồ đấu nối + ghi lại bước bật I2C |
| 2 | AD8232 có chân lead-off detect (LO+/LO-) nhưng phần mềm không đọc — dựa hoàn toàn vào suy luận SQI sau khi lọc | Trung bình | Cân nhắc đọc LO+/LO- qua GPIO digital-in để phát hiện tức thời, không cần đợi cửa sổ 10s |
| 3 | Bộ lọc hiện tại (Butterworth bậc 4, 0.5–40/0.5–8 Hz) nằm đúng trong dải "best practice" của tài liệu ngành | Xác nhận, không cần sửa | — |
| 4 | `butter()` phía Python tính lại hệ số mỗi cửa sổ (đã ghi nhận ở `report.txt` [C2], chưa sửa) | Thấp (hiệu năng, không phải độ chính xác) | Cache `(b,a)` theo `(lowcut,highcut,fs)` nếu cần tối ưu thêm |
| 5 | Calibration một điểm (delta-based) là chuẩn phổ biến nhất, nhưng có phương án one-point calibration dựa mô hình vật lý cho kết quả tốt hơn one-point tuyến tính đơn giản | Nghiên cứu để tham khảo | Không bắt buộc, ghi nhận cho giai đoạn cải tiến mô hình sau |
| 6 | Calibration suy giảm theo thời gian (drift) là hiện tượng đã được đo, không phải giả thuyết | Xác nhận rủi ro đã biết | Không có cuff định kỳ → không có cách tự phát hiện drift trong dự án hiện tại |

---

## 1. GPIO / I2C — rà soát cấu hình hiện tại

### 1.1 Không có GPIO thô nào được dùng

Toàn bộ giao tiếp cảm biến trong dự án đi qua I2C character device
(`/dev/i2c-1`), không có `libgpiod`/`RPi.GPIO`/`wiringPi` hay thao tác pin
trực tiếp nào trong repo (grep "gpio" toàn bộ mã nguồn: 0 kết quả). Đây là
điều hợp lý — ADS1115 là ADC nối I2C, không cần GPIO điều khiển riêng để đọc
dữ liệu.

Cấu hình I2C hiện tại, `src/sensor/read_sensor.c`:

```c
#define ADS1115_ADDR    0x48          // dòng 18
#define MUX_AIN0_GND    (4 << 12)     // dòng 23 — kênh ECG
#define MUX_AIN1_GND    (5 << 12)     // dòng 24 — kênh PPG
#define PGA_4_096V      (1 << 9)      // dòng 25 — full-scale ±4.096V
#define DR_860SPS       (7 << 5)      // dòng 27 — 860 samples/sec (ADC nội bộ)
#define COMP_DISABLE    (3)           // dòng 28 — tắt hẳn comparator/ALERT
```

`open("/dev/i2c-1", O_RDWR)` (dòng 116), `ioctl(i2c_fd, I2C_SLAVE, ADS1115_ADDR)`
(dòng 124), đọc kênh tại dòng 169-170. `COMP_DISABLE` xác nhận chân
ALERT/RDY của ADS1115 không được dùng — không có ngắt phần cứng nào báo dữ
liệu sẵn sàng, việc đọc là polling hoàn toàn (nhịp bởi `clock_nanosleep`
theo `BP_FS_HZ`, không phải bởi ADC).

### 1.2 Khoảng trống: không có tài liệu wiring vật lý nào

Repo chỉ ghi lại **cấu hình logic** (địa chỉ I2C, channel mux) ở
`README.md:94-96,388-389`. Không có ở bất kỳ đâu trong repo:

- Số chân GPIO vật lý (BCM) cho SDA/SCL trên Raspberry Pi.
- Cách chân `ADDR` của ADS1115 được nối (GND/VDD/SDA/SCL — quyết định địa chỉ
  I2C là `0x48`, `0x49`, `0x4A` hay `0x4B`; giá trị `0x48` ngụ ý ADDR nối GND,
  nhưng không có xác nhận bằng tài liệu, chỉ suy ra từ hằng số trong code).
- Bước bật I2C trên Raspberry Pi OS (`dtparam=i2c_arm=on` trong
  `/boot/config.txt`, hoặc `raspi-config`) — không có file cấu hình nào, không
  có overlay, không có ghi chú setup.
- Sơ đồ đấu nối AD8232 (front-end ECG) và module PPG vào ADS1115: cực tính,
  nguồn, và đặc biệt là **chân lead-off detect LO+/LO- của AD8232** — hai chân
  digital-output báo điện cực có tiếp xúc da hay không, tồn tại trên mọi
  breakout AD8232 tiêu chuẩn nhưng không xuất hiện ở bất kỳ đâu trong repo.

Đây không phải rủi ro lý thuyết. `report.txt` mục G2 (2026-08-13, hardware
thật) ghi nhận dây điện cực ECG đấu sai: 82,2% công suất kênh ECG rơi vào dải
15–40 Hz (nhiễu/EMG) thay vì dải QRS, biên độ ECG chỉ bằng 1/5 PPG (ngược với
AD8232 thật, thường ECG lớn hơn hoặc bằng PPG), và nhịp tim tính từ ECG lệch
2,9 lần so với PPG (138,8 vs 48,5 bpm) — hệ thống vẫn in ra "118-125/78 mmHg,
calibrated" một cách tự tin trước khi cổng chất lượng tín hiệu được thêm vào
(mục G3). Mục G4 của chính report.txt liệt kê 5 bước kiểm tra dây thủ công
(gel điện cực khô, vị trí RA/LA/RL, jack 3.5mm lỏng, **chân LO-/LO- của
AD8232**, dây tín hiệu chạy song song dây nguồn) — tức là đội ngũ đã biết
chân LO+/LO- tồn tại và có thể báo lỗi, nhưng chưa đưa vào phần mềm.

**Khuyến nghị (không triển khai trong tài liệu này):**
1. Viết một trang wiring vật lý (ảnh hoặc sơ đồ + bảng chân) — GPIO2(SDA)/
   GPIO3(SCL) → ADS1115, chân ADDR → GND, AIN0 → AD8232 output, AIN1 → PPG
   output, và ghi rõ bước `sudo raspi-config` bật I2C / dòng `dtparam` cần có
   trong `/boot/config.txt`.
2. Cân nhắc nối LO+/LO- của AD8232 vào hai chân GPIO digital-input còn trống
   của Pi, đọc trạng thái này song song với vòng lấy mẫu I2C. Đây là phát
   hiện lỗi tức thời (single-sample), nhanh hơn nhiều so với đợi đủ cửa sổ
   10s rồi suy luận qua tỉ lệ công suất tần số cao — bổ sung cho, không thay
   thế, cổng `assess_signal_quality` hiện có.

---

## 2. Bộ lọc — đối chiếu với tài liệu ngành

### 2.1 Hiện trạng

Bộ lọc built hiện tại, `src/dsp/signal_filter.c` (thay thế bản EMA hỏng và
bản `src/filter.c` cố định 250 Hz không còn dùng — xem `CLAUDE.md`):

- Cascade 4 biquad transposed-direct-form-II: 2 high-pass + 2 low-pass, hệ số
  Q theo Butterworth bậc 4 (`Q = 0.5412, 1.3066`), tạo băng thông:
  - **ECG: 0.5–40 Hz**
  - **PPG: 0.5–8 Hz**
  (`include/bpmon/config.h:22-26`, `BP_FS_HZ = 125 Hz`).
- Khớp chính xác với `butter(4, ...).filtfilt` phía
  `src/bpmon_ml/models/calib_residual.py::preprocess_signals` — bắt buộc, vì raw đi
  vào model còn bản lọc C chỉ dùng để lưu trữ/hiển thị (xem `CLAUDE.md`,
  "Raw goes to the model, filtered goes to storage").
- Test (`tests/c/test_signal_filter.c`) phủ: DC-rejection (hằng số 1.65V →
  output ≈0, sai số 1e-6), stopband (50Hz mains hum <1%, baseline wander
  0.05Hz <5%), -3dB tại corner, ổn định 10 phút với nhiễu ngẫu nhiên.

### 2.2 Đối chiếu tài liệu

**Băng ECG (0.5–40 Hz).** AHA khuyến nghị chính thức cho ECG lâm sàng 12-đạo
trình là 0,05–150 Hz [14]. Nhưng cho mục đích phát hiện QRS/thuật toán (đúng
mục đích của dự án này — HR, PAT, HRV chứ không phải đọc ST-segment lâm
sàng), 0,5–40 Hz là băng phổ biến và có bằng chứng thực nghiệm ủng hộ: một
nghiên cứu so sánh trực tiếp cắt tại 40 Hz và 150 Hz trên bệnh nhân thật cho
thấy cắt ở 40 Hz cho tỉ lệ tín hiệu "chất lượng tối ưu" cao hơn hẳn (93,4% so
với 54,6%) và tỉ lệ tín hiệu không đọc được thấp hơn hẳn (0,25% so với 4,80%)
[15]. **Kết luận: băng ECG hiện tại (0,5–40 Hz) đúng chuẩn cho mục đích phát
hiện nhịp, không phải một lựa chọn tuỳ tiện.**

**Băng PPG (0.5–8 Hz).** Khảo sát tài liệu cuffless-BP cho thấy băng PPG phổ
biến nhất là Butterworth bậc 3–4, cắt 0,5–8 Hz — đúng như cấu hình hiện tại.
Tuy nhiên, không có chuẩn hoá toàn ngành: dải low-cut trải từ 0–0,9 Hz và
high-cut từ 1,6–35 Hz tuỳ nghiên cứu, phần lớn paper không giải thích lý do
chọn cutoff [16].

**Bậc và loại filter.** Một nghiên cứu định lượng chuyên biệt so sánh 9 loại
filter × 10 bậc trên 219 đoạn PPG ngắn (được chuyên gia gán nhãn chất lượng),
dùng skewness làm chỉ số chất lượng (SQI) [17], kết luận rằng **Chebyshev
Type II cho cải thiện SQI tốt nhất**, nhỉnh hơn Butterworth (vốn được xem là
"gold standard" trong nghiên cứu đó) ở cùng bậc. Đây là điểm khác biệt duy
nhất giữa cấu hình hiện tại và "tối ưu tuyệt đối" theo tài liệu — Butterworth
bậc 4 là lựa chọn tốt và phổ biến, nhưng không phải lựa chọn có SQI cao nhất
được đo trong [17].

**Kết luận phần lọc.** Bộ lọc hiện tại (Butterworth bậc 4, TDF-II, băng
0,5–40/0,5–8 Hz) nằm đúng trong vùng "best practice" phổ biến nhất của tài
liệu ngành, có bằng chứng thực nghiệm hỗ trợ riêng cho băng ECG. Không có lý
do để thay đổi băng thông. Nếu muốn thử nghiệm thêm ngoài phạm vi báo cáo
này: Chebyshev Type II cho kênh PPG có bằng chứng SQI tốt hơn Butterworth
trong [17] — nhưng đổi loại filter phía C sẽ phá vỡ ràng buộc "khớp chính xác
với Python preprocess" (`CLAUDE.md`), nên chỉ đáng làm nếu đổi cả hai phía
đồng thời và đánh giá lại MAE, không phải một thay đổi độc lập.

Vấn đề hiệu năng đã biết, không phải độ chính xác (`report.txt` [C2]):
`butter()` phía Python được thiết kế lại (tính hệ số `b,a` từ đầu) ở mỗi lần
gọi `preprocess_signals` — 2 lần/cửa sổ 10s — dù bộ tham số `(lowcut, highcut,
fs)` không bao giờ đổi. Chưa sửa, vì chi phí thực tế nhỏ so với suy luận ONNX
và việc sửa sẽ động vào file gốc của bản train. Nếu tối ưu thêm: cache `(b,a)`
theo tham số.

---

## 3. Calibration — best practice cho từng tín hiệu

`docs/literature_review.md` đã nghiên cứu sâu phần này (data leakage §1.1,
calibration-based vs -free §1.3, giới hạn sinh lý của PAT/PTT §2.3,
personalization/transfer learning §3.2) — tóm tắt lại có chọn lọc, không
paste lại nguyên văn, và bổ sung 2 khía cạnh mới: lựa chọn mô hình one-point
calibration, và bằng chứng định lượng cho calibration drift.

### 3.1 Cơ chế hiện tại

`--calib SBP/DBP` → env `BP_CALIB_SBP`/`BP_CALIB_DBP` → kế thừa qua
fork/exec → `infer_service.py` dùng làm **điểm neo**, model dự đoán delta
so với điểm đó (`CalibResidualBPPredictor`). Đây là **one-point calibration**
theo đúng thuật ngữ tài liệu — không phải two-point (không có phép đo BP thứ
hai để tính slope cá nhân hoá). Thiếu một trong hai giá trị là lỗi cứng khi
khởi động (đã cố ý, `CLAUDE.md`, `report.txt` [C4]).

### 3.2 One-point vs mô hình tuyến tính đơn giản

Phần lớn hệ one-point calibration trong tài liệu (bao gồm cách tiếp cận hiện
tại của dự án — cộng delta cố định vào điểm neo) tương đương một phép hiệu
chỉnh tuyến tính đơn giản. Một nghiên cứu 2023/2024 đề xuất mô hình one-point
dựa trên vật lý (phương trình Bramwell-Hill kết hợp mô hình độ giãn nở động
mạch, chỉ còn 1 tham số cần tinh chỉnh nhờ một ràng buộc sinh lý về độ lệch
của đường cong compliance) và cho kết quả tốt hơn one-point tuyến tính kinh
nghiệm trên mọi chỉ số: bias 5,5 so với 6,4 mmHg, độ chụm 8,4 so với 9,4 mmHg,
MAE 7,8 so với 8,8 mmHg cho DBP [18]. Đây là hướng đáng cân nhắc nếu dự án
muốn cải thiện độ chính xác của bước hiệu chuẩn mà không cần thêm phép đo thứ
hai — nhưng đòi hỏi thay đổi kiến trúc dự đoán (delta hiện tại → mô hình vật
lý tường minh), không phải việc nhỏ.

**Liên hệ trực tiếp tới rủi ro đã biết của dự án.** Vì model hiện tại dự đoán
delta nhỏ quanh điểm neo, `docs/literature_review.md` §1.2 đã chỉ ra hệ quả:
nếu đặc trưng đầu vào là rác, model gần như chỉ "trả lại điểm hiệu chuẩn" —
đúng như quan sát thực tế ở `report.txt` G2 (ECG hỏng vẫn ra 118-125/78, gần
đúng điểm neo 118/76). Một mô hình one-point dựa vật lý không tự động sửa
được lỗi này (vẫn cần tín hiệu đầu vào tốt), nhưng nó tách biệt rõ hơn phần
"suy luận từ tín hiệu" khỏi phần "trả về điểm neo", nên một input rác có
nhiều khả năng cho ra kết quả bất thường có thể phát hiện hơn là một delta
gần-0 trông hợp lý.

### 3.3 Calibration drift là hiện tượng đã đo, không phải giả thuyết

Tài liệu xác nhận rõ: hiệu suất calibration tốt hơn trên khoảng thời gian
ngắn, và sai số ước lượng BP tăng đáng kể khi khoảng cách tới lần hiệu chuẩn
kéo dài đối với mọi phương pháp được khảo sát [19]. Một khung đánh giá 2024
đề xuất phát hiện "change point" để biết khi nào cần hiệu chuẩn lại, với giả
định vẫn cần một phép đo cuff định kỳ tại các điểm đó — nhóm tác giả ghi
nhận việc thích nghi hoàn toàn không cần cuff ("fully cuffless adaptation")
vẫn là bài toán mở [20]. `docs/literature_review.md` §2.3 đã trích [1] cho
cùng kết luận trong bối cảnh PAT/PTT: "hiệu chuẩn một lần rồi dùng mãi là giả
định yếu."

**Áp dụng cho dự án:** hiện tại `--calib` là tham số dòng lệnh cố định cho cả
phiên chạy, không có cơ chế phát hiện hay bù trừ drift theo thời gian. Đây là
giới hạn đã biết của kiến trúc one-point-forever, phù hợp với khuyến nghị
"Giai đoạn 3" của `docs/literature_review.md` (chỉ đáng làm sau khi các việc
ưu tiên cao hơn — đo calibration-free thật, thêm baseline — đã xong).

### 3.4 Khung đánh giá lâm sàng hiện hành

Một bài tổng quan tường thuật 2026 [21] xác nhận lại vị trí hiện tại của
cuffless BP trong thực hành lâm sàng: các thiết bị cuffless hầu hết vẫn cần
hiệu chuẩn định kỳ, kết quả đáng tin cho *xu hướng* quanh lần hiệu chuẩn gần
nhất hơn là giá trị tuyệt đối; các khung kiểm định chuyên biệt cho cuffless
(khác AAMI/ISO 81060-2 vốn thiết kế cho máy đo bằng cuff) — cụ thể là IEEE
1708 (đã có trong `docs/references.bib`, `ieee1708`) — bắt đầu yêu cầu kiểm
tra động bao gồm drift trước khi hiệu chuẩn lại. Khuyến nghị lâm sàng hiện
hành: không dùng số đo cuffless để chẩn đoán hay chỉnh liều thuốc trừ khi
thiết bị đã qua kiểm định theo khung phù hợp. Dự án này đã tự nêu rõ ràng
buộc tương tự trong `CLAUDE.md` ("education/research only, not a measuring
device") — nhất quán với khuyến nghị ngành, không cần thay đổi.

---

## 4. Bảng khuyến nghị tổng hợp

| # | Khuyến nghị | Nguồn | Công sức ước lượng | Ưu tiên |
| --- | --- | --- | --- | --- |
| 1 | Viết tài liệu wiring vật lý (chân GPIO SDA/SCL, ADDR, bước bật I2C) | `report.txt` G2/G4 (sự cố thật) | ~2-3 giờ | Cao |
| 2 | Cân nhắc đọc LO+/LO- của AD8232 qua GPIO digital-in, bổ sung cho SQI hiện có | `report.txt` G4 | ~1 ngày (phần cứng + phần mềm) | Trung bình |
| 3 | Giữ nguyên bộ lọc Butterworth bậc 4, băng 0,5–40/0,5–8 Hz | [14][15][16] | — (đã đúng) | — |
| 4 | Cache hệ số Butterworth thay vì tính lại mỗi cửa sổ | `report.txt` [C2] | ~1 giờ | Thấp (hiệu năng) |
| 5 | Ghi nhận one-point calibration dựa vật lý như hướng cải tiến độ chính xác dài hạn | [18] | Lớn (đổi kiến trúc dự đoán) | Thấp, cho giai đoạn sau |
| 6 | Không có cơ chế phát hiện calibration drift — chấp nhận là giới hạn đã biết, không sửa vội | [1][19][20] | — | Ghi nhận |
| 7 | Giữ nguyên tuyên bố "education/research only" — nhất quán với khung đánh giá cuffless hiện hành | [21], `ieee1708` | — | — |

---

## Phụ lục — trích dẫn mới (bổ sung `docs/references.bib`, đánh số tiếp [14]–[21])

- [14] AHA 1990 standard bandwidth 0.05–150 Hz cho ECG 12-đạo trình lâm sàng
  (tham chiếu tổng hợp, xem note ở entry `ricciardi2016ecgcutoff` bên dưới).
- [15] `ricciardi2016ecgcutoff` — so sánh 40Hz vs 150Hz cutoff thực nghiệm.
- [16] khảo sát băng thông PPG phổ biến trong tài liệu cuffless-BP (tổng hợp
  nhiều nguồn qua tìm kiếm, không có một paper đơn lẻ định nghĩa chuẩn).
- [17] `liang2018optimalppgfilter` — so sánh 9 loại × 10 bậc filter cho PPG.
- [18] `mousavi2024onepointcalib` — one-point calibration dựa mô hình vật lý.
- [19] calibration drift theo thời gian (tổng hợp từ khảo sát tài liệu, xem
  liên hệ chéo với [1] trong `docs/literature_review.md` §2.3).
- [20] change-point recalibration 2024 (yêu cầu cuff định kỳ, không giải
  quyết fully-cuffless adaptation).
- [21] `hiremath2026cufflesspromise` — tổng quan tường thuật thực hành lâm
  sàng cuffless BP 2026.

Entry BibTeX đầy đủ cho [15], [17], [18], [21] đã thêm vào
`docs/references.bib`; [14], [16], [19], [20] là tổng hợp từ nhiều nguồn tìm
kiếm trong phiên làm việc này, chưa có một paper đơn lẻ đủ để trích dẫn theo
đúng quy ước "chỉ ghi khi xác minh được" của `references.bib` — nêu rõ ở đây
để không ghi sai nguồn.
