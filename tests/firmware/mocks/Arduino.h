#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <vector>

/** Bounded-write UART replacement used only by the native communication test. */
class MockSerial {
public:
    std::deque<uint8_t> receive;
    std::vector<uint8_t> transmitted;
    int writeCapacity = 64;
    void begin(unsigned long) {}
    int available() const { return static_cast<int>(receive.size()); }
    int read() { int byte = receive.front(); receive.pop_front(); return byte; }
    int availableForWrite() const { return writeCapacity; }
    size_t write(const uint8_t *data, size_t length) {
        size_t size = std::min(length, static_cast<size_t>(writeCapacity));
        transmitted.insert(transmitted.end(), data, data + size);
        return size;
    }
};

extern MockSerial Serial;
