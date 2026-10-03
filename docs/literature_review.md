# Literature Review — Cải thiện mô hình ước lượng huyết áp không vòng bít

**Ngày:** 2026-08-13
**Phạm vi:** phần mô hình (đặc trưng, kiến trúc, hiệu chuẩn, đánh giá).
Không bàn phần thu tín hiệu ECG/PPG từ cảm biến.

**Mô hình hiện tại làm mốc so sánh** (`models/PPG-ECG-model/eval_summary.json`,
`feature_order.json`):

| Thông số | Giá trị |
| --- | --- |
| Đặc trưng | 83 đặc trưng thủ công (thống kê, đạo hàm bậc 1/2, PAT, hình thái PPG, HRV) |
| Kiến trúc | 2 mô hình cây tăng cường (838 / 455 estimators), dự đoán **delta** so với điểm hiệu chuẩn |
| Cửa sổ | 10 s @ 125 Hz (1250 mẫu) |
| Huấn luyện | 3.469 đối tượng / 75.503 mẫu |
| SBP calibration-based | MAE **9,70** mmHg, R² 0,614 |
| DBP calibration-based | MAE **5,28** mmHg, R² 0,649 |
| SBP per-subject | MAE 7,86 mmHg, R² 0,686 |
| DBP per-subject | MAE 4,24 mmHg, R² 0,733 |
| Nhân khẩu học | **Không dùng** (nêu rõ trong docstring) |

Ngưỡng AAMI/ISO 81060-2: sai số trung bình ≤ 5 mmHg, độ lệch chuẩn ≤ 8 mmHg.

---

## 0. Tóm tắt cho người bận

Năm việc đáng làm, xếp theo *giá trị / công sức*:

| # | Việc | Công sức | Kỳ vọng |
| --- | --- | --- | --- |
| 1 | Đo lại ở chế độ **calibration-free** | ~1 ngày | Không cải thiện, nhưng cho biết con số 9,7 mmHg có thật không |
| 2 | Thêm **baseline ngây thơ** vào bảng đánh giá | ~2 giờ | Cho biết mô hình có hơn "đoán hằng số" không |
| 3 | Thêm **tracking metrics** (He & Bolić) | ~1 ngày | Đo đúng thứ mô hình delta cần đo |
| 4 | Thêm **nhân khẩu học** (tuổi, giới, BMI) | ~2–3 ngày | Tài liệu báo giảm MAE tới 23% [4] |
| 5 | **Conformal prediction** → khoảng tin cậy | ~3–5 ngày | Biến 1 con số thành 1 khoảng có bảo đảm |

Ba việc đầu **không cải thiện độ chính xác** — chúng cho biết con số hiện tại
đáng tin đến đâu. Tôi xếp chúng trước việc số 4 và 5 có chủ đích: nếu 9,70 mmHg
là con số lạc quan do cách chia dữ liệu, thì mọi cải tiến sau đó đều đang tối ưu
cho một thước đo sai.

---

## 1. Vấn đề lớn nhất của lĩnh vực này không phải mô hình, mà là cách đánh giá

Đây là chủ đề xuyên suốt và nhất quán nhất trong tài liệu gần đây.

### 1.1 Rò rỉ dữ liệu (data leakage)

Mehta và cộng sự [1] rà soát lại các công trình trước và tìm ra hai kiểu rò rỉ,
kèm số liệu định lượng mức độ thổi phồng:

- **Data-overlap** — cắt cửa sổ chồng lấn (ví dụ cửa sổ 10 s, chồng 5 s) *trước*
  khi chia ngẫu nhiên train/test, khiến cùng một đoạn tín hiệu nằm ở cả hai bên.
  Trong ví dụ của họ, việc này kéo SD từ 23,1 mmHg xuống **8,01 mmHg** — tức là
  đủ để một mô hình vô dụng trông như đạt chuẩn AAMI.
- **Domain-overlap** — các bản ghi khác nhau của *cùng một bệnh nhân* nằm ở cả
  train và test. Vì dạng sóng PPG mang tính định danh cá nhân, mô hình học được
  "đây là ai" thay vì "huyết áp bao nhiêu". Kéo SD từ 23,1 xuống **16,2 mmHg**.

