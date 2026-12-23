# Bản thiết kế tối ưu thời gian thực: ECG/PPG → PTT trên Pi Zero 2 W

Mã nằm ở `rt/` (C++17, không dùng `auto`, không cấp phát heap trong vòng lặp thời gian thực).
Script hệ thống ở `scripts/rt_setup.sh`. **Chưa chạy trên cảm biến thật** (xem mục 5).

> **Giới hạn độ chính xác.** Đây là đo *khoảng thời gian* R → chân xung PPG (PTT), không phải đo huyết áp
> và chưa được đối chiếu với huyết áp. Model huyết áp của dự án (`model_ai/README.md`) có SBP MAE
> 9.0–12.8 mmHg với một lần đo cuff, chưa đạt ngưỡng 5 mmHg của AAMI/ISO 81060-2. Chỉ dùng cho giáo dục
> và nghiên cứu, không phải thiết bị đo.

## 0. Những điều cần biết trước khi dùng

- **Chỉ một chương trình được đọc ADS1115 tại một thời điểm.** Service `bp-monitor` (`bin/sensor`) và
  `rt/rt_pipeline` loại trừ nhau. Dừng service trước: `scripts/mode.sh debug`.
- **860 SPS là tốc độ chuyển đổi, không phải tốc độ lấy mẫu mỗi kênh.** Mỗi lần đo một kênh gồm: ghi cấu hình,
  chờ ~1.2 ms, đọc cờ OS, đọc kết quả. Một cặp ECG+PPG tốn khoảng 3.5 ms nên tốc độ tối đa chỉ khoảng
  285 Hz/kênh. Chu kỳ cố định là **4 ms = 250 Hz/kênh** (dư ~12 %). Đây không phải 430 Hz.
- **Model huyết áp cần 125 Hz** (`BP_FS_HZ`). Nếu sau này nối luồng 250 Hz này vào model thì phải giảm mẫu 2:1
  có bộ lọc chống chồng phổ; việc đó chưa làm.
- **ECG chưa có điện cực** nên PTT thật chưa đo được. Phát hiện R-peak đã kiểm trên tín hiệu tổng hợp.
- **Bus I2C dùng chung với OLED.** Mỗi lần OLED vẽ lại ~1 KB (chia khối 30 byte, ~0.8 ms/khối ở 400 kHz) có thể
  làm lệch một chu kỳ lấy mẫu. Giải pháp đúng là tách OLED sang bus riêng:
  `dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=<chân>,i2c_gpio_scl=<chân>` (cần đổi dây). Chưa làm.

## 1. Hệ điều hành, kernel, nguồn

### `/boot/firmware/config.txt` (sửa tay, sao lưu trước)

```ini
# --- khối RT / tiết kiệm điện (Pi Zero 2 W) ---
dtparam=i2c_arm=on
dtparam=i2c_arm_baudrate=400000     # Fast Mode. CẢNH BÁO: người dùng đã gặp PPG sai dạng sóng sau khi đổi sang 400 kHz
                                    # (nguyên nhân chưa rõ). KHÔNG áp dụng trước khi làm phép so sánh A/B ở mục 6.
dtparam=audio=off
dtoverlay=disable-bt                # tắt Bluetooth (UART/hciuart được giải phóng)
dtparam=act_led_trigger=none        # tắt LED trạng thái
dtparam=act_led_activelow=off
gpu_mem=16
disable_splash=1
arm_freq=800                        # cố định xung nhịp: không đổi tần số giữa chừng gây jitter
arm_freq_min=800
force_turbo=0

# GIỮ NGUYÊN (cổng COM qua USB gadget):
#   [all]
#   dtoverlay=dwc2
```

**HDMI** (cần kiểm chứng trên ảnh hệ điều hành của bạn, tôi không kiểm chứng được ở đây): xoá
`dtoverlay=vc4-kms-v3d`, `max_framebuffers=2`, `disable_fw_kms_setup=1`, `camera_auto_detect=1`,
`display_auto_detect=1`. Bỏ KMS còn giải phóng vùng CMA 256 MB (RAM đang thiếu). Hệ quả: hết giao diện
desktop/HDMI, nên chỉ làm khi đã chạy không màn hình (`scripts/install_service.sh --headless`). Nếu HDMI vẫn
sáng sau khi bỏ KMS, thử thêm `hdmi_blanking=2`; nếu không thấy tác dụng thì giữ nguyên, đừng thử thêm.

