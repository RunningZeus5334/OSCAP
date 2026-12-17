#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

class ISerialPort {
public:
    virtual ~ISerialPort() = default;

    virtual bool open(const std::string& port_name, int baud_rate) = 0;
    virtual void close() = 0;
    virtual bool is_open() const = 0;
    virtual std::string port_name() const = 0;

    virtual bool write_bytes(const uint8_t* data, size_t len) = 0;
    virtual size_t read_available(uint8_t* out_buf, size_t max_len) = 0;
};

// Factory and discovery helpers implemented per platform (Win32 COM / Linux POSIX termios)
std::unique_ptr<ISerialPort> create_platform_serial();
std::vector<std::string> list_platform_serial_ports();
std::string auto_discover_platform_serial(int baud_rate);