> **Liên quan trực tiếp đến dự án này.** Cửa sổ 10 s @ 125 Hz, số đối tượng hàng
> nghìn, và thuật ngữ `calbased` trong `eval_summary.json` khớp với PulseDB [2]
> (MIMIC-III + VitalDB). Nhưng số đối tượng huấn luyện (3.469) không khớp bộ chia
> sẵn của PulseDB (2.506), nên nhiều khả năng là một cách chia tự làm.
> **Đây là suy đoán, không phải kết luận** — cần kiểm tra lại script train.
>
> Hai câu hỏi cần trả lời:
> 1. Các cửa sổ có chồng lấn nhau không, và nếu có thì chia train/test trước hay
>    sau khi cắt cửa sổ?
> 2. Một đối tượng có thể xuất hiện ở cả train lẫn test không?

### 1.2 Baseline ngây thơ thắng cả mô hình phức tạp

Phát hiện đáng chú ý nhất trong [1]: một chiến lược **dự đoán hằng số** — lấy
trung bình ground-truth của 3 cửa sổ đầu tiên rồi trả về con số đó cho toàn bộ
bản ghi — đạt SD **8,61 mmHg**, sát ngưỡng AAMI.

Nguyên văn nhận định của nhóm tác giả: dự đoán một giá trị BP không đổi cho một
bệnh nhân rõ ràng là sai, và việc nó vẫn cho điểm tốt cho thấy *phương pháp đánh
giá* có vấn đề, chứ không phải baseline đó tốt. Lý do: bản ghi MIMIC trung bình
chỉ ~6 phút, quá ngắn để huyết áp biến thiên đáng kể.

**Hệ quả cho mô hình hiện tại.** Mô hình này dự đoán *delta* so với điểm hiệu
chuẩn. Nếu delta dự đoán luôn nhỏ, mô hình về bản chất đang trả về chính điểm
hiệu chuẩn — tức là baseline ngây thơ, chỉ khoác áo machine learning.

Đúng hiện tượng này đã quan sát được khi test phần cứng ngày 2026-08-13: dây điện
cực ECG hỏng, đặc trưng đầu vào là rác, nhưng mô hình vẫn trả về 118–125/78 mmHg
— tức là điểm hiệu chuẩn 118/76 cộng một delta nhỏ. Xem `report.txt` mục G2.

Việc cần làm rất rẻ: thêm hai cột vào bảng đánh giá.
- **Baseline hằng số**: luôn trả về đúng điểm hiệu chuẩn (delta = 0).
- **Baseline trung bình dân số**: luôn trả về 117,9 / 63,0.

Nếu mô hình không thắng baseline thứ nhất một cách rõ rệt, thì 83 đặc trưng kia
chưa đóng góp gì.

### 1.3 Calibration-based là chế độ đánh giá lạc quan

PulseDB [2] định nghĩa rạch ròi hai chế độ:

- **Calibration-based** — train và test *dùng chung đối tượng*.
- **Calibration-free** — test trên các đối tượng *hoàn toàn chưa từng thấy*.

Kết quả của họ với ResNet-18 1D rất đáng chú ý: ở chế độ calibration-based, sai
số hội tụ về gần 0; ở chế độ calibration-free, mô hình **overfit ngay trong vài
epoch đầu** rồi sai số tăng dần. Nhóm tác giả kết luận rằng thông tin mô hình học
thêm sau vài epoch đầu chỉ giúp ích cho nhóm đối tượng đã thấy trong lúc train,
chứ không giải thích được biến thiên huyết áp ở đối tượng mới.

Mathew và cộng sự [4] cũng thấy khoảng cách tương tự: cải tiến nhân khẩu học giúp
giảm 23% MAE ở chế độ calibration-based nhưng **dưới 3%** ở calibration-free — họ
diễn giải là mô hình overfit theo mẫu hình nhân khẩu học riêng của từng đối tượng.

> **Một điểm bất thường trong số liệu hiện tại.** `per_subject_sbp_mae` (7,86) lại
> **tốt hơn** `calbased_sbp_mae` (9,70). Thông thường phải ngược lại, hoặc ít nhất
> hai chỉ số này đo hai thứ khác nhau. Cần xem lại định nghĩa của hai chế độ này
> trong script train — rất có thể `per_subject` là trung bình theo từng đối tượng
> (macro-average) còn `calbased` là trung bình theo mẫu (micro-average), và như vậy
> **không có** chỉ số nào ở đây là calibration-free thật sự.