Hoàn tác mọi thứ: khôi phục bản sao lưu `config.txt`. Một cổng SSH/COM còn sống là lưới an toàn.

### `/boot/firmware/cmdline.txt` (một dòng duy nhất, thêm vào cuối)

```
quiet loglevel=3 isolcpus=2,3 irqaffinity=0,1
```

Giữ nguyên `modules-load=dwc2,g_serial` (cổng COM USB). **Không thêm** `nohz_full=` hay `rcu_nocbs=`: kernel
của bạn (`6.18.50+rpt-rpi-v8`) không bật `CONFIG_NO_HZ_FULL`, nên chúng không có tác dụng. Kernel là `PREEMPT` đầy
đủ nhưng **không phải `PREEMPT_RT`**, nên độ trễ xấu nhất phải đo bằng `cyclictest` (mục 4).

Sau `isolcpus=2,3`, hệ điều hành không xếp tiến trình nào lên nhân 2–3 trừ khi bạn ghim (`taskset`): gateway,
model ONNX, OLED sẽ chỉ chạy trên nhân 0–1 (inference chậm hơn).

### `scripts/rt_setup.sh`

```bash
sudo scripts/rt_setup.sh apply     # tắt dịch vụ thừa, tmpfs, sysctl, governor, định tuyến IRQ
sudo scripts/rt_setup.sh status
sudo scripts/rt_setup.sh revert
```

- Tắt (khi tồn tại): bluetooth, hciuart, avahi, ModemManager, triggerhappy, packagekit, udisks2, rpcbind, nfs-blkmap,
  các timer apt/man-db/e2scrub/fstrim. **Giữ:** ssh, NetworkManager, wpa_supplicant, `bp-monitor`,
  `serial-getty@ttyGS0`.
- `/tmp` (48 MB) và `/var/log` (24 MB) thành tmpfs, journald chỉ lưu RAM (16 MB). **Mất toàn bộ log mỗi lần khởi động
  lại**, kể cả `journalctl -u bp-monitor` và dấu vết khi sập. `fstab` được sao lưu và tự khôi phục nếu `mount -a` lỗi.
- `vm.swappiness=20` (swap là zram nên không đặt quá thấp), giảm tần suất ghi SD, tắt watchdog (gây jitter).
- Governor `performance`. **Cả 4 nhân dùng chung một vùng xung nhịp**, nên không thể đặt riêng cho nhân 2–3.
- IRQ: mọi thứ về nhân 0–1, riêng IRQ của I2C về nhân 2 (cùng nhân với luồng thu).
- Không đưa `current_session.db` lên tmpfs: ~0.4 MB/phút, lên tới vài chục MB/giờ, sẽ ăn RAM.

## 2. ADS1115: đọc luân phiên single-shot và bù lệch MUX

Mỗi lần ghi cấu hình với OS=1 khởi động lại bộ chuyển đổi **và reset bộ lọc số**, nên kết quả không chứa mẫu của
kênh trước: không có độ trễ ổn định MUX nào trong phần số cần chờ. Cách duy nhất để đọc phải giá trị cũ là
đọc thanh ghi kết quả *trước khi* chuyển đổi xong (lúc đó nó còn giữ giá trị của kênh trước). Vì vậy `Ads1115Driver`
chỉ nhận kết quả sau khi bit OS trong thanh ghi cấu hình đọc về 1. Crosstalk **tương tự** (điện tích bơm vào khi MUX
chuyển) không sửa được bằng phần mềm: cần nguồn tín hiệu trở kháng thấp (đệm, dưới ~1 kΩ).

Chuỗi một chu kỳ 4 ms (`rt_pipeline.cpp`, luồng `producerMain`), mốc tuyệt đối `clock_nanosleep(TIMER_ABSTIME)`:

