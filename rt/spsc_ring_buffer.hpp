// Single-producer / single-consumer lock-free ring buffer.
//
// Storage is part of the object (no heap).  Create it as a static or global so
// it does not sit on a thread stack.  Head and tail live on separate 64-byte
// cache lines (Cortex-A53 line size) to avoid false sharing, and each side
// keeps a cached copy of the other's index so the shared line is only read
// when the buffer looks full/empty.
#pragma once

#include <atomic>
#include <cstddef>

namespace rt {

constexpr std::size_t kCacheLine = 64;

template <typename T, std::size_t Capacity>
class SpscRingBuffer {
    static_assert(Capacity >= 2 && (Capacity & (Capacity - 1)) == 0,
                  "Capacity must be a power of two");

public:
    // Producer thread only.  Returns false (and drops nothing already queued)
    // when the buffer is full.
    bool tryPush(const T& value) noexcept {
        const std::size_t head = head_.load(std::memory_order_relaxed);
        if (head - cached_tail_ >= Capacity) {
            cached_tail_ = tail_.load(std::memory_order_acquire);
            if (head - cached_tail_ >= Capacity) {
                return false;
            }
        }
        storage_[head & kMask] = value;
        head_.store(head + 1, std::memory_order_release);
        return true;
    }

    // Consumer thread only.  Returns false when empty.
    bool tryPop(T& out) noexcept {
        const std::size_t tail = tail_.load(std::memory_order_relaxed);
        if (tail == cached_head_) {
            cached_head_ = head_.load(std::memory_order_acquire);
            if (tail == cached_head_) {
                return false;
            }
        }
        out = storage_[tail & kMask];
        tail_.store(tail + 1, std::memory_order_release);
        return true;
    }

    std::size_t approxSize() const noexcept {
        return head_.load(std::memory_order_acquire) - tail_.load(std::memory_order_acquire);
    }

private:
    static constexpr std::size_t kMask = Capacity - 1;

    alignas(kCacheLine) std::atomic<std::size_t> head_{0};   // written by producer
    alignas(kCacheLine) std::size_t cached_tail_{0};         // producer-private
    alignas(kCacheLine) std::atomic<std::size_t> tail_{0};   // written by consumer
    alignas(kCacheLine) std::size_t cached_head_{0};         // consumer-private
    alignas(kCacheLine) T storage_[Capacity];
};

}  // namespace rt
