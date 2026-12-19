#define OSCAP_BUILD_DLL
#include "oscap_core.h"
#include "platform/capture_interface.h"
#include "platform/serial_interface.h"

#ifdef _WIN32
  #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
  #endif
  #ifndef NOMINMAX
    #define NOMINMAX
  #endif
  #include <windows.h>
  #include <mmsystem.h>
  #include <psapi.h>
#else
  #include <ctime>
  #include <fstream>
  #include <unistd.h>
  #ifdef __GLIBC__
    #include <malloc.h>
  #endif
#endif

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstring>
#include <memory>
#include <mutex>
#include <thread>
#include <unordered_map>
#include <vector>

namespace {

constexpr uint8_t kCmdStateSync = 0xFD;
constexpr uint8_t kCmdKeepalive = 0xFE;
constexpr uint8_t kCmdDiscovery = 0xFF;
constexpr uint8_t kEvtButtonToggle = 0x01;

struct RgbFloat {
    float r = 0.0f;
    float g = 0.0f;
    float b = 0.0f;
};

struct TestOverrideState {
    bool active = false;
    int32_t bus_id = 0;
    std::vector<RgbFloat> colors;
    bool raw = false;
    int32_t color_order = OSCAP_ORDER_RGB;
};

inline float clampf(float v, float lo, float hi) {
    return std::max(lo, std::min(hi, v));
}

inline void sleep_ms(int ms) {
    if (ms > 0) {
#ifdef _WIN32
        Sleep(static_cast<DWORD>(ms));
#else
        std::this_thread::sleep_for(std::chrono::milliseconds(ms));
#endif
    }
}

inline void cpu_relax() {
#if defined(_WIN32)
    YieldProcessor();
#elif defined(__x86_64__) || defined(__i386__)
    __builtin_ia32_pause();
#elif defined(__aarch64__)
    asm volatile("yield" ::: "memory");
#else
    std::this_thread::yield();
#endif
}

void map_color_order(int order, uint8_t r, uint8_t g, uint8_t b, uint8_t out[3]) {
    switch (order) {
        case OSCAP_ORDER_RBG: out[0] = r; out[1] = b; out[2] = g; break;
        case OSCAP_ORDER_GRB: out[0] = g; out[1] = r; out[2] = b; break;
        case OSCAP_ORDER_GBR: out[0] = g; out[1] = b; out[2] = r; break;
        case OSCAP_ORDER_BRG: out[0] = b; out[1] = r; out[2] = g; break;
        case OSCAP_ORDER_BGR: out[0] = b; out[1] = g; out[2] = r; break;
        case OSCAP_ORDER_RGB:
        default:              out[0] = r; out[1] = g; out[2] = b; break;
    }
}

RgbFloat process_pixel(RgbFloat in, float sat_factor, float brightness, const OscapColorCalibration& cal) {
    if (std::fabs(sat_factor - 1.0f) > 1e-3f) {
        float gray = (in.r + in.g + in.b) / 3.0f;
        in.r = clampf(gray + (in.r - gray) * sat_factor, 0.0f, 255.0f);
        in.g = clampf(gray + (in.g - gray) * sat_factor, 0.0f, 255.0f);
        in.b = clampf(gray + (in.b - gray) * sat_factor, 0.0f, 255.0f);
    }

    if (cal.black_cutoff > 0.0f) {
        float max_ch = std::max({in.r, in.g, in.b});
        if (max_ch <= cal.black_cutoff) {
            return {0.0f, 0.0f, 0.0f};
        }
    }

    float r = clampf(in.r / 255.0f, 0.0f, 1.0f);
    float g = clampf(in.g / 255.0f, 0.0f, 1.0f);
    float b = clampf(in.b / 255.0f, 0.0f, 1.0f);

    r = std::pow(r, cal.gamma_r);
    g = std::pow(g, cal.gamma_g);
    b = std::pow(b, cal.gamma_b);

    if (std::fabs(cal.hue_shift_warm) > 0.1f ||
        std::fabs(cal.hue_shift_cyan) > 0.1f ||
        std::fabs(cal.hue_shift_purple) > 0.1f) {

        float cmax = std::max({r, g, b});
        float cmin = std::min({r, g, b});
        float delta = cmax - cmin;

        if (delta > 1e-5f) {
            float hue = 0.0f;
            if (cmax == r) {
                hue = 60.0f * std::fmod(((g - b) / delta) + 6.0f, 6.0f);
            } else if (cmax == g) {
                hue = 60.0f * (((b - r) / delta) + 2.0f);
            } else {
                hue = 60.0f * (((r - g) / delta) + 4.0f);
            }

            float sat = delta / cmax;
            float val = cmax;

            float dw = (hue - 42.0f) / 22.0f;
            float dc = (hue - 190.0f) / 22.0f;
            float dp = (hue - 275.0f) / 25.0f;

            float w_warm = std::exp(-0.5f * dw * dw);
            float w_cyan = std::exp(-0.5f * dc * dc);
            float w_purple = std::exp(-0.5f * dp * dp);

            hue = std::fmod(
                hue + sat * (w_warm * cal.hue_shift_warm + w_cyan * cal.hue_shift_cyan + w_purple * cal.hue_shift_purple) + 360.0f,
                360.0f
            );

            float c = val * sat;
            float x = c * (1.0f - std::fabs(std::fmod(hue / 60.0f, 2.0f) - 1.0f));
            float m = val - c;

            int hi = static_cast<int>(hue / 60.0f) % 6;
            float r1 = 0.0f, g1 = 0.0f, b1 = 0.0f;
            switch (hi) {
                case 0: r1 = c; g1 = x; b1 = 0; break;
                case 1: r1 = x; g1 = c; b1 = 0; break;
                case 2: r1 = 0; g1 = c; b1 = x; break;
                case 3: r1 = 0; g1 = x; b1 = c; break;
                case 4: r1 = x; g1 = 0; b1 = c; break;
                default: r1 = c; g1 = 0; b1 = x; break;
            }
            r = r1 + m;
            g = g1 + m;
            b = b1 + m;
        }
    }

    r = clampf(r * cal.gain_r * 255.0f * brightness, 0.0f, 255.0f);
    g = clampf(g * cal.gain_g * 255.0f * brightness, 0.0f, 255.0f);
    b = clampf(b * cal.gain_b * 255.0f * brightness, 0.0f, 255.0f);
    return {r, g, b};
}

double get_process_cpu_seconds() {
#ifdef _WIN32
    FILETIME creation{}, exit_t{}, kernel{}, user{};
    if (GetProcessTimes(GetCurrentProcess(), &creation, &exit_t, &kernel, &user)) {
        uint64_t k = (static_cast<uint64_t>(kernel.dwHighDateTime) << 32) | kernel.dwLowDateTime;
        uint64_t u = (static_cast<uint64_t>(user.dwHighDateTime) << 32) | user.dwLowDateTime;
        return static_cast<double>(k + u) * 1e-7;
    }
    return 0.0;
#else
    struct timespec ts{};
    if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts) == 0) {
        return static_cast<double>(ts.tv_sec) + static_cast<double>(ts.tv_nsec) * 1e-9;
    }
    return 0.0;
