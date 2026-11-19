#!/usr/bin/env python3
"""Show the latest SBP/DBP on an I2C OLED (SSD1306/SH1106, 128x64).

Reads estimates from current_session.db, the same source the GUI used, so it
runs next to the gateway without touching the single SQLite writer.

    python tools/oled_display.py            # bus 1, address 0x3c
    python tools/oled_display.py --test     # draw a test pattern and exit

Environment: BP_OLED_BUS (1), BP_OLED_ADDR (0x3c), BP_OLED_CTRL (ssd1306 or
sh1106), BP_OLED_FLIP (1 rotates 180 degrees).

Display rules, from the failure mode this codebase keeps hitting (a confident
wrong number): the last reading stays in the normal style; staleness and
trust problems are shown as text only. A reading that is not calibrated or is
tagged low-confidence carries a banner on the top line. The OLED cannot see
the model's "ERR ..." replies (they go to the gateway log), so a window the
model refuses shows up only as a growing "ago" counter.

Research and education only: not a blood-pressure measuring device.
"""

import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFont

from bpmon_shared.core import Estimate, current_session_max_sample_id, fetch_estimates

WIDTH, HEIGHT = 128, 64
POLL_S = 1.0
STALE_AFTER_S = 30  # estimates arrive about every 10 s
NO_SIGNAL_AFTER_S = 5  # samples arrive at 125 Hz; this long without one is a fault
WINDOW_SAMPLES = 1250  # one model block: 10 s at 125 Hz (config.h BP_WINDOW_SAMPLES)
NO_DATA_HINT_AFTER_S = 40


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)), 0)


