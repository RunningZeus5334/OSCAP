#include "platform/serial_interface.h"

#ifndef _WIN32

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <memory>
#include <mutex>
#include <poll.h>
#include <string>
#include <sys/ioctl.h>
#include <termios.h>
#include <thread>
#include <unistd.h>
#include <vector>

namespace {

speed_t map_baud_rate(int baud_rate) {
    switch (baud_rate) {
        case 115200:  return B115200;
        case 230400:  return B230400;
#ifdef B460800
        case 460800:  return B460800;
#endif
#ifdef B921600
        case 921600:  return B921600;
#endif
#ifdef B1000000
        case 1000000: return B1000000;
#endif
#ifdef B1500000
        case 1500000: return B1500000;
#endif
#ifdef B2000000
        case 2000000: return B2000000;
#endif
        default:
#ifdef B921600
            return B921600;
#else
            return B115200;
#endif
    }
}

} // namespace

class LinuxSerialPort final : public ISerialPort {
public:
    LinuxSerialPort() = default;

    ~LinuxSerialPort() override {
        close();
    }

    bool open(const std::string& port_name, int baud_rate) override {
        close();
        if (port_name.empty()) {
            return false;
        }

        std::string full_path = port_name;
        if (full_path.rfind("/dev/", 0) != 0 && full_path[0] != '/') {
            full_path = "/dev/" + full_path;
        }

        int fd = ::open(full_path.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK);
        if (fd < 0) {
            if (errno == EACCES || errno == EPERM) {
                std::fprintf(
                    stderr,
                    "[OSCAP Serial] Permission denied on %s. Run: sudo usermod -aG dialout $USER (then log out & back in).\n",
                    full_path.c_str()
                );
            }
            return false;
        }

        // Prevent other processes (e.g. ModemManager) from interfering while open
        ::ioctl(fd, TIOCEXCL);

        struct termios tty{};
        if (::tcgetattr(fd, &tty) != 0) {
            ::close(fd);
            return false;
        }

        // Raw 8N1 binary mode (prevents 0x0A/0x0D/XON/XOFF corruption in RGB LED data)
        ::cfmakeraw(&tty);
        tty.c_cflag |= (CLOCAL | CREAD | CS8);
        tty.c_cflag &= ~(PARENB | PARODD | CSTOPB);
#ifdef CRTSCTS
        tty.c_cflag &= ~CRTSCTS;
#endif
        tty.c_cc[VMIN] = 0;
        tty.c_cc[VTIME] = 0;

        speed_t spd = map_baud_rate(baud_rate);
        ::cfsetispeed(&tty, spd);
        ::cfsetospeed(&tty, spd);

        if (::tcsetattr(fd, TCSANOW, &tty) != 0) {
            ::close(fd);
            return false;
        }

        // Assert DTR + RTS (required by Raspberry Pi Pico RP2040 / ESP32 USB CDC)
        int modem_bits = TIOCM_DTR | TIOCM_RTS;
        ::ioctl(fd, TIOCMBIS, &modem_bits);

        ::tcflush(fd, TCIOFLUSH);

        std::lock_guard<std::mutex> lock(mutex_);
        fd_ = fd;
        current_port_ = full_path;
        return true;
    }

    void close() override {
        std::lock_guard<std::mutex> lock(mutex_);
        if (fd_ >= 0) {
            ::ioctl(fd_, TIOCNXCL);
            ::close(fd_);
            fd_ = -1;
        }
        current_port_.clear();
    }

    bool is_open() const override {
        std::lock_guard<std::mutex> lock(mutex_);
        return fd_ >= 0;
    }

    std::string port_name() const override {
        std::lock_guard<std::mutex> lock(mutex_);
        return current_port_;
    }