#endif
}

double get_process_ram_mb() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS pmc{};
    pmc.cb = sizeof(pmc);
    if (GetProcessMemoryInfo(GetCurrentProcess(), &pmc, pmc.cb)) {
        return static_cast<double>(pmc.WorkingSetSize) / (1024.0 * 1024.0);
    }
    return 0.0;
#else
    std::ifstream statm("/proc/self/statm");
    unsigned long total_pages = 0;
    unsigned long rss_pages = 0;
    if (statm >> total_pages >> rss_pages) {
        long page_size = sysconf(_SC_PAGESIZE);
        if (page_size > 0) {
            return (static_cast<double>(rss_pages) * static_cast<double>(page_size)) / (1024.0 * 1024.0);
        }
    }
    return 0.0;
#endif
}

void trim_unused_working_set() {
#ifdef _WIN32
    SetProcessWorkingSetSize(GetCurrentProcess(), static_cast<SIZE_T>(-1), static_cast<SIZE_T>(-1));
#elif defined(__GLIBC__)
    malloc_trim(0);
#endif
}

} // namespace

struct OscapEngineHandle {
    std::mutex cfg_mutex;
    OscapEngineConfig config{};
    std::vector<OscapStripConfig> strips;
    std::atomic<bool> state_dirty{true};

