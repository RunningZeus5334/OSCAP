#include "platform/capture_interface.h"

#ifndef _WIN32

#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/XShm.h>
#include <X11/extensions/Xrandr.h>
#include <sys/ipc.h>
#include <sys/shm.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <memory>
#include <vector>

namespace {

std::atomic<bool> g_x11_error_occurred{false};

int oscap_x11_error_handler(Display*, XErrorEvent*) {
    g_x11_error_occurred.store(true);
    return 0;
}

struct ScopedXErrorTrap {
    XErrorHandler prev_handler;
    ScopedXErrorTrap() {
        g_x11_error_occurred.store(false);
        prev_handler = XSetErrorHandler(oscap_x11_error_handler);
    }
    ~ScopedXErrorTrap() {
        XSetErrorHandler(prev_handler);
    }
    bool had_error() const { return g_x11_error_occurred.load(); }
};

struct ChannelMaskInfo {
    int shift = 0;
    int bits = 8;
};

ChannelMaskInfo analyze_mask(unsigned long mask) {
    ChannelMaskInfo info{};
    if (mask == 0) return info;
    while ((mask & 1UL) == 0) {
        mask >>= 1;
        ++info.shift;
    }
    int bits = 0;
    while ((mask & 1UL) != 0) {
        mask >>= 1;
        ++bits;
    }
    info.bits = bits;
    return info;
}

inline uint8_t extract_channel_u8(uint32_t pixel, const ChannelMaskInfo& ch) {
    uint32_t v = pixel >> ch.shift;
    if (ch.bits == 8) {
        return static_cast<uint8_t>(v & 0xFFu);
    }
    if (ch.bits > 8) {
        return static_cast<uint8_t>((v >> (ch.bits - 8)) & 0xFFu);
    }
    if (ch.bits > 0) {
        uint32_t max_v = (1u << ch.bits) - 1u;
        return static_cast<uint8_t>(((v & max_v) * 255u) / max_v);
    }
    return 0;
}

class X11XShmCapturer final : public IScreenCapturer {
public:
    static constexpr int kTaps = 4; // 4x4 = 16 source pixels averaged per 160x90 tile

    X11XShmCapturer() = default;

    ~X11XShmCapturer() override {
        shutdown();
    }

    const char* backend_name() const override {
        return "C++ X11/XShm (160x90)";
    }

    int monitor_index() const override {
        return monitor_idx_;
    }

    void shutdown() override {
        if (display_) {
            ScopedXErrorTrap trap;
            if (shm_attached_) {
                XShmDetach(display_, &shm_info_);
                XSync(display_, False);
                shm_attached_ = false;
            }
            if (ximg_) {
                ximg_->data = nullptr;
                XDestroyImage(ximg_);
                ximg_ = nullptr;
            }
            if (shm_info_.shmaddr && shm_info_.shmaddr != reinterpret_cast<char*>(-1)) {
                shmdt(shm_info_.shmaddr);
                shm_info_.shmaddr = nullptr;
            }
            if (shm_info_.shmid >= 0) {
                shmctl(shm_info_.shmid, IPC_RMID, nullptr);
                shm_info_.shmid = -1;
            }
            XCloseDisplay(display_);
            display_ = nullptr;
        }
        use_shm_ = false;
        monitor_idx_ = -1;
    }