---

## 2. Tín hiệu có đủ thông tin để dự đoán huyết áp không?

Đây là câu hỏi nền tảng, và câu trả lời trong tài liệu không mấy lạc quan.

### 2.1 Đo lượng thông tin

Mehta và cộng sự [1] đề xuất hai công cụ phân tích và áp dụng lên PPG:

| Chỉ số | Huyết áp | Nhịp tim | Ý nghĩa |
| --- | --- | --- | --- |
| Multi-valued mapping | **33,2%** | 0,75% | % cửa sổ có một cửa sổ khác rất giống ở đầu vào nhưng khác hẳn ở đầu ra |
| Mutual information fraction | **9,8–12,9%** | 87,7–92,2% | Lượng thông tin về nhãn mà tín hiệu mang |

Đọc bảng này: với **một phần ba** số cửa sổ, tồn tại một cửa sổ khác gần như giống
hệt về hình dạng nhưng huyết áp thật khác biệt đáng kể. Không mô hình nào — dù
kiến trúc gì — phân biệt được hai trường hợp đó. Đây là giới hạn của bài toán,
không phải của thuật toán. So sánh với nhịp tim (0,75%) cho thấy sự khác biệt về
bản chất giữa hai bài toán.

### 2.2 Thí nghiệm đối chứng bằng tín hiệu xâm lấn

Dias và cộng sự [3] làm một thí nghiệm sạch sẽ: huấn luyện cùng một kiến trúc
Siamese ResNet trên (a) PPG chuẩn hoá và (b) sóng huyết áp động mạch xâm lấn đã
chuẩn hoá (N-IABP) — tức là tín hiệu "trần" nhất có thể.

- N-IABP: 1,29 ± 6,33 mmHg (SBP) → **đạt** AAMI
- PPG: 1,49 ± 11,82 mmHg (SBP), 0,89 ± 7,27 mmHg (DBP) → không đạt

Kết luận của họ: các tín hiệu này chứa thông tin *tương quan* với huyết áp nhưng
có thể không đủ để dự đoán chính xác. Điều đáng nói là ngay cả tín hiệu áp lực
động mạch, sau khi chuẩn hoá bỏ biên độ tuyệt đối, cũng chỉ vừa đủ đạt chuẩn.

### 2.3 Giới hạn vật lý của PAT/PTT

Mô hình hiện tại dùng 4 đặc trưng PAT (`pat_mean`, `pat_std`, `pat_median`,
`num_pat`). Đây là nhóm đặc trưng có cơ sở sinh lý rõ nhất, nhưng cũng có giới hạn
được ghi nhận từ lâu:

Payne và cộng sự [5] đo trực tiếp trên người với các thuốc vận mạch khác nhau và
thấy tương quan âm giữa rPTT và SBP chỉ đạt **R² = 0,39**. Kết luận: quan hệ này
không đủ tin cậy để dùng làm chỉ dấu thay thế cho huyết áp tâm thu, dù có thể hữu
ích khi đánh giá *biến thiên* huyết áp.

Nguyên nhân được nêu trong tài liệu về sinh lý mạch máu:

- **Trương lực mạch (vascular tone)** là biến gây nhiễu lớn. Thay đổi trạng thái
  thần kinh tự chủ có thể làm lệch ước lượng huyết áp **hơn 10 mmHg** mà PAT
  không phản ánh được.
- **PEP (pre-ejection period)** nằm trong PAT khi đo từ đỉnh R của ECG. PAT =
  PEP + PTT, và PEP biến thiên độc lập với huyết áp theo co bóp cơ tim. Đây chính
  xác là cách mô hình này đang tính PAT (`compute_pat_features` dùng `detect_rpeaks`).
- Đường cong hiệu chuẩn phụ thuộc thể tích tuần hoàn, co bóp cơ tim, caffeine —
  những thứ không thể coi là hằng số khi theo dõi ngoại trú.