    std::mutex override_mutex;
    TestOverrideState test_override{};

    std::unique_ptr<ISerialPort> serial;
    std::unique_ptr<IScreenCapturer> capturer;

    std::atomic<bool> worker_running{false};
    std::atomic<bool> sync_active{false};
    std::thread worker_thread;

    std::mutex preview_mutex;
    std::unordered_map<int, std::vector<uint8_t>> latest_preview;

    std::mutex telem_mutex;
    OscapTelemetry telemetry{};

    // Reusable packet scratch buffer protected by send_mutex
    std::mutex send_mutex;
    std::vector<uint8_t> pkt_scratch;

    OscapEngineHandle()
        : serial(create_platform_serial()),
          capturer(create_platform_capturer()) {
        config.baud_rate = 921600;
        config.target_fps = 165;
        config.monitor_idx = 0;
        config.brightness = 0.85f;
        config.smoothing = 0.35f;
        config.hdr_saturation = 1.45f;
        config.sample_depth = 0.12f;
        config.calibration = {1.0f, 0.92f, 0.80f, 1.0f, 1.12f, 1.08f, -6.0f, 4.0f, 8.0f, 5.0f};
        pkt_scratch.reserve(1024);
    }

    ~OscapEngineHandle() {
        disconnect();
    }

    bool send_packet(uint8_t cmd_or_bus, const uint8_t* payload, uint16_t len, uint64_t& bytes_accum) {
        if (!serial) return false;
        std::lock_guard<std::mutex> lock(send_mutex);
        pkt_scratch.resize(5 + static_cast<size_t>(len));
        pkt_scratch[0] = 0xAA;
        pkt_scratch[1] = 0x55;
        pkt_scratch[2] = cmd_or_bus;
        pkt_scratch[3] = static_cast<uint8_t>((len >> 8) & 0xFF);
        pkt_scratch[4] = static_cast<uint8_t>(len & 0xFF);
        if (len > 0 && payload != nullptr) {
            std::memcpy(pkt_scratch.data() + 5, payload, len);
        }
        if (serial->write_bytes(pkt_scratch.data(), pkt_scratch.size())) {
            bytes_accum += pkt_scratch.size();
            return true;
        }
        return false;
    }

    void poll_buttons(std::vector<uint8_t>& rx_buf, uint64_t& bytes_accum) {
        if (!serial) return;
        uint8_t tmp[128];
        size_t n = serial->read_available(tmp, sizeof(tmp));
        if (n > 0) {
            rx_buf.insert(rx_buf.end(), tmp, tmp + n);
        }

        while (rx_buf.size() >= 5) {
            if (rx_buf[0] != 0xAA) {
                rx_buf.erase(rx_buf.begin());
                continue;
            }
            if (rx_buf[1] != 0x55) {
                rx_buf.erase(rx_buf.begin());
                continue;
            }
            uint8_t pkt_id = rx_buf[2];
            uint16_t payload_len = (static_cast<uint16_t>(rx_buf[3]) << 8) | rx_buf[4];
            size_t total_len = 5 + static_cast<size_t>(payload_len);
            if (rx_buf.size() < total_len) {
                break;
            }
            rx_buf.erase(rx_buf.begin(), rx_buf.begin() + total_len);
            if (pkt_id == kEvtButtonToggle) {
                bool next_state = !sync_active.load();
                sync_active.store(next_state);
                state_dirty.store(true);
                uint8_t state_byte = next_state ? 0x01 : 0x00;
                send_packet(kCmdStateSync, &state_byte, 1, bytes_accum);
            }
        }
    }