    bool initialize(int monitor_idx) override {
        shutdown();

        display_ = XOpenDisplay(nullptr);
        if (!display_) {
            return false;
        }

        int screen = DefaultScreen(display_);
        root_ = RootWindow(display_, screen);

        XWindowAttributes root_attr{};
        if (!XGetWindowAttributes(display_, root_, &root_attr)) {
            shutdown();
            return false;
        }

        // Resolve monitor geometry via XRandR 1.5 (fallback to full root screen)
        mon_x_ = 0;
        mon_y_ = 0;
        mon_w_ = root_attr.width;
        mon_h_ = root_attr.height;

        int num_monitors = 0;
        XRRMonitorInfo* monitors = XRRGetMonitors(display_, root_, True, &num_monitors);
        if (monitors && num_monitors > 0) {
            int chosen = (monitor_idx >= 0 && monitor_idx < num_monitors) ? monitor_idx : 0;
            mon_x_ = monitors[chosen].x;
            mon_y_ = monitors[chosen].y;
            mon_w_ = monitors[chosen].width;
            mon_h_ = monitors[chosen].height;
            XRRFreeMonitors(monitors);
        }

        // Clamp within root window bounds
        if (mon_x_ < 0) mon_x_ = 0;
        if (mon_y_ < 0) mon_y_ = 0;
        if (mon_x_ + mon_w_ > root_attr.width) mon_w_ = root_attr.width - mon_x_;
        if (mon_y_ + mon_h_ > root_attr.height) mon_h_ = root_attr.height - mon_y_;
        if (mon_w_ <= 0 || mon_h_ <= 0) {
            shutdown();
            return false;
        }

        build_sample_tables(mon_w_, mon_h_);

        shm_info_.shmid = -1;
        shm_info_.shmaddr = nullptr;

        if (XShmQueryExtension(display_)) {
            ScopedXErrorTrap trap;
            ximg_ = XShmCreateImage(
                display_,
                root_attr.visual,
                static_cast<unsigned int>(root_attr.depth),
                ZPixmap,
                nullptr,
                &shm_info_,
                static_cast<unsigned int>(mon_w_),
                static_cast<unsigned int>(mon_h_)
            );

            if (ximg_) {
                size_t bytes = static_cast<size_t>(ximg_->bytes_per_line) * static_cast<size_t>(ximg_->height);
                shm_info_.shmid = shmget(IPC_PRIVATE, bytes, IPC_CREAT | 0600);
                if (shm_info_.shmid >= 0) {
                    shm_info_.shmaddr = static_cast<char*>(shmat(shm_info_.shmid, nullptr, 0));
                    if (shm_info_.shmaddr != reinterpret_cast<char*>(-1)) {
                        ximg_->data = shm_info_.shmaddr;
                        shm_info_.readOnly = False;
                        if (XShmAttach(display_, &shm_info_)) {
                            XSync(display_, False);
                            // Mark SHM segment for auto-removal once all processes detach
                            shmctl(shm_info_.shmid, IPC_RMID, nullptr);
                            shm_info_.shmid = -1;
                            if (!trap.had_error()) {
                                shm_attached_ = true;
                                use_shm_ = true;
                            }
                        }
                    }
                }
            }

            if (!use_shm_) {
                if (ximg_) {
                    ximg_->data = nullptr;
                    XDestroyImage(ximg_);
                    ximg_ = nullptr;
                }
                if (shm_info_.shmaddr && shm_info_.shmaddr != reinterpret_cast<char*>(-1)) {
                    shmdt(shm_info_.shmaddr);
                    shm_info_.shmaddr = nullptr;
                }
                if (shm_info_.shmid >= 0) {
                    shmctl(shm_info_.shmid, IPC_RMID, nullptr);
                    shm_info_.shmid = -1;
                }
            }
        }

        if (ximg_) {
            configure_masks(ximg_);
        }

        monitor_idx_ = monitor_idx;
        return true;
    }

    CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int /*timeout_ms*/) override {
        if (!display_ || monitor_idx_ < 0) {
            return CaptureStatus::Error;
        }

        ScopedXErrorTrap trap;
        XImage* img = nullptr;
        bool destroy_temp_img = false;

        if (use_shm_ && ximg_) {
            if (!XShmGetImage(display_, root_, ximg_, mon_x_, mon_y_, AllPlanes) || trap.had_error()) {
                return CaptureStatus::Error;
            }
            img = ximg_;
        } else {
            img = XGetImage(
                display_,
                root_,
                mon_x_,
                mon_y_,
                static_cast<unsigned int>(mon_w_),
                static_cast<unsigned int>(mon_h_),
                AllPlanes,
                ZPixmap
            );
            if (!img || trap.had_error()) {
                if (img) XDestroyImage(img);
                return CaptureStatus::Error;
            }
            configure_masks(img);
            destroy_temp_img = true;
        }

        downscale_ximage(img, out_rgb);

        if (destroy_temp_img && img) {
            XDestroyImage(img);
        }
        return CaptureStatus::NewFrame;
    }

private:
    void build_sample_tables(int src_w, int src_h) {
        sample_x_.resize(kOutWidth * kTaps);
        sample_y_.resize(kOutHeight * kTaps);

        for (int ox = 0; ox < kOutWidth; ++ox) {
            for (int tx = 0; tx < kTaps; ++tx) {
                float u = (static_cast<float>(ox) + (static_cast<float>(tx) + 0.5f) / kTaps) / kOutWidth;
                int sx = std::clamp(static_cast<int>(u * src_w), 0, src_w - 1);
                sample_x_[ox * kTaps + tx] = sx;
            }
        }
        for (int oy = 0; oy < kOutHeight; ++oy) {
            for (int ty = 0; ty < kTaps; ++ty) {
                float v = (static_cast<float>(oy) + (static_cast<float>(ty) + 0.5f) / kTaps) / kOutHeight;
                int sy = std::clamp(static_cast<int>(v * src_h), 0, src_h - 1);
                sample_y_[oy * kTaps + ty] = sy;
            }
        }
    }