**Hàm ý:** hiệu chuẩn một lần rồi dùng mãi là giả định yếu. Tài liệu [1] cũng ghi
nhận các phương pháp hiệu chuẩn **suy giảm rõ rệt sau vài ngày đầu**.

---

## 3. Những hướng thực sự cải thiện được độ chính xác

### 3.1 Thêm nhân khẩu học — hướng có tỷ lệ lợi ích/công sức tốt nhất

Mô hình hiện tại **cố tình không dùng** tuổi/giới/BMI. Tài liệu cho thấy đây là
lựa chọn tốn kém.

Mathew và cộng sự [4] benchmark 5 kiến trúc (ResNet-18/50, Inception, LeNet, S4)
trên NBPDB (101.453 đoạn PPG, 1.103 người khoẻ mạnh, từ MIMIC-III + VitalDB).
**Không kiến trúc nào** đạt chuẩn AAMI khi chỉ dùng PPG. Tốt nhất:

| Chế độ | Mô hình | SBP / DBP MAE |
| --- | --- | --- |
| Calibration-based | ResNet50 | 5,39 / 3,31 mmHg |
| Calibration-free | Inception | 6,01 / 3,77 mmHg |

Sau khi thêm tuổi, giới, BMI bằng late-fusion:

| Mô hình | Cải thiện | Kết quả |
| --- | --- | --- |
| MInception | **−23% MAE** | **4,75 / 2,90 mmHg** |
| MResNet | −3% (cal-based), −1% (cal-free) | |
| MLeNet | −7% (cal-free) | |
| MS4 | **+3% (xấu đi)** | |

Cơ sở sinh lý: tuổi, giới và BMI ảnh hưởng mạnh tới độ giãn nở thành mạch
(vascular compliance) và sức cản ngoại vi, do đó điều biến chính quan hệ PPG–BP.

Cách làm tiên tiến hơn: dùng **FiLM generator** nhúng tuổi/giới/BMI thành tham số
điều biến theo lớp và theo đặc trưng, tiêm vào các khối attention và feed-forward
của Transformer [7].

> **Điểm thuận lợi:** `patient_gui.py` (trên commit `53f6d31`) đã thu thập sẵn tên,
> **tuổi, cân nặng, chiều cao, giới tính** — tức là đủ để tính BMI. Dữ liệu đầu
> vào cho hướng cải tiến này đã có sẵn trong dự án.

> **Cảnh báo đi kèm:** lợi ích chủ yếu ở chế độ calibration-based (23%), còn
> calibration-free chỉ dưới 3% [4]. Có thể mô hình đang học "người này khoảng
> tuổi này thường có huyết áp khoảng này" — một dạng shortcut learning. Cần đo ở
> cả hai chế độ trước khi kết luận.

### 3.2 Cá nhân hoá bằng transfer learning

Đây là hướng phù hợp nhất với kiến trúc calibration-residual hiện tại.

- **Few-shot** [6]: chỉ với **10 cặp mẫu cá nhân**, đạt MAE 6,68 mmHg (SBP) và
  3,91 mmHg (DBP) trong các bài test cold-pressor và HIIT.
- **Fine-tune sau hiệu chuẩn** [6]: sai số trung bình −1,31 mmHg (SBP) và
  0,10 mmHg (DBP), SD 7,91 và 4,59 mmHg.
- **Cross-dataset transfer** [6] trên 200 bệnh nhân: MAE 3,36 / 1,81 mmHg, cải
  thiện ~13% so với không dùng transfer.

Hạn chế được ghi nhận: transfer learning **thất bại khi các cá thể quá khác nhau**
— sinh lý nền có thể khác đến mức không tìm được biểu diễn chung. Một nghiên cứu
ghi nhận nhóm đối tượng có phân bố huyết áp lệch hẳn so với tập huấn luyện cho MAE
khoảng **15 mmHg**.

### 3.3 Cổng chất lượng tín hiệu

Dự án đã có một cổng chất lượng (`assess_signal_quality`), hiện dựa trên tỷ lệ công
suất tần cao của ECG và độ chênh nhịp tim giữa hai kênh. Tài liệu cho thấy có thể
làm tốt hơn.

