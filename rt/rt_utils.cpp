#include "rt_utils.hpp"

#include <cerrno>
#include <cstdio>
#include <cstring>

#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#include <time.h>

namespace rt {

int64_t nowNs() noexcept {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<int64_t>(ts.tv_sec) * 1000000000LL + static_cast<int64_t>(ts.tv_nsec);
}

void sleepUntilNs(int64_t absolute_ns) noexcept {
    struct timespec ts;
    ts.tv_sec = static_cast<time_t>(absolute_ns / 1000000000LL);
    ts.tv_nsec = static_cast<long>(absolute_ns % 1000000000LL);
    // An absolute deadline means an interrupted sleep can simply be resumed
    // without accumulating error.
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {
    }
}

bool pinAndPrioritize(int cpu, int fifo_priority) noexcept {
    bool ok = true;

    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(static_cast<std::size_t>(cpu), &set);
    int rc = pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
    if (rc != 0) {
        std::fprintf(stderr, "pin to cpu %d failed: %s\n", cpu, std::strerror(rc));
        ok = false;
    }

    struct sched_param param;
    std::memset(&param, 0, sizeof(param));
    param.sched_priority = fifo_priority;
    rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &param);
    if (rc != 0) {
        std::fprintf(stderr, "SCHED_FIFO %d failed: %s (run as root or grant CAP_SYS_NICE)\n",
                     fifo_priority, std::strerror(rc));
        ok = false;
    }
    return ok;
}

bool lockAllMemory() noexcept {
    if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) {
        std::fprintf(stderr, "mlockall failed: %s\n", std::strerror(errno));
        return false;
    }
    return true;
}

void prefaultStack(std::size_t bytes) noexcept {
    volatile unsigned char buffer[16384];
    std::size_t touched = 0;
    while (touched < bytes) {
        for (std::size_t i = 0; i < sizeof(buffer); i += 4096) {
            buffer[i] = 0;
        }
        touched += sizeof(buffer);
        if (touched >= sizeof(buffer)) {
            break;  // one frame is enough; deeper recursion is not used
        }
    }
}

}  // namespace rt
