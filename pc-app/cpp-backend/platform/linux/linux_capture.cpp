#include "platform/capture_interface.h"

#ifndef _WIN32

#include <atomic>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

// Defined in wayland_pw.cpp and x11_xshm.cpp
std::unique_ptr<IScreenCapturer> create_wayland_pw_capturer();
std::unique_ptr<IScreenCapturer> create_x11_xshm_capturer();

namespace {

std::string to_lower_str(const char* s) {
    if (!s) return {};
    std::string out(s);
    for (char& c : out) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return out;
}

bool is_wayland_session() {
    std::string force = to_lower_str(std::getenv("OSCAP_CAPTURE_BACKEND"));
    if (force == "x11") return false;
    if (force == "wayland") return true;

    const char* wl_disp = std::getenv("WAYLAND_DISPLAY");
    if (wl_disp && wl_disp[0] != '\0') {
        return true;
    }
    std::string xdg = to_lower_str(std::getenv("XDG_SESSION_TYPE"));
    return xdg == "wayland";
}

class LinuxAutoCapturer final : public IScreenCapturer {
public:
    LinuxAutoCapturer() {
        if (is_wayland_session()) {
#ifdef OSCAP_HAVE_PIPEWIRE
            active_name_.store("C++ Wayland/PipeWire (160x90)");
#else
            active_name_.store("C++ X11/XShm (160x90)");
#endif
        } else {
            active_name_.store("C++ X11/XShm (160x90)");
        }
    }

    ~LinuxAutoCapturer() override {
        shutdown();
    }

    bool initialize(int monitor_idx) override {
        shutdown();

        std::string force = to_lower_str(std::getenv("OSCAP_CAPTURE_BACKEND"));
        bool prefer_wayland = is_wayland_session();

        if (prefer_wayland && force != "x11") {
            auto wl = create_wayland_pw_capturer();
            if (wl && wl->initialize(monitor_idx)) {
                active_name_.store(wl->backend_name());
                inner_ = std::move(wl);
                return true;
            }
            if (force == "wayland") {
                return false;
            }
            std::fprintf(stderr, "[OSCAP Linux] Wayland/PipeWire capture unavailable, trying X11/XShm fallback...\n");
        }

        const char* x11_disp = std::getenv("DISPLAY");
        if (x11_disp && x11_disp[0] != '\0') {
            auto x11 = create_x11_xshm_capturer();
            if (x11 && x11->initialize(monitor_idx)) {
                active_name_.store(x11->backend_name());
                inner_ = std::move(x11);
                return true;
            }
        }

        return false;
    }

    void shutdown() override {
        if (inner_) {
            inner_->shutdown();
            inner_.reset();
        }
    }

    CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms) override {
        if (!inner_) {
            return CaptureStatus::Error;
        }
        return inner_->grab_downscaled_frame(out_rgb, timeout_ms);
    }

    int monitor_index() const override {
        return inner_ ? inner_->monitor_index() : -1;
    }

    const char* backend_name() const override {
        return active_name_.load();
    }

private:
    std::unique_ptr<IScreenCapturer> inner_;
    std::atomic<const char*> active_name_{"C++ Linux Native (160x90)"};
};

} // namespace

std::unique_ptr<IScreenCapturer> create_platform_capturer() {
    return std::make_unique<LinuxAutoCapturer>();
}

#endif // !_WIN32

#if 0 // Remove the accidental duplicate implementation.

class LinuxAutoCapturer final : public IScreenCapturer {
public:
    LinuxAutoCapturer() {
        if (is_wayland_session()) {
#ifdef OSCAP_HAVE_PIPEWIRE
            active_name_.store("C++ Wayland/PipeWire (160x90)");
#else
            active_name_.store("C++ X11/XShm (160x90)");
#endif
        } else {
            active_name_.store("C++ X11/XShm (160x90)");
        }
    }

    ~LinuxAutoCapturer() override {
        shutdown();
    }

    bool initialize(int monitor_idx) override {
        shutdown();

        std::string force = to_lower_str(std::getenv("OSCAP_CAPTURE_BACKEND"));
        bool prefer_wayland = is_wayland_session();

        if (prefer_wayland && force != "x11") {
            auto wl = create_wayland_pw_capturer();
            if (wl && wl->initialize(monitor_idx)) {
                active_name_.store(wl->backend_name());
                inner_ = std::move(wl);
                return true;
            }
            if (force == "wayland") {
                return false;
            }
            std::fprintf(stderr, "[OSCAP Linux] Wayland/PipeWire capture unavailable, trying X11/XShm fallback...\n");
        }

        const char* x11_disp = std::getenv("DISPLAY");
        if (x11_disp && x11_disp[0] != '\0') {
            auto x11 = create_x11_xshm_capturer();
            if (x11 && x11->initialize(monitor_idx)) {
                active_name_.store(x11->backend_name());
                inner_ = std::move(x11);
                return true;
            }
        }

        return false;
    }

    void shutdown() override {
        if (inner_) {
            inner_->shutdown();
            inner_.reset();
        }
    }

    CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms) override {
        if (!inner_) {
            return CaptureStatus::Error;
        }
        return inner_->grab_downscaled_frame(out_rgb, timeout_ms);
    }

    int monitor_index() const override {
        return inner_ ? inner_->monitor_index() : -1;
    }

    const char* backend_name() const override {
        return active_name_.load();
    }

private:
    std::unique_ptr<IScreenCapturer> inner_;
    std::atomic<const char*> active_name_{"C++ Linux Native (160x90)"};
};

} // namespace

std::unique_ptr<IScreenCapturer> create_platform_capturer() {
    return std::make_unique<LinuxAutoCapturer>();
}

#endif // !_WIN32