Elgendi [8] đánh giá 8 chỉ số SQI cho PPG — perfusion, skewness, kurtosis, entropy,
zero-crossing, SNR, matching of systolic wave detectors, relative power — và thấy
**skewness (S-SQI) vượt trội** cả 7 chỉ số còn lại, với F1 lần lượt 86,0% / 87,2% /
79,1% khi phân biệt các mức chất lượng.

Điểm đáng chú ý: skewness chính là phép đo tôi đã dùng làm chẩn đoán khi phân tích
dữ liệu phần cứng ngày 2026-08-13 (PPG có skew +0,80, ECG +(−0,04)), và nó phân
biệt xung thật với drift rất tốt. Đây là ứng viên rõ ràng để bổ sung vào cổng
chất lượng hiện có.

Một cảnh báo quan trọng từ [1]: **lọc quá tay cũng là một dạng gian lận**. Nhiều
công trình chỉ giữ lại dưới 5–10% dữ liệu thô, khiến mô hình được huấn luyện và
đánh giá trên điều kiện sạch phi thực tế. Cần ghi lại *tỷ lệ dữ liệu bị loại* và
báo cáo kèm kết quả.

### 3.4 Định lượng độ bất định

Thay vì trả về một con số, trả về một **khoảng tin cậy có bảo đảm phủ**.

Nghiên cứu [9] dùng Gradient Boosting Regression Tree với quantile loss để lấy độ
bất định của mô hình, rồi hiệu chỉnh bằng **conformal prediction** để có khoảng tin
cậy đảm bảo phủ giá trị tham chiếu. Kết quả thực tế trên đo ngoại trú 24 giờ:
MAE 14,32 mmHg (SBP) / 9,53 mmHg (DBP) ban ngày, 14,22 / 10,13 ban đêm — tức là
sai số lớn, nhưng **được báo cáo trung thực kèm khoảng tin cậy**.

Điểm phù hợp với dự án này: mô hình hiện tại đã là cây tăng cường, nên chuyển sang
quantile loss là thay đổi nhỏ. Và nó giải quyết đúng vấn đề đã gặp trên phần cứng —
hệ thống đưa ra con số quá tự tin trong tình huống nó không nên tự tin.

### 3.5 Đổi sang deep learning trên sóng thô?

Moulaeifard và cộng sự [10] benchmark ba cách biểu diễn đầu vào (đặc trưng thủ
công, ảnh, sóng thô) trên nhiều tác vụ PPG gồm huyết áp. Thứ hạng:

1. Tốt nhất — CNN sâu trên chuỗi thời gian thô
2. Cạnh tranh — CNN nông (tuỳ tác vụ)
3. Thấp hơn — **đặc trưng thủ công** và biểu diễn dạng ảnh

Tức là cách tiếp cận 83-đặc-trưng hiện tại nằm ở nhóm thấp nhất trong so sánh này.

**Nhưng tôi không xếp hướng này lên đầu danh sách**, vì ba lý do:

1. Công sức lớn nhất trong tất cả các hướng (phải train lại từ đầu).
2. Lợi ích không chắc chắn: [1] và [3] đều chỉ ra giới hạn nằm ở *lượng thông tin
   trong tín hiệu*, không phải ở sức mạnh mô hình. Đổi kiến trúc không tạo thêm
   thông tin.
3. Nếu con số 9,70 mmHg hiện tại là lạc quan do cách chia dữ liệu (mục 1.3), thì
   chưa biết đang cải thiện cái gì.

Làm mục 1–3 trước. Nếu sau đó calibration-free vẫn còn khoảng cách lớn, hãy quay
lại hướng này.

---

## 4. Chuẩn đánh giá

| Chuẩn | Phạm vi | Yêu cầu |
| --- | --- | --- |
| **AAMI/ISO 81060-2** | Máy đo huyết áp nói chung | Sai số trung bình ≤ 5 mmHg, SD ≤ 8 mmHg |
| **IEEE 1708-2014** | **Riêng cho thiết bị không vòng bít đeo được** | Định nghĩa chuẩn hoá và quy trình đánh giá khách quan cho thiết bị không vòng bít |