| Bước | Việc | Ghi chú |
| --- | --- | --- |
| 1 | ghi cấu hình AIN0 | lấy `t_start` ngay khi ioctl trả về |
| 2 | ngủ đến `t_start + 1.2 ms` | |
| 3 | đọc cờ OS (lặp ≤ 8 lần, cách 60 µs) rồi đọc kết quả | một `I2C_RDWR` có repeated-start, nguyên tử |
| 4–6 | như 1–3 cho AIN1 | `t_start` riêng |

**Mốc thời gian mỗi kênh:** bộ điều chế delta-sigma tích phân suốt thời gian chuyển đổi nên giá trị được đặt ở
giữa: `t_mẫu = t_start + 581 µs` (nửa của 1.163 ms). Độ lệch ECG–PPG (~1.5 ms) **không được giả định**: mỗi kênh
mang mốc thời gian riêng và DSP dùng đúng các mốc đó. Phép thử tự kiểm tra cho thấy nếu coi hai kênh lấy mẫu
cùng lúc thì PTT lệch khoảng 1.5 ms, đúng bằng độ lệch đã chèn vào.

## 3. Đường ống C++17

| File | Nội dung |
| --- | --- |
| `rt/rt_common.hpp` | `SamplePair` 32 byte, chu kỳ 4 ms |
| `rt/spsc_ring_buffer.hpp` | hàng đợi SPSC không khoá, đầu/đuôi trên các dòng cache 64 byte riêng |
| `rt/rt_utils.*` | `CLOCK_MONOTONIC`, ngủ tuyệt đối, ghim nhân + `SCHED_FIFO`, `mlockall` |
| `rt/ads1115_driver.*` | driver `ioctl(I2C_RDWR)` |
| `rt/biquad.hpp` | biquad RBJ (HP/LP/notch), độ chính xác kép |
| `rt/ptt_dsp.*` | bộ dò R-peak, bộ dò chân xung PPG, `PttPipeline` |
| `rt/rt_pipeline.cpp` | luồng thu (nhân 2, FIFO 80), luồng DSP (nhân 3, FIFO 70), thống kê, `--selftest` |

```bash
cd rt && make               # -O3 -march=armv8-a+crc -mtune=cortex-a53
make test                   # tự kiểm tra, không cần phần cứng
make check-auto             # không có từ khoá `auto`
sudo systemctl stop bp-monitor && sudo ./rt_pipeline --duration 60
```

**Bộ lọc nhân quả, bù trễ.** ECG: HP 0.67 Hz, LP 30 Hz, notch 50 Hz (cùng góc cắt với ECG lưu trong gateway).
PPG: HP 0.2 Hz, LP 20 Hz. Hai chuỗi trễ khác nhau nên nếu không bù thì PTT bị lệch trực tiếp. Hai phát hiện từ kiểm tra:

1. Trừ "độ trễ nhóm tại một tần số" là **sai**: độ trễ nhóm của chuỗi PPG ở 3 Hz là 42.6 ms nhưng điểm chân xung chỉ dịch
   16 ms, nên bù theo cách đó làm PTT lệch −40 ms. Thay vào đó, lúc khởi tạo chương trình cho một chuỗi nhịp mẫu đi
   qua *đúng bộ lọc và đúng thuật toán dò*, đo độ dịch thực của điểm đặc trưng rồi dùng làm giá trị bù (ECG 7.4 ms,
   PPG 9.3 ms).
2. Bộ lọc PPG theo băng của model (HP 0.7 Hz) làm chân xung dịch tới **29 ms tuỳ hình dạng xung**; HP 0.2 Hz chỉ còn ~3 ms.
   Vì vậy chuỗi này **không** dùng băng 0.7–10 Hz của model.

**Phát hiện:** R-peak bằng đạo hàm → bình phương → trung bình trượt, ngưỡng thích nghi, rồi tinh chỉnh bằng parabol.
Chân xung PPG bằng giao điểm tiếp tuyến: tiếp tuyến tại điểm dốc nhất cắt đường nền (đi lùi từ điểm dốc nhất đến
chỗ độ dốc < 5 % cực đại). Không báo kết quả trong 6 s đầu (bộ lọc chưa ổn định) và loại PTT ngoài 30–550 ms. Khi có mẫu hỏng (lỗi bus,
quá hạn) thì bỏ nhịp đang xử lý thay vì nội suy qua lỗ hổng. Giới hạn: nhịp tim trên khoảng 100 lần/phút có thể mất nhịp.