    bool write_bytes(const uint8_t* data, size_t len) override {
        std::lock_guard<std::mutex> lock(mutex_);
        if (fd_ < 0 || len == 0 || data == nullptr) {
            return false;
        }

        size_t total_written = 0;
        while (total_written < len) {
            ssize_t n = ::write(fd_, data + total_written, len - total_written);
            if (n > 0) {
                total_written += static_cast<size_t>(n);
                continue;
            }
            if (n < 0 && errno == EINTR) {
                continue;
            }
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                struct pollfd pfd{};
                pfd.fd = fd_;
                pfd.events = POLLOUT;
                int pr = ::poll(&pfd, 1, 100);
                if (pr > 0 && (pfd.revents & POLLOUT)) {
                    continue;
                }
            }
            // Device unplugged or fatal I/O error
            return false;
        }
        return true;
    }

    size_t read_available(uint8_t* out_buf, size_t max_len) override {
        std::lock_guard<std::mutex> lock(mutex_);
        if (fd_ < 0 || max_len == 0 || out_buf == nullptr) {
            return 0;
        }

        int avail = 0;
        if (::ioctl(fd_, FIONREAD, &avail) < 0 || avail <= 0) {
            return 0;
        }

        size_t to_read = std::min(static_cast<size_t>(avail), max_len);
        ssize_t n = ::read(fd_, out_buf, to_read);
        if (n <= 0) {
            return 0;
        }
        return static_cast<size_t>(n);
    }

    static std::vector<std::string> list_ports() {
        std::vector<std::string> acm_ports;
        std::vector<std::string> usb_ports;

        DIR* dir = ::opendir("/dev");
        if (!dir) {
            return {};
        }

        while (struct dirent* ent = ::readdir(dir)) {
            std::string name(ent->d_name);
            if (name.rfind("ttyACM", 0) == 0) {
                acm_ports.push_back("/dev/" + name);
            } else if (name.rfind("ttyUSB", 0) == 0) {
                usb_ports.push_back("/dev/" + name);
            }
        }
        ::closedir(dir);

        std::sort(acm_ports.begin(), acm_ports.end());
        std::sort(usb_ports.begin(), usb_ports.end());

        acm_ports.insert(acm_ports.end(), usb_ports.begin(), usb_ports.end());
        return acm_ports;
    }

    static bool probe_port(const std::string& port_path, int baud_rate) {
        LinuxSerialPort ser;
        if (!ser.open(port_path, baud_rate)) {
            return false;
        }

        std::this_thread::sleep_for(std::chrono::milliseconds(80));
        const uint8_t ping[5] = {0xAA, 0x55, 0xFF, 0x00, 0x00}; // CMD_DISCOVERY
        if (!ser.write_bytes(ping, sizeof(ping))) {
            return false;
        }

        std::string rx;
        uint8_t tmp[128];
        auto start = std::chrono::steady_clock::now();
        while (std::chrono::duration_cast<std::chrono::milliseconds>(
                   std::chrono::steady_clock::now() - start
               ).count() < 350) {
            size_t n = ser.read_available(tmp, sizeof(tmp));
            if (n > 0) {
                rx.append(reinterpret_cast<const char*>(tmp), n);
                if (rx.find("OSCAP_V1") != std::string::npos) {
                    return true;
                }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        return false;
    }

    static std::string auto_discover(int baud_rate) {
        for (const auto& port : list_ports()) {
            if (probe_port(port, baud_rate)) {
                return port;
            }
        }
        return {};
    }

private:
    mutable std::mutex mutex_;
    int fd_ = -1;
    std::string current_port_;
};

std::unique_ptr<ISerialPort> create_platform_serial() {
    return std::make_unique<LinuxSerialPort>();
}

std::vector<std::string> list_platform_serial_ports() {
    return LinuxSerialPort::list_ports();
}

std::string auto_discover_platform_serial(int baud_rate) {
    return LinuxSerialPort::auto_discover(baud_rate);
}

#endif // !_WIN32


std::vector<std::string> list_platform_serial_ports() {
    return LinuxSerialPort::list_ports();
}

std::string auto_discover_platform_serial(int baud_rate) {
    return LinuxSerialPort::auto_discover(baud_rate);
}

#endif // !_WIN32