IEEE 1708 là chuẩn nên bám theo cho dự án này — nó được viết riêng cho thiết bị
không vòng bít, bao gồm các chế độ đo khác nhau (ngắn hạn, dài hạn, snapshot, liên
tục, beat-to-beat, và biến thiên huyết áp). AAMI/ISO 81060-2 vốn không thiết kế cho
thiết bị không vòng bít; giới nghiên cứu đang phát triển giao thức riêng.

Một nhận định lặp lại nhiều lần trong tài liệu: rất ít công trình thực sự đối chiếu
với chuẩn độ chính xác lâm sàng cần cho phê duyệt pháp lý, và validation ngoài (trên
dữ liệu độc lập) là hiếm.

### 4.1 Chỉ số quan trọng nhất mà dự án đang thiếu

He & Bolić [11] chỉ ra rằng các giao thức đánh giá hiện hành dùng **thước đo khoảng
cách** (MAE, SD) làm chỉ số chính, và những thước đo này **không đánh giá được khả
năng bám theo biến thiên huyết áp**. Họ đề xuất khung đánh giá gồm cả thước đo
khoảng cách lẫn **thước đo tương đồng xu hướng (trend similarity)** và một chỉ số
tổng hợp. Các chỉ số này được chuẩn hoá về khoảng −1 đến 1 nên đọc trực quan như
hệ số tương quan.

Phát hiện của họ rất thẳng thắn: các thuật toán tốt nhất hiện nay có MAE và SD
thấp nhưng **không có khả năng bám theo biến thiên huyết áp ngắn hạn**.

> **Đây là chỉ số quan trọng nhất với dự án này.** Mô hình đang dự đoán *delta*.
> Toàn bộ giá trị của nó nằm ở chỗ delta có bám đúng chiều và đúng biên độ khi
> huyết áp người dùng thay đổi hay không. MAE 9,70 mmHg **không trả lời câu hỏi
> đó** — một mô hình luôn trả về delta ≈ 0 vẫn có thể cho MAE trông ổn.

---

## 5. Đề xuất cụ thể, xếp theo thứ tự nên làm

### Giai đoạn 1 — Biết mình đang đứng ở đâu (không cải thiện, nhưng bắt buộc)

1. **Kiểm tra cách chia dữ liệu.** Cửa sổ có chồng lấn không? Chia trước hay sau
   khi cắt cửa sổ? Một đối tượng có nằm ở cả train và test không? [1]
2. **Đo và báo cáo calibration-free** trên tập đối tượng hoàn toàn chưa thấy [2].
   Đây là con số phản ánh đúng chất lượng nhất.
3. **Thêm baseline vào bảng đánh giá:** (a) delta = 0 (trả về đúng điểm hiệu
   chuẩn), (b) trung bình dân số. Nếu mô hình không thắng (a) rõ rệt thì 83 đặc
   trưng chưa đóng góp gì [1].
4. **Báo cáo tỷ lệ dữ liệu bị loại** bởi các bước lọc chất lượng [1].

### Giai đoạn 2 — Đo đúng thứ cần đo

5. **Thêm tracking metrics của He & Bolić** [11] bên cạnh MAE/SD. Cụ thể: tương
   quan giữa Δ dự đoán và Δ thật *trong cùng một đối tượng*.
6. **Đánh giá theo thời gian dài** — kiểm tra độ chính xác suy giảm bao nhiêu sau
   1 ngày, 3 ngày, 1 tuần kể từ lúc hiệu chuẩn [1].

### Giai đoạn 3 — Cải thiện thật

7. **Thêm tuổi, giới, BMI** [4][7]. Dữ liệu đã có sẵn trong `patient_gui.py`.
   Đo ở **cả hai** chế độ để phát hiện shortcut learning.
