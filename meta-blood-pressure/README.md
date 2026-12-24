# meta-blood-pressure

Layer Yocto tạo image cho **Raspberry Pi Zero 2 W (64-bit)**: bật máy là chạy ngay phần đo ECG/PPG
và ước lượng SBP/DBP, hiện trên OLED.

> **Chỉ dùng cho giáo dục và nghiên cứu, không phải thiết bị đo huyết áp.** Với một lần đo cuff,
> SBP MAE là 9.0 mmHg trong 15 phút đầu và 12.8 mmHg sau 2–4 giờ; AAMI/ISO 81060-2 yêu cầu trong
> 5 mmHg. Khi ngồi yên, mô hình (8.2 mmHg) còn kém việc chỉ lặp lại số cuff (6.5 mmHg).

Dùng Yocto **scarthgap (5.0 LTS)** và ứng dụng ở tag `v1.0.0`.

## 1. Chuẩn bị máy build

Cần máy Linux x86-64 có khoảng 100 GB đĩa trống và nên có 16 GB RAM. Không build trên chính con Pi.
Lần đầu mất vài giờ. Trên Ubuntu 22.04 / 24.04:

```bash
sudo apt install build-essential chrpath cpio debianutils diffstat file gawk gcc git iputils-ping libacl1 lz4 locales python3 python3-git python3-jinja2 python3-pexpect python3-pip python3-subunit socat texinfo unzip wget xz-utils zstd
```

Riêng Ubuntu 24.04 chặn user namespace mà bitbake cần. Nếu bitbake báo lỗi này thì chạy (có hiệu lực
đến lần khởi động sau):

```bash
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
```

## 2. Tải mã nguồn

Bốn thư mục phải nằm cạnh nhau:

```bash
mkdir -p ~/yocto && cd ~/yocto
```

```bash
git clone -b scarthgap https://git.yoctoproject.org/poky
```

```bash
git clone -b scarthgap https://github.com/openembedded/meta-openembedded.git
```

```bash
git clone -b scarthgap https://github.com/agherzan/meta-raspberrypi.git
```

```bash
git clone https://github.com/Art3m1sHun/Blood-Pressure-monitoring.git
```

## 3. Tạo thư mục build

```bash
TEMPLATECONF=$HOME/yocto/Blood-Pressure-monitoring/meta-blood-pressure/conf/templates/default source poky/oe-init-build-env build
```

Lệnh này tạo `build/conf/` với đúng layer và đúng máy. Mở `conf/local.conf`, bỏ dấu `#` và điền:

| Biến | Ý nghĩa |
| --- | --- |
| `BP_SSH_KEY` | Nội dung file `~/.ssh/id_ed25519.pub`. Đây là cách đăng nhập duy nhất, không có mật khẩu |
| `BP_WIFI_SSID`, `BP_WIFI_PSK` | Wi-Fi 2.4 GHz (Zero 2 W không bắt được 5 GHz, không có cổng mạng) |

Phải có cả hai thì mới nhập được số cuff lần đầu, và không có số cuff thì không có SBP/DBP. Mật khẩu Wi-Fi nằm
trong image, nên đừng chia sẻ image này.

## 4. Build

```bash
bitbake blood-pressure-image
```

Hết RAM giữa chừng thì giảm `BB_NUMBER_THREADS` và `PARALLEL_MAKE` trong `conf/local.conf`.

## 5. Ghi thẻ SD

Thẻ từ 4 GB. Tìm đúng tên thẻ (ví dụ `/dev/sdX`), vì lệnh sau **xoá sạch** thiết bị đó:

```bash
lsblk
```

```bash
bzcat tmp/deploy/images/raspberrypi0-2w-64/blood-pressure-image-raspberrypi0-2w-64.rootfs.wic.bz2 | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
```

## 6. Sử dụng

Nối dây: ADS1115 (`0x48`) và OLED (`0x3c`) vào I2C1 (GPIO 2/3), ECG vào AIN0, PPG vào AIN1.

```bash
ssh root@bp-monitor.local
```

Đo cuff ở tay **không** đeo cảm biến PPG, rồi chạy ngay:

```bash
bp-cuff 125/80
```

Số SBP/DBP đầu tiên cần khoảng nửa phút tín hiệu sạch. Số cuff được lưu lại và mỗi lần bật máy được
dùng lại **như thể vừa đo xong**. Số của hôm trước, hay của người khác, sẽ làm lệch mọi kết quả mà
màn hình không báo gì, nên hãy đo và nhập số mới trước mỗi phiên. Xem số đang lưu:

```bash
bp-cuff
```

Xem nhật ký:

```bash
journalctl -u bp-monitor -f
```

Các bản ghi nằm trong `/opt/blood-pressure-monitor/sessions/`.

Chạy thử không cần cảm biến (dừng service trước):

```bash
systemctl stop bp-monitor
```

```bash
su -s /bin/bash bpmon -c 'cd /opt/blood-pressure-monitor && BP_PYTHON=/usr/bin/python3 ./blood_pressure --sim --calib 118/76'
```

## Khác với bản cài trên Raspberry Pi OS

- Image mới ghi chưa có số cuff nào: OLED hiện `No cuff reading` và máy chỉ ghi tín hiệu cho đến khi
  chạy `bp-cuff` lần đầu. Dòng `start with --calib` trên OLED ở đây nghĩa là chạy `bp-cuff`.
- Ghi lại thẻ bằng image mới thì số cuff đã lưu và các bản ghi đều mất.
- Không dùng `scripts/install_service.sh`, `cuff.sh`, `boot_speed.sh`, `mode.sh`: chúng dành cho
  Raspberry Pi OS.
- OLED tối cho đến khi Python nạp xong, không có hình khởi động sớm.
- Phân vùng gốc không tự giãn ra hết thẻ; có khoảng 1 GB cho bản ghi. Muốn nhiều hơn thì đặt
  `IMAGE_ROOTFS_EXTRA_SPACE:pn-blood-pressure-image` (đơn vị KiB) trong `conf/local.conf`.

## Trong layer có gì

| File | Vai trò |
| --- | --- |
| `recipes-core/images/blood-pressure-image.bb` | Image, Wi-Fi và khoá SSH |
| `recipes-bp/blood-pressure-monitor/` | Ứng dụng, service systemd, `bp-cuff`, quyền I2C |
| `recipes-python/` | scipy và onnxruntime |
| `conf/templates/default/` | Mẫu `local.conf` và `bblayers.conf` |

scarthgap không có sẵn scipy và onnxruntime. Layer cài bản đã biên dịch sẵn từ PyPI (có kiểm tra
SHA-256), nên chỉ dùng được với aarch64 và Python 3.12, tức là scarthgap. Muốn chuyển sang bản Yocto
khác phải đổi hai wheel này.

Đổi sang bản ứng dụng mới hơn: sửa `SRCREV` trong `blood-pressure-monitor_1.0.0.bb`.
