#include "platform/win/serial_port.h"
#include <algorithm>
#include <cctype>
#include <cstring>
#include <memory>
#include <utility>

namespace {

std::string to_lower_ascii(std::string s) {
    for (char& c : s) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

// Classifies a COM port using its SERIALCOMM registry device name (e.g. "\Device\USBSER001", "\Device\BthModem0")
// so we skip Bluetooth RFCOMM ports that freeze CreateFileA for 5-15s on Windows, and probe USB CDC/UART ports first.
// Returns priority: 0 = USB serial (Pico/ESP32), 1 = other physical/virtual port, -1 = skip (Bluetooth modem).
int classify_com_port_priority(const std::string& reg_device_name, const std::string& port_name) {
    std::string dev = to_lower_ascii(reg_device_name);
    if (dev.empty()) {
        char target[512]{};
        if (QueryDosDeviceA(port_name.c_str(), target, sizeof(target)) != 0) {
            dev = to_lower_ascii(target);
        }
    }

    // Skip Bluetooth virtual serial ports — opening disconnected Bluetooth COM ports blocks 5-15 seconds!
    if (dev.find("bthmodem") != std::string::npos || dev.find("btport") != std::string::npos) {
        return -1;
    }

    // Prioritize USB CDC (RP2040 / ESP32 native USB) and USB-UART bridges (CP210x, FTDI, CH340)
    if (dev.find("usbser") != std::string::npos ||
        dev.find("silabser") != std::string::npos ||
        dev.find("vcp") != std::string::npos ||
        dev.find("ch34") != std::string::npos ||
        dev.find("wchcdc") != std::string::npos) {
        return 0;
    }

    return 1;
}

} // namespace

WinSerialPort::WinSerialPort() = default;

WinSerialPort::~WinSerialPort() {
    close();
}

bool WinSerialPort::open(const std::string& port_name, int baud_rate) {
    close();

    std::string full_path = port_name;
    if (full_path.rfind("\\\\.\\", 0) != 0) {
        full_path = "\\\\.\\" + port_name;
    }

    HANDLE h = CreateFileA(
        full_path.c_str(),
        GENERIC_READ | GENERIC_WRITE,
        0,
        nullptr,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        nullptr
    );
    if (h == INVALID_HANDLE_VALUE) {
        return false;
    }

    SetupComm(h, 4096, 16384);

    DCB dcb{};
    dcb.DCBlength = sizeof(DCB);
    if (!GetCommState(h, &dcb)) {
        CloseHandle(h);
        return false;
    }

    dcb.BaudRate = static_cast<DWORD>(baud_rate);
    dcb.ByteSize = 8;
    dcb.Parity = NOPARITY;
    dcb.StopBits = ONESTOPBIT;
    dcb.fBinary = TRUE;
    dcb.fDtrControl = DTR_CONTROL_ENABLE; // Required for RP2040 USB CDC
    dcb.fRtsControl = RTS_CONTROL_ENABLE;
    dcb.fOutxCtsFlow = FALSE;
    dcb.fOutxDsrFlow = FALSE;
    dcb.fOutX = FALSE;
    dcb.fInX = FALSE;

    if (!SetCommState(h, &dcb)) {
        CloseHandle(h);
        return false;
    }

    COMMTIMEOUTS timeouts{};
    timeouts.ReadIntervalTimeout = MAXDWORD;
    timeouts.ReadTotalTimeoutMultiplier = 0;
    timeouts.ReadTotalTimeoutConstant = 0;
    timeouts.WriteTotalTimeoutMultiplier = 0;
    timeouts.WriteTotalTimeoutConstant = 80;
    SetCommTimeouts(h, &timeouts);

    PurgeComm(h, PURGE_RXCLEAR | PURGE_TXCLEAR);

    std::lock_guard<std::mutex> lock(mutex_);
    handle_ = h;
    current_port_ = port_name;
    return true;
}

void WinSerialPort::close() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (handle_ != INVALID_HANDLE_VALUE) {
        CloseHandle(handle_);
        handle_ = INVALID_HANDLE_VALUE;
    }
    current_port_.clear();
}

