#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

enum class CaptureStatus {
    NewFrame,
    NoNewFrame,
    Error
};

struct PlatformMonitorInfo {
    int index = 0;
    int width = 1920;
    int height = 1080;
    bool is_primary = false;
    std::string name;
};

class IScreenCapturer {
public:
    static constexpr int kOutWidth = 160;
    static constexpr int kOutHeight = 90;

    virtual ~IScreenCapturer() = default;

    virtual bool initialize(int monitor_idx) = 0;
    virtual void shutdown() = 0;

    // Captures screen and downscales to 160x90 RGB uint8 buffer (size = 160 * 90 * 3)
    virtual CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms = 2) = 0;

    virtual int monitor_index() const = 0;
    virtual const char* backend_name() const = 0;
};

// Factory & display enumeration implemented per platform
std::unique_ptr<IScreenCapturer> create_platform_capturer();
std::vector<PlatformMonitorInfo> enumerate_platform_monitors();
