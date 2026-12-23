/*
 * ESP32 PPG front-end for the Blood-Pressure-monitoring Raspberry Pi.
 *
 * Reads two analog channels from an ADS1115 at exactly 125 Hz and writes one
 * framed text line per sample to a serial port.  tools/serial_bridge.py on the
 * Pi checks the frames and forwards them to bin/gateway.
 *
 *   $<seq>,<aux>,<ppg>*<HH>\n
 *
 *   seq  uint16 tick counter.  It advances every 8 ms whether or not a sample
 *        could be sent, so the Pi sees every missing sample as a hole in seq
 *        and turns it into a GAP instead of silently shortening the window.
 *   aux  ADS1115 AIN0, volts.  Second PPG channel.
 *   ppg  ADS1115 AIN1, volts.  First PPG channel.
 *   HH   XOR of the bytes between '$' and '*', two hex digits.
 *
 * The Pi records both and gives no SBP/DBP: the model needs an ECG, which this
 * board does not send.
 *
 * Same channel order and units (volts, +-4.096 V range, 860 SPS) as
 * src/sensor/read_sensor.c, except that AIN0 is an ECG there.
 * Send the RAW signal: the Pi band-pass filters it itself.
 *
 * Wiring (default pins)
 *   ADS1115  VDD 3V3, GND, SDA GPIO21, SCL GPIO22, ADDR GND (0x48)
 *   to Pi    USB cable (Serial), or UART2: ESP GPIO17 (TX2) -> Pi GPIO15 (RXD),
 *            ESP GPIO16 (RX2) <- Pi GPIO14 (TXD), GND to GND.  Both are 3.3 V.
 *
 * Do not print anything else on the data port: the bridge discards stray
 * lines, but every one is a line that is not a sample.
 *
 * Board: "ESP32 Dev Module" (Arduino-ESP32 2.x or 3.x).  No extra libraries.
 */

#include <Wire.h>
#include "esp_timer.h"

// --- configuration ---------------------------------------------------------

// Data port.  Serial = USB / UART0.  For the GPIO UART use Serial2 and call
// DATA.begin(BAUD, SERIAL_8N1, 16, 17) in setup().
#define DATA Serial
static const uint32_t BAUD = 115200;

static const int      SDA_PIN = 21;
static const int      SCL_PIN = 22;
static const uint8_t  ADS_ADDR = 0x48;

// Must equal BP_FS_HZ in include/bpmon/config.h (125 Hz -> 8000 us).
static const uint32_t SAMPLE_PERIOD_US = 8000;

// --- ADS1115 ---------------------------------------------------------------

static const uint8_t  REG_CONVERSION = 0x00;
static const uint8_t  REG_CONFIG     = 0x01;

static const uint16_t OS_SINGLE   = 0x8000;
static const uint16_t MUX_AIN0    = 4 << 12;
static const uint16_t MUX_AIN1    = 5 << 12;
static const uint16_t PGA_4_096V  = 1 << 9;
static const uint16_t MODE_SINGLE = 1 << 8;
static const uint16_t DR_860SPS   = 7 << 5;
static const uint16_t COMP_OFF    = 0x0003;

static bool ads_write16(uint8_t reg, uint16_t value) {
  Wire.beginTransmission(ADS_ADDR);
  Wire.write(reg);
  Wire.write((uint8_t)(value >> 8));
  Wire.write((uint8_t)(value & 0xFF));
  return Wire.endTransmission() == 0;
}

static bool ads_read16(uint8_t reg, uint16_t &value) {
  Wire.beginTransmission(ADS_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)ADS_ADDR, 2) != 2) return false;
  uint8_t hi = Wire.read();
  uint8_t lo = Wire.read();
  value = ((uint16_t)hi << 8) | lo;
  return true;
}

// One single-shot conversion.  Returns false on any I2C error or if the chip
// does not finish in time, so the caller can report a hole rather than a value.
static bool ads_read_volts(uint16_t mux, float &volts) {
  const uint16_t cfg = OS_SINGLE | mux | PGA_4_096V | MODE_SINGLE |
                       DR_860SPS | COMP_OFF;
  if (!ads_write16(REG_CONFIG, cfg)) return false;

  // 860 SPS converts in ~1.2 ms; poll the OS bit instead of guessing.
  const uint32_t t0 = micros();
  uint16_t status = 0;
  do {
    delayMicroseconds(150);
    if (!ads_read16(REG_CONFIG, status)) return false;
    if (micros() - t0 > 4000) return false;
  } while (!(status & 0x8000));

  uint16_t raw;
  if (!ads_read16(REG_CONVERSION, raw)) return false;
  volts = (int16_t)raw * 4.096f / 32768.0f;
  return true;
}

// --- sampling clock --------------------------------------------------------
//
// A periodic esp_timer wakes the loop task.  The timer keeps its own absolute
// schedule, so time spent in I2C does not accumulate into the period.  Each
// wake-up carries a count: if the loop was late, several ticks pile up and
// the extra ones show up as skipped seq values.

static TaskHandle_t loop_task;

static void on_tick(void *) {
  xTaskNotifyGive(loop_task);
}

static uint32_t next_seq = 0;    // ticks seen so far

// --- output ----------------------------------------------------------------

static void send_frame(uint16_t seq, float aux, float ppg) {
  char body[48];
  int n = snprintf(body, sizeof(body), "%u,%.5f,%.5f", (unsigned)seq, aux, ppg);
  if (n <= 0 || n >= (int)sizeof(body)) return;

  uint8_t cs = 0;
  for (int i = 0; i < n; i++) cs ^= (uint8_t)body[i];

  char frame[64];
  int m = snprintf(frame, sizeof(frame), "$%s*%02X\n", body, cs);
  if (m > 0 && m < (int)sizeof(frame)) DATA.write((const uint8_t *)frame, m);
}

void setup() {
  DATA.begin(BAUD);
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(400000);
  Wire.setTimeOut(5);              // ms; a stuck bus must not hang the loop

  // Leading newline ends any half-written line from the boot ROM; #BOOT tells
  // the bridge that seq restarts here and the window in progress is void.
  DATA.print("\n#BOOT\n");

  loop_task = xTaskGetCurrentTaskHandle();

  esp_timer_create_args_t args = {};
  args.callback = on_tick;
  args.name = "ppg125";
  esp_timer_handle_t timer;
  esp_timer_create(&args, &timer);
  esp_timer_start_periodic(timer, SAMPLE_PERIOD_US);
}

void loop() {
  // Blocks until the next tick.  n > 1 means we were late by n-1 ticks.
  uint32_t n = ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
  next_seq += n;
  uint16_t seq = (uint16_t)(next_seq - 1);

  float aux, ppg;
  if (!ads_read_volts(MUX_AIN0, aux)) return;   // no frame: seq has a hole
  if (!ads_read_volts(MUX_AIN1, ppg)) return;

  send_frame(seq, aux, ppg);
}