class Oled:
    """Minimal SSD1306/SH1106 driver over smbus2 (no luma, to save RAM)."""

    def __init__(self, bus: int, addr: int, sh1106: bool, flip: bool) -> None:
        from smbus2 import SMBus

        self.bus = SMBus(bus)
        self.addr = addr
        self.col_offset = 2 if sh1106 else 0
        self._last = b""
        self._cmd(
            0xAE, 0xD5, 0x80, 0xA8, HEIGHT - 1, 0xD3, 0x00, 0x40,
            0x8D, 0x14, 0x20, 0x02,
            *((0xA0, 0xC0) if flip else (0xA1, 0xC8)),
            0xDA, 0x12, 0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40,
            0xA4, 0xA6, 0xAF,
        )

    def _cmd(self, *cmds: int) -> None:
        for c in cmds:
            self.bus.write_byte_data(self.addr, 0x00, c)

    def show(self, image: Image.Image) -> None:
        pixels = image.convert("1").load()
        frame = bytearray()
        for page in range(HEIGHT // 8):
            for x in range(WIDTH):
                byte = 0
                for bit in range(8):
                    if pixels[x, page * 8 + bit]:
                        byte |= 1 << bit
                frame.append(byte)
        frame = bytes(frame)
        if frame == self._last:
            return  # I2C is slow; only send real changes
        for page in range(HEIGHT // 8):
            col = self.col_offset
            self._cmd(0xB0 + page, col & 0x0F, 0x10 | (col >> 4))
            row = frame[page * WIDTH:(page + 1) * WIDTH]
            for i in range(0, WIDTH, 30):
                self.bus.write_i2c_block_data(self.addr, 0x40, list(row[i:i + 30]))
        self._last = frame

    def off(self) -> None:
        try:
            self.show(Image.new("1", (WIDTH, HEIGHT)))
            self._cmd(0xAE)
        except OSError:
            pass


def _font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for base in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu"):
        try:
            return ImageFont.truetype(f"{base}/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


BIG, SMALL = _font(30), _font(10, bold=False)


def _centered(draw: ImageDraw.ImageDraw, y: int, text: str, font, fill=1) -> None:
    width = draw.textlength(text, font=font)
    draw.text(((WIDTH - width) / 2, y), text, font=font, fill=fill)


def banner(draw: ImageDraw.ImageDraw, text: str) -> None:
    draw.rectangle((0, 0, WIDTH, 12), fill=1)
    _centered(draw, 1, text, SMALL, fill=0)


def progress_bar(draw: ImageDraw.ImageDraw, y: int, fraction: float) -> None:
    draw.rectangle((10, y, WIDTH - 11, y + 7), outline=1)
    inner = int((WIDTH - 24) * max(0.0, min(fraction, 1.0)))
    if inner:
        draw.rectangle((12, y + 2, 11 + inner, y + 5), fill=1)


def render_startup(elapsed_s: float) -> Image.Image:
    """Screen 1: the program is up, nothing has been measured yet."""
    image = Image.new("1", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    _centered(draw, 2, "BP Monitor", _font(16))
    big = _font(18)
    # "Starting" stays put; only the dots after it animate.
    left = (WIDTH - draw.textlength("Starting", font=big)) / 2
    draw.text((left, 24), "Starting", font=big, fill=1)
    draw.text((left + draw.textlength("Starting", font=big) + 1, 24),
              "." * (int(elapsed_s) % 4), font=big, fill=1)
    if elapsed_s > NO_DATA_HINT_AFTER_S:
        _centered(draw, 50, "no sensor data", SMALL)
    return image


def render_waiting(samples: int, signal_ok: bool) -> Image.Image:
    """Screen 2: signal is coming in, the first result is not ready yet."""
    image = Image.new("1", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    if not signal_ok:
        banner(draw, "NO SIGNAL")
        _centered(draw, 20, "Sensor stopped", SMALL)
        _centered(draw, 36, "check wiring", SMALL)
        return image
    if samples < WINDOW_SAMPLES:
        _centered(draw, 4, "Reading signal", _font(13))
        progress_bar(draw, 28, samples / WINDOW_SAMPLES)
        _centered(draw, 42, f"{samples // 125} / 10 s", SMALL)
    else:
        _centered(draw, 4, "Analysing", _font(13))
        _centered(draw, 28, "Waiting for result", SMALL)
        progress_bar(draw, 42, (samples % WINDOW_SAMPLES) / WINDOW_SAMPLES)
    return image


def render(
    estimate: Estimate | None,
    age_s: float,
    started: float,
    samples: int = 0,
    sample_age_s: float = 0.0,
) -> Image.Image:
    if estimate is None:
        if samples == 0:
            return render_startup(time.monotonic() - started)
        return render_waiting(samples, sample_age_s <= NO_SIGNAL_AFTER_S)

    image = Image.new("1", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)

    if not estimate.calibrated:
        banner(draw, "NOT CALIBRATED")
    elif estimate.low_quality:
        banner(draw, "LOW CONFIDENCE")
    else:
        draw.text((2, 1), "SBP/DBP mmHg", font=SMALL, fill=1)

    _centered(draw, 15, f"{estimate.sbp:.0f}/{estimate.dbp:.0f}", BIG)

    ago = f"{int(age_s)}s ago" if age_s < 120 else f"{int(age_s // 60)} min ago"
    # Nothing is drawn while the reading is fresh; only a problem gets text.
    if sample_age_s > NO_SIGNAL_AFTER_S:
        _centered(draw, 52, "SENSOR STOPPED", SMALL)
    elif age_s > STALE_AFTER_S:
        _centered(draw, 52, f"NO UPDATE {ago}", SMALL)
    return image


def test_pattern() -> Image.Image:
    image = Image.new("1", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), outline=1)
    _centered(draw, 8, "OLED OK", _font(18))
    _centered(draw, 36, "120/80", _font(18))
    return image


def main() -> int:
    bus = _env_int("BP_OLED_BUS", 1)
    addr = _env_int("BP_OLED_ADDR", 0x3C)
    sh1106 = os.environ.get("BP_OLED_CTRL", "ssd1306").lower() == "sh1106"
    flip = os.environ.get("BP_OLED_FLIP", "0") == "1"

    try:
        oled = Oled(bus, addr, sh1106, flip)
    except (OSError, ImportError) as exc:
        print(f"OLED not available (bus {bus}, addr {addr:#x}): {exc}", file=sys.stderr)
        return 1

    if "--test" in sys.argv:
        oled.show(test_pattern())
        return 0

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    started = time.monotonic()
    last_id = 0
    last: Estimate | None = None
    last_seen = started
    samples, samples_seen = 0, started
    oled.show(render_startup(0.0))  # first thing on screen, before the DB exists
    try:
        while True:
            for est in fetch_estimates(last_id):
                last_id, last, last_seen = est.row_id, est, time.monotonic()
            now = current_session_max_sample_id()
            if now != samples:
                samples, samples_seen = now, time.monotonic()
            clock = time.monotonic()
            oled.show(render(last, clock - last_seen, started, samples, clock - samples_seen))
            time.sleep(POLL_S)
    except (KeyboardInterrupt, SystemExit):
        pass
    except OSError as exc:
        print(f"OLED I2C error: {exc}", file=sys.stderr)
        return 1
    finally:
        oled.off()
    return 0


if __name__ == "__main__":
    sys.exit(main())
