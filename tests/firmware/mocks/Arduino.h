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
inline constexpr uint8_t INPUT_PULLUP = 2;
extern volatile uint8_t PINA;
void pinMode(uint8_t pin, uint8_t mode);
inline constexpr uint8_t LOW = 0, HIGH = 1, OUTPUT = 1;
inline constexpr uint8_t PH5 = 5, PH6 = 6, PB5 = 5, PB6 = 6;
inline constexpr uint8_t OCF3A = 1, WGM32 = 3, CS31 = 1, OCIE3A = 1;
#define _BV(bit) (1U << (bit))
extern volatile uint8_t PORTH, PORTB, TCCR3A, TCCR3B, TIFR3, TIMSK3;
extern volatile uint16_t TCNT3, OCR3A;
inline constexpr uint8_t INPUT=0,A0=54,A1=55,ADC0D=0,ADC1D=1,REFS0=6,ADEN=7,ADIE=3,
    ADPS2=2,ADPS1=1,ADPS0=0,OCF5A=1,WGM52=3,CS51=1,CS50=0,OCIE5A=1,ADSC=6;
extern volatile uint8_t DIDR0,ADMUX,ADCSRB,ADCSRA,TCCR5A,TCCR5B,TIMSK5,TIFR5;
extern volatile uint16_t TCNT5,OCR5A,ADC;
void digitalWrite(uint8_t pin, uint8_t level);
void delayMicroseconds(unsigned int microseconds);