## 4. Kiểm chứng và đo

```bash
# Bus I2C: thấy 0x3c (OLED) và 0x48 (ADS1115); đọc tốc độ cấu hình (400000 = 00 06 1a 80)
sudo i2cdetect -y 1
P=$(tr -d '\0' </proc/device-tree/aliases/i2c1); od -An -tx1 /proc/device-tree$P/clock-frequency

# Cách ly CPU và IRQ
cat /sys/devices/system/cpu/isolated                  # kỳ vọng: 2-3
grep i2c /proc/interrupts; cat /proc/irq/<số IRQ>/smp_affinity

# Chính sách lập lịch và nhân của từng luồng (cột cls=FF là SCHED_FIFO, psr là nhân)
ps -eLo pid,tid,cls,rtprio,psr,comm | grep -E "PID|rt_pipeline"
taskset -cp <tid>;  chrt -p <tid>

# Độ trễ thời gian thực của hệ thống (cần: sudo apt install rt-tests)
sudo cyclictest -m -p 95 -a 2,3 -t 2 -i 1000 -D 60 -q

# Nhiệt độ, xung nhịp, điện áp, tụt nguồn (0x0 = không bị giảm xung/sụt áp)
vcgencmd measure_temp; vcgencmd measure_clock arm; vcgencmd measure_volts core; vcgencmd get_throttled
```

`rt_pipeline` tự in khi thoát: số cặp, tốc độ thực (Hz/kênh), số lần trễ chu kỳ (`overruns`), số mẫu rơi khỏi hàng đợi,
lỗi bus, số lần hỏi bit OS cho mỗi chuyển đổi, và độ trễ thức dậy (trung bình, p99, tối đa). Dòng điện **không đo được**
bằng `vcgencmd` trên Zero 2 W: dùng đồng hồ USB hoặc INA219 nếu muốn đo mức tiêu thụ pin.

## 5. Đã kiểm chứng và chưa kiểm chứng

**Đã kiểm chứng:** biên dịch sạch với `-Wall -Wextra -Wpedantic -Wshadow`; không có `auto`; `make test` đạt trên tín
hiệu tổng hợp (ECG + PPG có nhiễu, trôi nền, hum 50 Hz, jitter ±150 µs, lệch kênh 1.55 ms): sai lệch PTT trung bình
−0.1 đến +1.2 ms (tối đa 2.3 ms) với ba hình dạng xung, trong đó hai hình khác xung mẫu dùng để hiệu chuẩn.

**Chưa kiểm chứng:** tốc độ 250 Hz (cần bus 400 kHz, xem mục 6), tác động của OLED lên nhịp
lấy mẫu, các cấu hình `config.txt`/`cmdline.txt`, và `rt_setup.sh`. Chưa có điện cực nên R-peak và PTT chưa được
thử trên ECG thật; tín hiệu tổng hợp không thay được độ biến thiên của người thật.

## 6. Kết quả chạy trên phần cứng (2026-11-20, chưa có điện cực ECG, bus I2C 100 kHz, chưa `isolcpus`)

| Lần chạy | Kết quả |
| --- | --- |
| `--duration 60`, chu kỳ 4 ms, `SCHED_FIFO`, ghim nhân 2/3 | **125.0 Hz/kênh, 7504/7504 chu kỳ bị trễ**: mỗi cặp tốn giữa 4 và 8 ms nên mỗi chu kỳ mất một khe. 0 lỗi bus, 0 timeout, 0 mẫu rơi. Độ trễ thức dậy: trung bình 13.4 µs, p99 50 µs, tối đa 375 µs. 1.00 lần hỏi bit OS cho mỗi chuyển đổi. |
| `--no-rt --period-us 6000 --duration 30` | **164.9 Hz/kênh (mục tiêu 166.7), 48 chu kỳ trễ (1 %)**, không ghim nhân nên tối đa 2.9 ms. ECG bị chặn: 0 nhịp, 0 PTT, 29 khối ECG xấu. |

