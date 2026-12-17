#pragma once

#include <cstdint>
#include <memory>
#include <vector>

enum class CaptureStatus {
    NewFrame,
    NoNewFrame,
    Error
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

// Factory implemented per platform (Windows: D3D11 DXGI, Linux: Wayland/PipeWire or X11/XShm)
std::unique_ptr<IScreenCapturer> create_platform_capturer();