8. ~~**Bổ sung skewness SQI (S-SQI)** [8] vào cổng chất lượng hiện có.~~
   **Đã làm (2026-09-25, `docs/bao_cao_thay_doi.md` #10):** S-SQI và kSQI được đưa
   vào chỉ số SQI của từng cửa sổ. Tuy nhiên trên dữ liệu đo được, skewness *không*
   tách được nhiễu khỏi xung thật (periodicity vẫn là chỉ số làm việc đó); nó chỉ
   bắt được dạng sóng bị lật ngược hoặc đối xứng.
9. **Conformal prediction** [9] → xuất khoảng tin cậy thay vì một con số. Mô hình
   cây hiện tại chuyển sang quantile loss tương đối dễ.
10. **Fine-tune cá nhân hoá** [6] nếu thu được ≥10 cặp mẫu có nhãn cho mỗi người dùng.

### Giai đoạn 4 — Chỉ khi các giai đoạn trên đã xong

11. **CNN trên sóng thô** [10]. Công sức lớn nhất, lợi ích không chắc chắn vì giới
    hạn nằm ở thông tin trong tín hiệu [1][3], không ở kiến trúc.

---

## 6. Một kết luận không dễ chịu nhưng cần nói rõ

Tài liệu gần đây khá nhất quán ở một điểm: **ước lượng huyết áp không vòng bít từ
PPG/ECG hiện chưa đạt mức dùng được trên lâm sàng**, và một phần đáng kể các kết
quả tốt đã công bố là sản phẩm của rò rỉ dữ liệu hoặc phương pháp đánh giá có
khuyết điểm [1][2][3].

Con số SBP MAE 9,70 mmHg của mô hình này **không tệ so với mặt bằng chung** khi so
sánh công bằng. Nó chỉ trông tệ khi đặt cạnh những con số 3–5 mmHg trong các bài
báo, mà phần nhiều trong số đó không so sánh được vì khác dataset, khác cách chia,
khác mức lọc dữ liệu — đúng vấn đề PulseDB [2] được tạo ra để giải quyết.

Ví dụ cụ thể: NBPDB [4] chỉ gồm **người khoẻ mạnh với huyết áp trong khoảng bình
thường**. Dải huyết áp hẹp hơn thì MAE tự nhiên nhỏ hơn. [1] đo được rằng chỉ riêng
việc giới hạn dải test (ví dụ 75–150 mmHg) đã thổi phồng độ chính xác khoảng
**11,4%**. So sánh 9,70 với 4,75 mà không tính đến điều này là so sánh sai.

Định hướng thực tế cho dự án: đây là **hệ thống theo dõi xu hướng** cho mục đích
học tập và nghiên cứu, không phải thiết bị đo. Giai đoạn 1 và 2 ở trên sẽ cho biết
mô hình có bám được xu hướng hay không — và đó mới là câu hỏi đáng trả lời.

---

## Tài liệu tham khảo

**[1]** Mehta, S., Kwatra, N., Jain, M., & McDuff, D. (2024). *Examining the
challenges of blood pressure estimation via photoplethysmogram.* Scientific
Reports, 14, 18318. https://doi.org/10.1038/s41598-024-68862-1
→ Bài quan trọng nhất trong danh sách. Rò rỉ dữ liệu, baseline ngây thơ,
multi-valued mapping, mutual information.

**[2]** Wang, W., Mohseni, P., Kilgore, K. L., & Najafizadeh, L. (2023). *PulseDB:
A large, cleaned dataset based on MIMIC-III and VitalDB for benchmarking cuff-less
blood pressure estimation methods.* Frontiers in Digital Health, 4, 1090854.
https://doi.org/10.3389/fdgth.2022.1090854
→ 5.245.454 đoạn 10 s, 5.361 đối tượng, 125 Hz. Định nghĩa calibration-based vs
calibration-free. Nhiều khả năng là nguồn dữ liệu của mô hình hiện tại.

**[3]** Dias, F. M., Cardenas, D. A. C., Toledo, M. A. F., Oliveira, F. A. C.,
Ribeiro, E., Krieger, J. E., & Gutierrez, M. A. (2024). *Exploring the limitations
of blood pressure estimation using the photoplethysmography signal.*
arXiv:2404.16049. https://arxiv.org/abs/2404.16049
→ So sánh PPG với sóng huyết áp xâm lấn đã chuẩn hoá. Bằng chứng cho giới hạn vật lý.

**[4]** Mathew, N., Shen, Y., Hu, R., Rahimi, M., & Zouridakis, G. (2026).
*Benchmarking and Enhancing PPG-Based Cuffless Blood Pressure Estimation Methods.*
arXiv:2602.04725. https://arxiv.org/abs/2602.04725
→ Benchmark 5 kiến trúc. Nhân khẩu học giảm 23% MAE (calibration-based).

**[5]** Payne, R. A., Symeonides, C. N., Webb, D. J., & Maxwell, S. R. J. (2006).
*Pulse transit time measured from the ECG: an unreliable marker of beat-to-beat
blood pressure.* Journal of Applied Physiology, 100(1), 136–141.
https://doi.org/10.1152/japplphysiol.00657.2005
→ R² = 0,39. Nền tảng cho việc hiểu giới hạn của đặc trưng PAT.

**[6]** Các công trình về transfer learning và cá nhân hoá:
- *Optimizing Input Feature Sets Using Catch-22 and Personalization for an Accurate
  and Reliable Estimation of Continuous, Cuffless Blood Pressure.* Bioengineering,
  12(5), 493. https://doi.org/10.3390/bioengineering12050493
- *Evaluating cross-dataset transfer learning for photoplethysmography-based blood
  pressure estimation.* Scientific Reports.
  https://www.nature.com/articles/s41598-026-43409-8
- *Developing Personalized Models of Blood Pressure Estimation from Wearable Sensors
  Data Using Minimally-trained Domain Adversarial Neural Networks.* arXiv:2007.12802.
  https://arxiv.org/abs/2007.12802

**[7]** *DMT: Demographic Conditioning, Morphology-Enhanced Transformer for Cuffless
Blood Pressure Estimation from PPG Signals.* arXiv:2606.11125.
https://arxiv.org/abs/2606.11125
→ Kỹ thuật FiLM để nhúng nhân khẩu học vào Transformer.

**[8]** Elgendi, M. (2016). *Optimal Signal Quality Index for Photoplethysmogram
Signals.* Bioengineering, 3(4), 21. https://doi.org/10.3390/bioengineering3040021
→ 8 chỉ số SQI được so sánh; skewness thắng (F1 86,0% / 87,2% / 79,1%).

**[9]** *Conformal prediction quantifies wearable cuffless blood pressure with
certainty.* (2025). Scientific Reports.
https://doi.org/10.1038/s41598-025-09580-0
→ Quantile GBRT + conformal prediction cho khoảng tin cậy có bảo đảm phủ.

**[10]** Moulaeifard, M., et al. (2025). *Machine-learning for photoplethysmography
analysis: Benchmarking feature, image, and signal-based approaches.*
arXiv:2502.19949. https://arxiv.org/abs/2502.19949
→ CNN trên sóng thô > CNN nông > đặc trưng thủ công.

**[11]** He, S., & Bolić, M. (2024). *Novel metrics for tracking blood pressure
changes in continuous cuffless blood pressure estimations.* Scientific Reports, 14,
27478. https://doi.org/10.1038/s41598-024-77171-6
→ Thước đo trend similarity. Chỉ số quan trọng nhất còn thiếu trong dự án này.

**[12]** IEEE Std 1708-2014. *IEEE Standard for Wearable Cuffless Blood Pressure
Measuring Devices.* https://webstore.ansi.org/standards/ieee/ieee17082014
→ Chuẩn riêng cho thiết bị không vòng bít đeo được.

**[13]** *Accuracy of non-invasive cuffless blood pressure in the intensive care
unit: Promises and challenges.* Frontiers in Medicine.
https://doi.org/10.3389/fmed.2023.1154041
→ Mô hình PAT tổng quát không bám được biến thiên huyết áp ở bệnh nhân ICU.

---

## Ghi chú về độ tin cậy của bản review này

- Tất cả số liệu trích dẫn đều lấy trực tiếp từ bài báo hoặc trang tóm tắt chính
  thức, không suy đoán.
- Với [6], tôi gộp ba công trình vì các số liệu few-shot cụ thể lấy từ tóm tắt tổng
  hợp; nên đọc bản gốc trước khi trích vào báo cáo chính thức.
- Suy đoán "mô hình này train trên PulseDB" dựa trên khớp tần số lấy mẫu, độ dài
  cửa sổ và thuật ngữ `calbased`. **Chưa xác nhận** — cần xem script train.
- Nhận xét về `per_subject` tốt hơn `calbased` (mục 1.3) là quan sát từ
  `eval_summary.json`; tôi không có script train nên không kết luận được nguyên nhân.
