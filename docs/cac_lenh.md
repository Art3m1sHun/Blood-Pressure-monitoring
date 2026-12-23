# Các lệnh thường dùng trên Raspberry Pi

Chạy trong thư mục này, trừ khi ghi khác:

```bash
cd ~/Blood-Pressure-monitoring
```

> **Chỉ dùng cho giáo dục và nghiên cứu, không phải thiết bị đo huyết áp.** Với một lần đo cuff,
> SBP MAE là 9.0 mmHg trong 15 phút đầu và 12.8 mmHg sau 2–4 giờ; AAMI/ISO 81060-2 yêu cầu trong
> 5 mmHg. Khi ngồi yên, mô hình (8.2 mmHg) còn kém việc chỉ lặp lại số cuff (6.5 mmHg).

| Khi nào | Mục |
| --- | --- |
| Trước mỗi lần đo | [1. Đổi số cuff](#1-đổi-số-cuff) |
| Có code mới đã commit | [2. Cài bản mới lên máy](#2-cài-bản-mới-lên-máy) |
| Một lần, hoặc khi `status` báo `run apply again` | [3. Khởi động nhanh](#3-khởi-động-nhanh) |
| Muốn biết máy đang làm gì | [4. Xem tình trạng](#4-xem-tình-trạng) |

Lần đầu cài bản này lên máy, làm theo thứ tự 2, 3, 1.

## 1. Đổi số cuff

Đo cuff ở tay **không** đeo cảm biến PPG. Chạy lệnh này ngay sau khi đo, thay `S/D` bằng số vừa
đo, ví dụ `125/80`. Lệnh này chạy từ thư mục nào cũng được:

```bash
scripts/cuff.sh S/D
```

- Máy khởi động lại phần đo và coi lúc đó là lúc đo cuff. Vì vậy hãy chạy lại cả khi số không đổi.
- Bản ghi đang dở được đóng lại và giữ trong `~/bp-deploy/sessions/`.
- Số SBP/DBP đầu tiên cần khoảng nửa phút tín hiệu sạch.
- Mỗi lần bật máy, số đã lưu được dùng lại **như thể vừa đo xong**. Số của hôm trước, hay của
  người khác, sẽ làm lệch mọi kết quả mà màn hình không báo gì.

Xem số đang lưu:

```bash
scripts/cuff.sh
```

## 2. Cài bản mới lên máy

Chạy khi không có ai đang đo, vì service khởi động lại. Lệnh lấy code **đã commit** của nhánh đang
mở trong thư mục này. Đừng chạy từ `~/bp-deploy`: ở đó lệnh không lấy được code mới.

```bash
scripts/mode.sh release
```

## 3. Khởi động nhanh

Máy chạy thử cấu hình mới đúng một lần, rồi mới giữ.

**Bước 1.** Tắt các dịch vụ thừa và chuẩn bị file khởi động thử:

```bash
sudo scripts/boot_speed.sh apply
```

**Bước 2.** Khởi động thử. Phiên SSH sẽ bị ngắt:

```bash
sudo reboot '0 tryboot'
```

**Bước 3.** Đăng nhập lại rồi giữ cấu hình mới:

```bash
sudo scripts/boot_speed.sh confirm
```

- Sau hai phút máy chưa lên: rút điện rồi cắm lại, máy dùng lại file khởi động cũ.
- Không chạy `confirm` thì lần khởi động sau máy cũng tự dùng lại file cũ.
- Bước 3 in thời gian khởi động trước và sau. Số đo được giữ trong `/var/lib/boot_speed`.

Bỏ tất cả và quay về cách khởi động gốc, chậm hơn:

```bash
sudo scripts/boot_speed.sh revert
```

## 4. Xem tình trạng

Service có đang chạy không, và đang chạy commit nào:

```bash
scripts/mode.sh status
```

Thời gian khởi động và những gì đang bật:

```bash
sudo scripts/boot_speed.sh status
```

Nhật ký đang chạy, bấm Ctrl-C để thoát:

```bash
journalctl -u bp-monitor -f
```
