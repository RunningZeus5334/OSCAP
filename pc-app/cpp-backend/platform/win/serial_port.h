#pragma once

#include "platform/serial_interface.h"

#ifndef WIN32_LEAN_AND_MEAN
  #define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
  #define NOMINMAX
#endif

#include <windows.h>
#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

class WinSerialPort final : public ISerialPort {
public:
    WinSerialPort();
    ~WinSerialPort() override;

    bool open(const std::string& port_name, int baud_rate) override;
    void close() override;
    bool is_open() const override;
    std::string port_name() const override;

    bool write_bytes(const uint8_t* data, size_t len) override;
    size_t read_available(uint8_t* out_buf, size_t max_len) override;

    static std::vector<std::string> list_com_ports();
    static std::string auto_discover(int baud_rate);

private:
    static bool probe_port(const std::string& port_name, int baud_rate);

    mutable std::mutex mutex_;
    HANDLE handle_ = INVALID_HANDLE_VALUE;
    std::string current_port_;
};