    void configure_masks(const XImage* img) {
        r_mask_ = analyze_mask(img->red_mask);
        g_mask_ = analyze_mask(img->green_mask);
        b_mask_ = analyze_mask(img->blue_mask);
        fast_bgrx32_ = (img->bits_per_pixel == 32 &&
                        img->byte_order == LSBFirst &&
                        img->red_mask == 0x00FF0000UL &&
                        img->green_mask == 0x0000FF00UL &&
                        img->blue_mask == 0x000000FFUL);
    }

    void downscale_ximage(XImage* img, std::vector<uint8_t>& out_rgb) {
        out_rgb.resize(static_cast<size_t>(kOutWidth) * kOutHeight * 3);
        uint8_t* dst = out_rgb.data();
        const uint8_t* base = reinterpret_cast<const uint8_t*>(img->data);
        const int stride = img->bytes_per_line;
        const int bpp = img->bits_per_pixel;

        for (int oy = 0; oy < kOutHeight; ++oy) {
            const int* ys = &sample_y_[oy * kTaps];
            for (int ox = 0; ox < kOutWidth; ++ox) {
                const int* xs = &sample_x_[ox * kTaps];
                uint32_t sum_r = 0, sum_g = 0, sum_b = 0;

                if (fast_bgrx32_) {
                    for (int ty = 0; ty < kTaps; ++ty) {
                        const uint8_t* row = base + static_cast<size_t>(ys[ty]) * stride;
                        for (int tx = 0; tx < kTaps; ++tx) {
                            const uint8_t* p = row + xs[tx] * 4;
                            sum_b += p[0];
                            sum_g += p[1];
                            sum_r += p[2];
                        }
                    }
                } else if (bpp == 32) {
                    for (int ty = 0; ty < kTaps; ++ty) {
                        const uint8_t* row = base + static_cast<size_t>(ys[ty]) * stride;
                        for (int tx = 0; tx < kTaps; ++tx) {
                            uint32_t px = 0;
                            std::memcpy(&px, row + xs[tx] * 4, sizeof(uint32_t));
                            sum_r += extract_channel_u8(px, r_mask_);
                            sum_g += extract_channel_u8(px, g_mask_);
                            sum_b += extract_channel_u8(px, b_mask_);
                        }
                    }
                } else {
                    for (int ty = 0; ty < kTaps; ++ty) {
                        for (int tx = 0; tx < kTaps; ++tx) {
                            uint32_t px = static_cast<uint32_t>(XGetPixel(img, xs[tx], ys[ty]));
                            sum_r += extract_channel_u8(px, r_mask_);
                            sum_g += extract_channel_u8(px, g_mask_);
                            sum_b += extract_channel_u8(px, b_mask_);
                        }
                    }
                }

                // Divide by 16 (kTaps * kTaps) with rounding
                dst[0] = static_cast<uint8_t>((sum_r + 8u) >> 4);
                dst[1] = static_cast<uint8_t>((sum_g + 8u) >> 4);
                dst[2] = static_cast<uint8_t>((sum_b + 8u) >> 4);
                dst += 3;
            }
        }
    }

    int monitor_idx_ = -1;
    Display* display_ = nullptr;
    Window root_ = 0;
    XImage* ximg_ = nullptr;
    XShmSegmentInfo shm_info_{};
    bool shm_attached_ = false;
    bool use_shm_ = false;

    int mon_x_ = 0;
    int mon_y_ = 0;
    int mon_w_ = 0;
    int mon_h_ = 0;

    ChannelMaskInfo r_mask_{};
    ChannelMaskInfo g_mask_{};
    ChannelMaskInfo b_mask_{};
    bool fast_bgrx32_ = false;

    std::vector<int> sample_x_;
    std::vector<int> sample_y_;
};

} // namespace

std::unique_ptr<IScreenCapturer> create_x11_xshm_capturer() {
    return std::make_unique<X11XShmCapturer>();
}

#endif // !_WIN32
