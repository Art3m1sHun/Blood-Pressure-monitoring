#include "ads1115_driver.hpp"

#include <cstdio>

#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "rt_utils.hpp"

namespace rt {

namespace {

constexpr uint8_t kRegConversion = 0x00;
constexpr uint8_t kRegConfig = 0x01;

constexpr uint16_t kCfgOs = 0x8000;            // write 1: start; read 1: idle (done)
constexpr uint16_t kCfgPga4096 = 0x1 << 9;     // +/-4.096 V
constexpr uint16_t kCfgModeSingle = 0x1 << 8;  // single-shot
constexpr uint16_t kCfgDr860 = 0x7 << 5;       // 860 SPS
constexpr uint16_t kCfgCompDisable = 0x3;      // comparator off, ALERT pin unused

constexpr int kMaxPolls = 8;
constexpr int64_t kPollIntervalNs = 60000;     // 60 us between OS polls

uint16_t buildConfig(Ads1115Driver::Channel channel) noexcept {
    // MUX 100 = AIN0 vs GND, 101 = AIN1 vs GND.
    const uint16_t mux = static_cast<uint16_t>(0x4U + static_cast<uint16_t>(channel));
    return static_cast<uint16_t>(kCfgOs | (mux << 12) | kCfgPga4096 | kCfgModeSingle |
                                 kCfgDr860 | kCfgCompDisable);
}

}  // namespace

Ads1115Driver::Ads1115Driver() noexcept : fd_(-1), address_(0), polls_(0) {}

Ads1115Driver::~Ads1115Driver() { close(); }

bool Ads1115Driver::open(const char* device_path, uint8_t i2c_address) noexcept {
    close();
    fd_ = ::open(device_path, O_RDWR | O_CLOEXEC);
    if (fd_ < 0) {
        std::perror("open i2c device");
        return false;
    }
    address_ = i2c_address;
    uint16_t probe = 0;
    if (!readRegister(kRegConfig, probe)) {
        std::fprintf(stderr, "ADS1115 not answering at 0x%02x on %s\n", i2c_address, device_path);
        close();
        return false;
    }
    return true;
}

void Ads1115Driver::close() noexcept {
    if (fd_ >= 0) {
        ::close(fd_);
        fd_ = -1;
    }
}

bool Ads1115Driver::writeRegister(uint8_t reg, uint16_t value) noexcept {
    uint8_t buffer[3];
    buffer[0] = reg;
    buffer[1] = static_cast<uint8_t>(value >> 8);
    buffer[2] = static_cast<uint8_t>(value & 0xFFU);

    struct i2c_msg message;
    message.addr = address_;
    message.flags = 0;
    message.len = 3;
    message.buf = buffer;

    struct i2c_rdwr_ioctl_data transfer;
    transfer.msgs = &message;
    transfer.nmsgs = 1;
    return ::ioctl(fd_, I2C_RDWR, &transfer) == 1;
}

bool Ads1115Driver::readRegister(uint8_t reg, uint16_t& value) noexcept {
    uint8_t pointer = reg;
    uint8_t data[2] = {0, 0};

    struct i2c_msg messages[2];
    messages[0].addr = address_;
    messages[0].flags = 0;
    messages[0].len = 1;
    messages[0].buf = &pointer;
    messages[1].addr = address_;
    messages[1].flags = I2C_M_RD;
    messages[1].len = 2;
    messages[1].buf = data;

    // One ioctl = write pointer + repeated start + read, atomic on the bus so
    // the OLED (same bus) cannot slip a transfer between the two halves.
    struct i2c_rdwr_ioctl_data transfer;
    transfer.msgs = messages;
    transfer.nmsgs = 2;
    if (::ioctl(fd_, I2C_RDWR, &transfer) != 2) {
        return false;
    }
    value = static_cast<uint16_t>((static_cast<uint16_t>(data[0]) << 8) | data[1]);
    return true;
}

bool Ads1115Driver::startConversion(Channel channel, int64_t& t_started_ns) noexcept {
    const bool ok = writeRegister(kRegConfig, buildConfig(channel));
    t_started_ns = nowNs();
    return ok;
}

Ads1115Driver::ReadStatus Ads1115Driver::readConversion(int64_t t_started_ns,
                                                        int16_t& raw) noexcept {
    sleepUntilNs(t_started_ns + kFirstPollDelayNs);

    for (int attempt = 0; attempt < kMaxPolls; ++attempt) {
        uint16_t config = 0;
        ++polls_;
        if (!readRegister(kRegConfig, config)) {
            return ReadStatus::BusError;
        }
        if ((config & kCfgOs) != 0U) {
            uint16_t value = 0;
            if (!readRegister(kRegConversion, value)) {
                return ReadStatus::BusError;
            }
            raw = static_cast<int16_t>(value);
            return ReadStatus::Ok;
        }
        sleepUntilNs(nowNs() + kPollIntervalNs);
    }
    return ReadStatus::Timeout;
}

}  // namespace rt