bool WinSerialPort::is_open() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return handle_ != INVALID_HANDLE_VALUE;
}

std::string WinSerialPort::port_name() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return current_port_;
}

bool WinSerialPort::write_bytes(const uint8_t* data, size_t len) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (handle_ == INVALID_HANDLE_VALUE || len == 0) {
        return false;
    }
    DWORD written = 0;
    BOOL ok = WriteFile(handle_, data, static_cast<DWORD>(len), &written, nullptr);
    return ok && (written == static_cast<DWORD>(len));
}

size_t WinSerialPort::read_available(uint8_t* out_buf, size_t max_len) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (handle_ == INVALID_HANDLE_VALUE || max_len == 0) {
        return 0;
    }
    COMSTAT stat{};
    DWORD errors = 0;
    if (!ClearCommError(handle_, &errors, &stat) || stat.cbInQue == 0) {
        return 0;
    }
    DWORD to_read = std::min<DWORD>(stat.cbInQue, static_cast<DWORD>(max_len));
    DWORD bytes_read = 0;
    if (!ReadFile(handle_, out_buf, to_read, &bytes_read, nullptr)) {
        return 0;
    }
    return static_cast<size_t>(bytes_read);
}

std::vector<std::string> WinSerialPort::list_com_ports() {
    std::vector<std::pair<int, std::string>> ranked;
    HKEY hkey = nullptr;
    if (RegOpenKeyExA(HKEY_LOCAL_MACHINE, "HARDWARE\\DEVICEMAP\\SERIALCOMM", 0, KEY_READ, &hkey) != ERROR_SUCCESS) {
        return {};
    }

    char val_name[256];
    char val_data[256];
    DWORD idx = 0;
    while (true) {
        DWORD name_len = sizeof(val_name);
        DWORD data_len = sizeof(val_data);
        DWORD type = 0;
        LONG res = RegEnumValueA(hkey, idx++, val_name, &name_len, nullptr, &type, reinterpret_cast<LPBYTE>(val_data), &data_len);
        if (res != ERROR_SUCCESS) {
            break;
        }
        if (type == REG_SZ && data_len > 1) {
            std::string dev_name(val_name, name_len);
            std::string port(val_data);
            int prio = classify_com_port_priority(dev_name, port);
            if (prio >= 0) {
                ranked.emplace_back(prio, port);
            }
        }
    }
    RegCloseKey(hkey);

    std::sort(ranked.begin(), ranked.end());
    std::vector<std::string> result;
    result.reserve(ranked.size());
    for (auto& item : ranked) {
        result.push_back(std::move(item.second));
    }
    return result;
}

bool WinSerialPort::probe_port(const std::string& port_name, int baud_rate) {
    WinSerialPort ser;
    if (!ser.open(port_name, baud_rate)) {
        return false;
    }
    Sleep(45);
    const uint8_t ping[5] = {0xAA, 0x55, 0xFF, 0x00, 0x00}; // CMD_DISCOVERY
    if (!ser.write_bytes(ping, sizeof(ping))) {
        return false;
    }

    std::string rx;
    uint8_t tmp[128];
    DWORD start = GetTickCount();
    while ((GetTickCount() - start) < 180) {
        size_t n = ser.read_available(tmp, sizeof(tmp));
        if (n > 0) {
            rx.append(reinterpret_cast<const char*>(tmp), n);
            if (rx.find("OSCAP_V1") != std::string::npos) {
                return true;
            }
        }
        Sleep(8);
    }
    return false;
}

std::string WinSerialPort::auto_discover(int baud_rate) {
    for (const auto& port : list_com_ports()) {
        if (probe_port(port, baud_rate)) {
            return port;
        }
    }
    return {};
}

std::unique_ptr<ISerialPort> create_platform_serial() {
    return std::make_unique<WinSerialPort>();
}

std::vector<std::string> list_platform_serial_ports() {
    return WinSerialPort::list_com_ports();
}

std::string auto_discover_platform_serial(int baud_rate) {
    return WinSerialPort::auto_discover(baud_rate);
}