    void worker_loop() {
#ifdef _WIN32
        timeBeginPeriod(1);
#endif

        std::vector<uint8_t> frame_rgb;
        bool has_frame = false;

        std::unordered_map<int, std::vector<RgbFloat>> cached_bus_buffers;
        std::unordered_map<int, int> cached_bus_orders;
        std::unordered_map<int, std::vector<RgbFloat>> prev_bus_colors;
        std::vector<uint8_t> rx_buf;
        std::vector<uint8_t> preview_scratch;
        std::vector<uint8_t> wire_scratch;

        double cpu_cores = std::max(1.0, static_cast<double>(std::thread::hardware_concurrency()));

        using Clock = std::chrono::steady_clock;
        auto last_tick = Clock::now();
        auto last_keepalive = last_tick;
        auto last_metric_time = last_tick;
        double last_cpu_sec = get_process_cpu_seconds();
        uint64_t bytes_accum = 0;
        double smoothed_fps = 0.0;
        double smoothed_frame_ms = 0.0;

        while (worker_running.load()) {
            auto loop_start = Clock::now();
            double dt = std::chrono::duration<double>(loop_start - last_tick).count();
            dt = std::max(0.0005, std::min(0.25, dt));
            last_tick = loop_start;

            // Update telemetry every 500 ms
            double metric_dt = std::chrono::duration<double>(loop_start - last_metric_time).count();
            if (metric_dt >= 0.5) {
                double now_cpu_sec = get_process_cpu_seconds();
                double cpu_pct = ((now_cpu_sec - last_cpu_sec) / (metric_dt * cpu_cores)) * 100.0;
                double ram = get_process_ram_mb();
                double kbps = (static_cast<double>(bytes_accum) / 1024.0) / metric_dt;

                last_cpu_sec = now_cpu_sec;
                bytes_accum = 0;
                last_metric_time = loop_start;

                std::lock_guard<std::mutex> lock(telem_mutex);
                telemetry.cpu_percent = std::max(0.0, cpu_pct);
                telemetry.ram_mb = ram;
                telemetry.usb_kbps = kbps;
                telemetry.current_fps = sync_active.load() ? smoothed_fps : 0.0;
                telemetry.frame_time_ms = sync_active.load() ? smoothed_frame_ms : 0.0;
                telemetry.connected = (serial && serial->is_open()) ? 1 : 0;
                telemetry.sync_active = sync_active.load() ? 1 : 0;
            }

            poll_buttons(rx_buf, bytes_accum);

            TestOverrideState ov_copy{};
            {
                std::lock_guard<std::mutex> lock(override_mutex);
                if (test_override.active) {
                    ov_copy = test_override;
                }
            }

            if (ov_copy.active) {
                OscapEngineConfig cfg_copy{};
                {
                    std::lock_guard<std::mutex> lock(cfg_mutex);
                    cfg_copy = config;
                }

                size_t n_leds = ov_copy.colors.size();
                preview_scratch.resize(n_leds * 3);
                wire_scratch.resize(n_leds * 3);

                for (size_t i = 0; i < n_leds; ++i) {
                    RgbFloat c = ov_copy.colors[i];
                    if (!ov_copy.raw) {
                        c = process_pixel(c, 1.0f, cfg_copy.brightness, cfg_copy.calibration);
                    }
                    uint8_t ur = static_cast<uint8_t>(clampf(c.r, 0.0f, 255.0f));
                    uint8_t ug = static_cast<uint8_t>(clampf(c.g, 0.0f, 255.0f));
                    uint8_t ub = static_cast<uint8_t>(clampf(c.b, 0.0f, 255.0f));

                    preview_scratch[i * 3 + 0] = ur;
                    preview_scratch[i * 3 + 1] = ug;
                    preview_scratch[i * 3 + 2] = ub;
                    map_color_order(ov_copy.color_order, ur, ug, ub, &wire_scratch[i * 3]);
                }

                {
                    std::lock_guard<std::mutex> lock(preview_mutex);
                    latest_preview[ov_copy.bus_id] = preview_scratch;
                }

                send_packet(static_cast<uint8_t>(ov_copy.bus_id), wire_scratch.data(), static_cast<uint16_t>(wire_scratch.size()), bytes_accum);
                last_keepalive = loop_start;
                sleep_ms(25);
                continue;
            }

            if (!sync_active.load()) {
                smoothed_fps = 0.0;
                smoothed_frame_ms = 0.0;
                if (capturer && capturer->monitor_index() >= 0) {
                    capturer->shutdown();
                    has_frame = false;
                    trim_unused_working_set();
                }
                if (std::chrono::duration<double>(loop_start - last_keepalive).count() >= 0.5) {
                    send_packet(kCmdKeepalive, nullptr, 0, bytes_accum);
                    last_keepalive = loop_start;
                }
                sleep_ms(20);
                continue;
            }

            OscapEngineConfig cfg_copy{};
            std::vector<OscapStripConfig> strips_copy;
            {
                std::lock_guard<std::mutex> lock(cfg_mutex);
                cfg_copy = config;
                strips_copy = strips;
            }

            int target_fps = std::max(1, std::min(360, cfg_copy.target_fps));

            if (!capturer) {
                sleep_ms(50);
                continue;
            }

            if (capturer->monitor_index() != cfg_copy.monitor_idx) {
                // Keep sending 500ms heartbeats while capturer->initialize() runs
                // (e.g. while user approves Ubuntu Wayland's Screen Share dialog)
                std::atomic<bool> init_done{false};
                std::thread init_keepalive([this, &init_done]() {
                    int tick = 0;
                    uint64_t dummy_bytes = 0;
                    while (!init_done.load()) {
                        sleep_ms(100);
                        if (init_done.load() || !worker_running.load()) break;
                        if ((++tick % 5) == 0) {
                            send_packet(kCmdKeepalive, nullptr, 0, dummy_bytes);
                        }
                    }
                });

                bool ok = capturer->initialize(cfg_copy.monitor_idx);
                init_done.store(true);
                if (init_keepalive.joinable()) {
                    init_keepalive.join();
                }

                if (!ok) {
                    sleep_ms(50);
                    continue;
                }
                last_keepalive = Clock::now();
                has_frame = false;
                state_dirty.store(true);
                trim_unused_working_set();
            }

            auto work_start = Clock::now();
            CaptureStatus status = capturer->grab_downscaled_frame(frame_rgb, 0);
            if (status == CaptureStatus::NewFrame) {
                has_frame = true;
            } else if (status == CaptureStatus::Error) {
                capturer->shutdown();
                sleep_ms(20);
                continue;
            }

            if (!has_frame) {
                if (std::chrono::duration<double>(loop_start - last_keepalive).count() >= 0.5) {
                    send_packet(kCmdKeepalive, nullptr, 0, bytes_accum);
                    last_keepalive = loop_start;
                }
                sleep_ms(2);
                continue;
            }

            if (status == CaptureStatus::NewFrame || state_dirty.exchange(false)) {
                constexpr int W = IScreenCapturer::kOutWidth;
                constexpr int H = IScreenCapturer::kOutHeight;

                cached_bus_buffers.clear();
                cached_bus_orders.clear();

                int rx_rad = std::max(1, static_cast<int>(W * cfg_copy.sample_depth * 0.5f));
                int ry_rad = std::max(1, static_cast<int>(H * cfg_copy.sample_depth * 0.5f));

                for (const auto& s : strips_copy) {
                    int count = std::abs(s.end_led - s.start_led) + 1;
                    if (count <= 0) continue;

                    int max_idx = std::max(s.start_led, s.end_led) + 1;
                    auto& buf = cached_bus_buffers[s.bus_id];
                    if (static_cast<int>(buf.size()) < max_idx) {
                        buf.resize(max_idx);
                    }
                    cached_bus_orders[s.bus_id] = s.color_order;

                    int start_addr = std::min(s.start_led, s.end_led);
                    for (int i = 0; i < count; ++i) {
                        float t = (count > 1) ? (static_cast<float>(i) / static_cast<float>(count - 1)) : 0.0f;
                        if (s.reversed) t = 1.0f - t;

                        int cx = static_cast<int>(clampf((s.x1 + t * (s.x2 - s.x1)) * (W - 1), 0.0f, static_cast<float>(W - 1)));
                        int cy = static_cast<int>(clampf((s.y1 + t * (s.y2 - s.y1)) * (H - 1), 0.0f, static_cast<float>(H - 1)));

                        int x0 = std::max(0, cx - rx_rad);
                        int x1 = std::min(W - 1, cx + rx_rad);
                        int y0 = std::max(0, cy - ry_rad);
                        int y1 = std::min(H - 1, cy + ry_rad);

                        uint32_t sum_r = 0, sum_g = 0, sum_b = 0, samples = 0;
                        for (int y = y0; y <= y1; ++y) {
                            const uint8_t* row = frame_rgb.data() + (y * W + x0) * 3;
                            for (int x = x0; x <= x1; ++x) {
                                sum_r += row[0];
                                sum_g += row[1];
                                sum_b += row[2];
                                row += 3;
                                ++samples;
                            }
                        }

                        if (samples > 0) {
                            float inv = 1.0f / static_cast<float>(samples);
                            buf[start_addr + i] = {sum_r * inv, sum_g * inv, sum_b * inv};
                        }
                    }
                }
            }

            float smooth_val = clampf(cfg_copy.smoothing, 0.0f, 1.0f);
            float alpha = 1.0f;
            if (smooth_val > 0.005f) {
                float tau = smooth_val * smooth_val * 0.80f;
                alpha = 1.0f - std::exp(-static_cast<float>(dt) / std::max(1e-4f, tau));
            }

            for (auto& kv : cached_bus_buffers) {
                int bus_id = kv.first;
                auto& target = kv.second;
                auto& prev = prev_bus_colors[bus_id];
                if (prev.size() != target.size()) {
                    prev = target;
                }

                preview_scratch.resize(target.size() * 3);
                wire_scratch.resize(target.size() * 3);
                int order = cached_bus_orders[bus_id];

                for (size_t i = 0; i < target.size(); ++i) {
                    RgbFloat c = process_pixel(target[i], cfg_copy.hdr_saturation, cfg_copy.brightness, cfg_copy.calibration);
                    prev[i].r += alpha * (c.r - prev[i].r);
                    prev[i].g += alpha * (c.g - prev[i].g);
                    prev[i].b += alpha * (c.b - prev[i].b);

                    uint8_t ur = static_cast<uint8_t>(clampf(prev[i].r, 0.0f, 255.0f));
                    uint8_t ug = static_cast<uint8_t>(clampf(prev[i].g, 0.0f, 255.0f));
                    uint8_t ub = static_cast<uint8_t>(clampf(prev[i].b, 0.0f, 255.0f));

                    preview_scratch[i * 3 + 0] = ur;
                    preview_scratch[i * 3 + 1] = ug;
                    preview_scratch[i * 3 + 2] = ub;

                    map_color_order(order, ur, ug, ub, &wire_scratch[i * 3]);
                }

                {
                    std::lock_guard<std::mutex> lock(preview_mutex);
                    latest_preview[bus_id] = preview_scratch;
                }

                send_packet(static_cast<uint8_t>(bus_id), wire_scratch.data(), static_cast<uint16_t>(wire_scratch.size()), bytes_accum);
            }

            double work_ms = std::chrono::duration<double, std::milli>(Clock::now() - work_start).count();
            smoothed_frame_ms = (smoothed_frame_ms == 0.0) ? work_ms : (0.85 * smoothed_frame_ms + 0.15 * work_ms);
            last_keepalive = loop_start;

            double target_interval = 1.0 / static_cast<double>(target_fps);
            double elapsed = std::chrono::duration<double>(Clock::now() - loop_start).count();
            double remaining = target_interval - elapsed;
#ifdef _WIN32
            if (remaining > 0.0025) {
                Sleep(static_cast<DWORD>((remaining - 0.0015) * 1000.0));
            }
#else
            if (remaining > 0.0015) {
                std::this_thread::sleep_for(std::chrono::duration<double>(remaining - 0.001));
            }
#endif
            while (std::chrono::duration<double>(Clock::now() - loop_start).count() < target_interval) {
                cpu_relax();
            }

            double iter_dt = std::chrono::duration<double>(Clock::now() - loop_start).count();
            if (iter_dt > 0.0) {
                double inst_fps = 1.0 / iter_dt;
                smoothed_fps = (smoothed_fps <= 0.0) ? inst_fps : (0.85 * smoothed_fps + 0.15 * inst_fps);
            }
        }

        if (capturer) {
            capturer->shutdown();
        }
#ifdef _WIN32
        timeEndPeriod(1);
#endif
    }

