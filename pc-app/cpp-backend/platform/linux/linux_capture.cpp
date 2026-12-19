#include "platform/capture_interface.h"

#ifndef _WIN32

#include <X11/Xlib.h>
#include <X11/extensions/Xrandr.h>
#include <dirent.h>

#include <atomic>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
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

std::vector<PlatformMonitorInfo> enumerate_drm_sysfs_monitors() {
    std::vector<PlatformMonitorInfo> result;
    DIR* dir = ::opendir("/sys/class/drm");
    if (!dir) return result;

    int idx = 0;
    while (struct dirent* ent = ::readdir(dir)) {
        std::string name(ent->d_name);
        if (name.rfind("card", 0) != 0 || name.find('-') == std::string::npos) {
            continue;
        }
        std::string base = "/sys/class/drm/" + name;
        std::ifstream status_fs(base + "/status");
        std::string status;
        if (!(status_fs >> status) || status != "connected") {
            continue;
        }

        std::ifstream modes_fs(base + "/modes");
        std::string first_mode;
        int w = 0, h = 0;
        if (std::getline(modes_fs, first_mode)) {
            std::sscanf(first_mode.c_str(), "%dx%d", &w, &h);
        }
        if (w <= 0 || h <= 0) {
            continue;
        }

        size_t dash = name.find('-');
        std::string port_label = (dash != std::string::npos) ? name.substr(dash + 1) : name;

        PlatformMonitorInfo info{};
        info.index = idx;
        info.width = w;
        info.height = h;
        info.is_primary = (idx == 0);
        info.name = port_label;
        result.push_back(info);
        ++idx;
    }
    ::closedir(dir);
    return result;
}

} // namespace

std::unique_ptr<IScreenCapturer> create_platform_capturer() {
    return std::make_unique<LinuxAutoCapturer>();
}

std::vector<PlatformMonitorInfo> enumerate_platform_monitors() {
    // Prefer DRM hardware modes on Wayland so fractional XWayland scaling doesn't report scaled virtual resolutions
    std::vector<PlatformMonitorInfo> drm_list;
    if (is_wayland_session()) {
        drm_list = enumerate_drm_sysfs_monitors();
        if (!drm_list.empty()) {
            return drm_list;
        }
    }

    std::vector<PlatformMonitorInfo> xrandr_list;
    const char* disp_env = std::getenv("DISPLAY");
    if (disp_env && disp_env[0] != '\0') {
        Display* dpy = XOpenDisplay(nullptr);
        if (dpy) {
            Window root = DefaultRootWindow(dpy);
            int num = 0;
            XRRMonitorInfo* mons = XRRGetMonitors(dpy, root, True, &num);
            if (mons && num > 0) {
                for (int i = 0; i < num; ++i) {
                    PlatformMonitorInfo info{};
                    info.index = i;
                    info.width = mons[i].width;
                    info.height = mons[i].height;
                    info.is_primary = (mons[i].primary != 0);
                    char* atom_name = XGetAtomName(dpy, mons[i].name);
                    if (atom_name) {
                        info.name = atom_name;
                        XFree(atom_name);
                    } else {
                        info.name = "Display " + std::to_string(i + 1);
                    }
                    xrandr_list.push_back(info);
                }
                XRRFreeMonitors(mons);
            } else {
                PlatformMonitorInfo fallback{};
                fallback.index = 0;
                fallback.width = DisplayWidth(dpy, DefaultScreen(dpy));
                fallback.height = DisplayHeight(dpy, DefaultScreen(dpy));
                fallback.is_primary = true;
                fallback.name = "Display 1";
                xrandr_list.push_back(fallback);
            }
            XCloseDisplay(dpy);
        }
    }

    if (!xrandr_list.empty()) {
        // Ensure at least one monitor is marked primary
        bool any_primary = false;
        for (const auto& m : xrandr_list) {
            if (m.is_primary) any_primary = true;
        }
        if (!any_primary) {
            xrandr_list[0].is_primary = true;
        }
        return xrandr_list;
    }

    return enumerate_drm_sysfs_monitors();
}

#endif // !_WIN32
