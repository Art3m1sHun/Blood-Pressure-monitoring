// Small POSIX helpers: monotonic clock, absolute sleeps, RT scheduling, memory locking.
#pragma once

#include <cstddef>
#include <cstdint>

namespace rt {

int64_t nowNs() noexcept;                       // clock_gettime(CLOCK_MONOTONIC)
void sleepUntilNs(int64_t absolute_ns) noexcept; // clock_nanosleep(TIMER_ABSTIME), retries on EINTR

// Call from inside the thread that should be pinned.  Returns false (and prints
// the reason to stderr) if the affinity or SCHED_FIFO request is refused.
bool pinAndPrioritize(int cpu, int fifo_priority) noexcept;

// mlockall(MCL_CURRENT | MCL_FUTURE) so page faults never hit the RT loop.
bool lockAllMemory() noexcept;

// Touch `bytes` of stack so it is resident before the RT loop starts.
void prefaultStack(std::size_t bytes) noexcept;

}  // namespace rt
