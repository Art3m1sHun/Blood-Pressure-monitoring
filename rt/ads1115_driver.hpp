// Low-level ADS1115 driver over Linux i2c-dev (ioctl I2C_RDWR), single-shot mode.
//
// Why single-shot, one channel at a time, 860 SPS:
//  * Every config write with OS=1 restarts the converter and resets its digital
//    filter, so a conversion never contains samples of the previous channel.
//    There is no MUX "settling latency" in the digital path to wait out.
//  * The ONLY way to get a stale value is reading the conversion register before
//    the new conversion finished (it then still holds the previous channel).  So
//    a result is accepted only after the OS bit in the config register reads 1.
//  * Analogue crosstalk comes from charge injected by the input MUX switching;
//    keep the source impedance of both sensor outputs low (buffered, < 1 kOhm
//    after any RC) -- software cannot fix that.
#pragma once

#include <cstdint>

namespace rt {

class Ads1115Driver {
public:
    enum class Channel : uint8_t { Ain0 = 0, Ain1 = 1 };
    enum class ReadStatus : uint8_t { Ok, Timeout, BusError };

    // 860 SPS -> 1.163 ms nominal; the datasheet allows +/-10 %.
    static constexpr int64_t kConversionNominalNs = 1163000;
    // The delta-sigma modulator integrates over the whole conversion, so the
    // value is centred half a conversion after it started.
    static constexpr int64_t kSampleCentreOffsetNs = kConversionNominalNs / 2;
    // Sleep this long after the start before the first OS poll.
    static constexpr int64_t kFirstPollDelayNs = 1200000;

    Ads1115Driver() noexcept;
    ~Ads1115Driver();
    Ads1115Driver(const Ads1115Driver&) = delete;
    Ads1115Driver& operator=(const Ads1115Driver&) = delete;

    bool open(const char* device_path, uint8_t i2c_address) noexcept;
    void close() noexcept;

    // Starts a conversion on `channel` (AINx vs GND, +/-4.096 V, 860 SPS).
    // `t_started_ns` is taken the moment the config write returns, i.e. when the
    // converter has just been started.
    bool startConversion(Channel channel, int64_t& t_started_ns) noexcept;

    // Waits for the conversion started at `t_started_ns` (sleeps to the first
    // poll time, then polls the OS bit) and fetches the result.  `raw` is only
    // valid when Ok is returned.
    ReadStatus readConversion(int64_t t_started_ns, int16_t& raw) noexcept;

    uint32_t pollCount() const noexcept { return polls_; }   // statistics

private:
    bool writeRegister(uint8_t reg, uint16_t value) noexcept;
    bool readRegister(uint8_t reg, uint16_t& value) noexcept;

    int fd_;
    uint8_t address_;
    uint32_t polls_;
};

}  // namespace rt
