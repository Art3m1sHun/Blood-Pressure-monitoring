#ifndef LOGGER_HPP
#define LOGGER_HPP

#include <cstdio>
#include <cstdarg>
#include <string>
#include <unordered_map>
#include <mutex>
#include <chrono>
#include <iomanip>
#include <sstream>
#include <thread>
class Logger {
public:
    enum Level { NONE = 0, ERROR, WARN, INFO, DEBUG, VERBOSE };
    static void setGlobalLevel(Level level) {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_globalLevel = level;
    }
    static void setLevel(const std::string& tag, Level level) {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_tagLevels[tag] = level;
    }
    static Level getLevel(const std::string& tag) {
        auto it = m_tagLevels.find(tag);
        if (it != m_tagLevels.end())
            return it->second;

        return m_globalLevel;
    }
    static void log(Level level, const char* tag, const char* fmt, ...) {
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            if (level > m_globalLevel)
                return;
            auto it = m_tagLevels.find(tag);
            Level tagLevel = (it != m_tagLevels.end()) ? it->second : m_globalLevel;

            if (level > tagLevel)
                return;
        }
        static const char* levelStr[] = {"", "E", "W", "I", "D", "V"};
        va_list args;
        va_start(args, fmt);
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            auto tid = std::this_thread::get_id();
            printf("%s%c (%s) %s: ", levelColor(level), levelStr[level][0], getTimestamp().c_str(),
                   tag);
            vprintf(fmt, args);
            printf("%s\n", COLOR_RESET);
        }
        va_end(args);
    }
    static std::string getTimestamp() {
        auto now = std::chrono::system_clock::now();
        auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()) %
                  std::chrono::milliseconds(1000);

        auto tt = std::chrono::system_clock::to_time_t(now);

        std::tm tm;
        localtime_r(&tt, &tm);

        std::ostringstream oss;
        oss << std::put_time(&tm, "%Y-%m-%d %H:%M:%S") << '.' << std::setw(3) << std::setfill('0')
            << ms.count();

        return oss.str();
    }

    static const char* levelColor(Level level) {
        switch (level) {
        case ERROR:
            return COLOR_RED;

        case WARN:
            return COLOR_YELLOW;

        case INFO:
            return COLOR_GREEN;

        case DEBUG:
            return COLOR_BLUE;

        case VERBOSE:
            return COLOR_WHITE;

        default:
            return COLOR_RESET;
        }
    }

private:
    inline static Level m_globalLevel = INFO;
    inline static std::unordered_map<std::string, Level> m_tagLevels;
    inline static std::mutex m_mutex;
    static constexpr const char* COLOR_RESET = "\033[0m";

    static constexpr const char* COLOR_RED = "\033[31m";
    static constexpr const char* COLOR_YELLOW = "\033[33m";
    static constexpr const char* COLOR_GREEN = "\033[32m";
    static constexpr const char* COLOR_BLUE = "\033[34m";
    static constexpr const char* COLOR_WHITE = "\033[37m";
};

#define LOGE(tag, fmt, ...) Logger::log(Logger::ERROR, tag, fmt, ##__VA_ARGS__)

#define LOGW(tag, fmt, ...) Logger::log(Logger::WARN, tag, fmt, ##__VA_ARGS__)

#define LOGI(tag, fmt, ...) Logger::log(Logger::INFO, tag, fmt, ##__VA_ARGS__)

#define LOGD(tag, fmt, ...) Logger::log(Logger::DEBUG, tag, fmt, ##__VA_ARGS__)

#define LOGV(tag, fmt, ...) Logger::log(Logger::VERBOSE, tag, fmt, ##__VA_ARGS__)

// for overriding the log level for specific tags
#define logE(tag, fmt, ...) Logger::log(Logger::ERROR, tag, fmt, ##__VA_ARGS__)

#define logW(tag, fmt, ...) Logger::log(Logger::WARN, tag, fmt, ##__VA_ARGS__)

#define logI(tag, fmt, ...) Logger::log(Logger::INFO, tag, fmt, ##__VA_ARGS__)

#define logD(tag, fmt, ...) Logger::log(Logger::DEBUG, tag, fmt, ##__VA_ARGS__)

#define logV(tag, fmt, ...) Logger::log(Logger::VERBOSE, tag, fmt, ##__VA_ARGS__)
/*
#include "logger.hpp"

static constexpr const char* TAG_CAM = "CAMERA";
static constexpr const char* TAG_NET = "NETWORK";
static constexpr const char* TAG_UI  = "UI";

Logger::setGlobalLevel(Logger::WARN);

Logger::setLevel(TAG_CAM, Logger::DEBUG);
Logger::setLevel(TAG_UI, Logger::INFO);

LOGD(TAG_CAM, "Capture started");
LOGI(TAG_CAM, "Resolution %dx%d", 1920, 1080);

LOGI(TAG_NET, "Connected");
LOGW(TAG_NET, "Packet loss");

LOGI(TAG_UI, "Window shown");
*/

#endif