    void disconnect() {
        sync_active.store(false);
        worker_running.store(false);
        if (worker_thread.joinable()) {
            worker_thread.join();
        }
        if (serial && serial->is_open()) {
            uint64_t dummy = 0;
            uint8_t off = 0x00;
            send_packet(kCmdStateSync, &off, 1, dummy);
            serial->close();
        }
    }
};

extern "C" {

OSCAP_API OscapEngineHandle* oscap_create(void) {
    return new OscapEngineHandle();
}

OSCAP_API void oscap_destroy(OscapEngineHandle* engine) {
    delete engine;
}

OSCAP_API void oscap_set_config(OscapEngineHandle* engine, const OscapEngineConfig* cfg) {
    if (!engine || !cfg) return;
    std::lock_guard<std::mutex> lock(engine->cfg_mutex);
    engine->config = *cfg;
    engine->state_dirty.store(true);
}

OSCAP_API void oscap_set_strips(OscapEngineHandle* engine, const OscapStripConfig* strips, int32_t count) {
    if (!engine || count < 0 || (count > 0 && !strips)) return;
    std::lock_guard<std::mutex> lock(engine->cfg_mutex);
    if (count == 0) {
        engine->strips.clear();
    } else {
        engine->strips.assign(strips, strips + count);
    }
    engine->state_dirty.store(true);
}

OSCAP_API int32_t oscap_connect(OscapEngineHandle* engine, const char* port) {
    if (!engine || !engine->serial) return 0;
    engine->disconnect();

    int baud = 921600;
    {
        std::lock_guard<std::mutex> lock(engine->cfg_mutex);
        baud = engine->config.baud_rate;
    }

    std::string target = (port && port[0] != '\0') ? port : "AUTO";
#ifdef _WIN32
    if (target.rfind("/dev/", 0) == 0) {
        target = "AUTO";
    }
#else
    if (target.rfind("COM", 0) == 0 || target.rfind("com", 0) == 0) {
        target = "AUTO";
    }
#endif
    if (target == "AUTO" || target == "auto") {
        target = auto_discover_platform_serial(baud);
        if (target.empty()) {
            return 0;
        }
    }

    if (!engine->serial->open(target, baud)) {
        return 0;
    }

    sleep_ms(150);
    uint64_t dummy = 0;
    uint8_t ready_state = 0x00;
    engine->send_packet(kCmdDiscovery, nullptr, 0, dummy);
    engine->send_packet(kCmdStateSync, &ready_state, 1, dummy);

    engine->worker_running.store(true);
    engine->worker_thread = std::thread(&OscapEngineHandle::worker_loop, engine);
    trim_unused_working_set();
    return 1;
}

OSCAP_API void oscap_disconnect(OscapEngineHandle* engine) {
    if (engine) engine->disconnect();
}

OSCAP_API int32_t oscap_get_connected_port(OscapEngineHandle* engine, char* out_buf, int32_t max_len) {
    if (!engine || !engine->serial || !out_buf || max_len <= 0) return 0;
    std::string p = engine->serial->port_name();
    if (p.empty()) {
        out_buf[0] = '\0';
        return 0;
    }
    std::strncpy(out_buf, p.c_str(), static_cast<size_t>(max_len - 1));
    out_buf[max_len - 1] = '\0';
    return static_cast<int32_t>(p.size());
}

OSCAP_API int32_t oscap_start_sync(OscapEngineHandle* engine) {
    if (!engine || !engine->serial || !engine->serial->is_open()) return 0;
    uint64_t dummy = 0;
    uint8_t active_state = 0x01;
    engine->send_packet(kCmdStateSync, &active_state, 1, dummy);
    engine->state_dirty.store(true);
    engine->sync_active.store(true);
    return 1;
}

OSCAP_API void oscap_stop_sync(OscapEngineHandle* engine) {
    if (!engine) return;
    engine->sync_active.store(false);
    if (engine->serial && engine->serial->is_open()) {
        uint64_t dummy = 0;
        uint8_t ready_state = 0x00;
        engine->send_packet(kCmdStateSync, &ready_state, 1, dummy);
    }
}

OSCAP_API int32_t oscap_is_sync_active(OscapEngineHandle* engine) {
    if (!engine) return 0;
    return engine->sync_active.load() ? 1 : 0;
}

OSCAP_API void oscap_set_test_override(
    OscapEngineHandle* engine,
    int32_t bus_id,
    const uint8_t* rgb_data,
    int32_t led_count,
    int32_t raw,
    int32_t color_order
) {
    if (!engine || !rgb_data || led_count <= 0) return;
    std::lock_guard<std::mutex> lock(engine->override_mutex);
    engine->test_override.active = true;
    engine->test_override.bus_id = bus_id;
    engine->test_override.raw = (raw != 0);
    engine->test_override.color_order = color_order;
    engine->test_override.colors.resize(static_cast<size_t>(led_count));
    for (int32_t i = 0; i < led_count; ++i) {
        engine->test_override.colors[i] = {
            static_cast<float>(rgb_data[i * 3 + 0]),
            static_cast<float>(rgb_data[i * 3 + 1]),
            static_cast<float>(rgb_data[i * 3 + 2])
        };
    }
}

OSCAP_API void oscap_clear_test_override(OscapEngineHandle* engine) {
    if (!engine) return;
    {
        std::lock_guard<std::mutex> lock(engine->override_mutex);
        engine->test_override.active = false;
        engine->test_override.colors.clear();
    }
    if (!engine->sync_active.load() && engine->serial && engine->serial->is_open()) {
        uint64_t dummy = 0;
        uint8_t ready_state = 0x00;
        engine->send_packet(kCmdStateSync, &ready_state, 1, dummy);
    }
}

OSCAP_API void oscap_get_telemetry(OscapEngineHandle* engine, OscapTelemetry* out_telemetry) {
    if (!engine || !out_telemetry) return;
    std::lock_guard<std::mutex> lock(engine->telem_mutex);
    *out_telemetry = engine->telemetry;
}

OSCAP_API int32_t oscap_get_preview(OscapEngineHandle* engine, int32_t bus_id, uint8_t* out_rgb, int32_t max_leds) {
    if (!engine || !out_rgb || max_leds <= 0) return 0;
    std::lock_guard<std::mutex> lock(engine->preview_mutex);
    auto it = engine->latest_preview.find(bus_id);
    if (it == engine->latest_preview.end()) return 0;
    int32_t avail_leds = static_cast<int32_t>(it->second.size() / 3);
    int32_t to_copy = std::min(avail_leds, max_leds);
    std::memcpy(out_rgb, it->second.data(), static_cast<size_t>(to_copy) * 3);
    return to_copy;
}

OSCAP_API const char* oscap_get_backend_name(OscapEngineHandle* engine) {
    if (!engine || !engine->capturer) return "C++ Native Core";
    return engine->capturer->backend_name();
}

OSCAP_API int32_t oscap_get_monitors(OscapMonitorInfo* out_monitors, int32_t max_count) {
    auto list = enumerate_platform_monitors();
    if (!out_monitors || max_count <= 0) {
        return static_cast<int32_t>(list.size());
    }
    int32_t n = std::min(static_cast<int32_t>(list.size()), max_count);
    for (int32_t i = 0; i < n; ++i) {
        out_monitors[i].index = list[i].index;
        out_monitors[i].width = list[i].width;
        out_monitors[i].height = list[i].height;
        out_monitors[i].is_primary = list[i].is_primary ? 1 : 0;
        std::strncpy(out_monitors[i].name, list[i].name.c_str(), sizeof(out_monitors[i].name) - 1);
        out_monitors[i].name[sizeof(out_monitors[i].name) - 1] = '\0';
    }
    return static_cast<int32_t>(list.size());
}

} // extern "C"