**Nguyên nhân bus:** tốc độ bus đọc từ device tree là `00 01 86 a0` = 100 kHz (chưa áp `i2c_arm_baudrate=400000`).
Ở 100 kHz mỗi lần đọc thanh ghi ~0.5 ms, một kênh ~2.6 ms, một cặp ~5.2 ms, nên 4 ms không đạt. Bản thiết kế
(~3.5 ms/cặp) chỉ đúng ở 400 kHz. Cho đến khi áp `config.txt`, dùng `--period-us 6000`.

**Phát hiện nghiêm trọng:** lần chạy đầu in 137 giá trị PTT (73–533 ms, RR 160–485 ms) dù ECG không có tín hiệu
(76 % mẫu nằm ở hai mức nguồn): bộ dò R-peak chạy trên sóng vuông và đường ống in ra số liệu vô nghĩa. Đã thêm
chốt chặn: (1) mỗi giây xét ECG thô, phẳng hoặc ≥ 50 % mẫu ở mức nguồn thì xoá trạng thái và không xuất PTT, in thông báo
một lần khi trạng thái đổi; (2) loại PTT khi RR ngoài 0.3–2.0 s hoặc PTT > 0.9·RR. Self-test có hai ca ECG rác với PPG
tốt, phải ra 0 giá trị. PPG thật có tín hiệu (0.9–2.5 V).

### 6.1 Cảnh báo: 400 kHz từng làm PPG sai dạng sóng (báo cáo của người dùng, chưa tái hiện, chưa rõ nguyên nhân)

Tốc độ bus chỉ đổi tốc độ *chuyển kết quả số* ra khỏi ADS1115; phép chuyển đổi tương tự bên trong chip không đổi, nên về lý
thuyết giá trị đo không phụ thuộc tốc độ bus. Nếu hình dạng PPG đổi thì có một thứ khác đi cùng, chưa xác định được. Các giả thuyết,
xếp theo độ khả dĩ (tất cả chưa kiểm chứng):

1. **Toàn vẹn tín hiệu I2C ở 400 kHz** (điện trở kéo lên, dây dài, điện dung bus lớn khi có thêm OLED): sườn lên quá chậm làm bit sai.
   Triệu chứng là gai nhọn hoặc lỗi đọc (`sensor` báo `-1` và gửi `GAP`), thường không phải một đường cong mượt nhưng sai hình.
2. **Nhiễu xuyên kênh tương tự giữa AIN0 và AIN1:** ECG đang ghim ở mức nguồn (0 ↔ 3.2 V) ngay cạnh kênh PPG; nếu PPG có trở kháng nguồn cao
   thì điện tích bơm khi MUX chuyển có thể in dạng ECG lên PPG. Cơ chế này không phụ thuộc tốc độ bus, nhưng đổi thời gian giữa các lần chuyển.
3. **OLED dùng chung bus** làm trễ lấy mẫu; ở 100 kHz việc vẽ lại một khung còn lâu hơn nên không giải thích được vì sao 400 kHz xấu hơn.

Mã đọc hiện tại (`src/sensor/read_sensor.c`) chờ cố định 1.5 ms sau khi ghi cấu hình (lớn hơn 1.29 ms trong trường hợp xấu nhất), nên không
phụ thuộc thời gian truyền: đọc phải giá trị cũ vì bus nhanh là **không** khả dĩ với mã này.

**Cách kiểm chứng (A/B, cùng ngón tay, cùng vị trí):** chụp 30 s PPG thô ở 100 kHz, đổi sang 400 kHz (cần `sudo` và khởi động lại),
chụp lại; so sánh biên độ, phổ, số `GAP`, và `dmesg | grep -i i2c`. Chỉ giữ 400 kHz nếu hai bản chụp giống nhau.
**Phương án không cần 400 kHz:** giữ 100 kHz và chu kỳ 6 ms (~167 Hz/kênh, PTT vẫn nội suy dưới 1 ms trên tín hiệu tổng hợp), hoặc thử 200 kHz.
