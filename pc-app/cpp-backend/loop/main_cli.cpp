#include "oscap_core.h"

#ifdef _WIN32
  #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
  #endif
  #include <windows.h>
#else
  #include <csignal>
#endif

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>

static std::atomic<bool> g_keep_running{true};

#ifdef _WIN32
BOOL WINAPI ConsoleHandler(DWORD signal) {
    if (signal == CTRL_C_EVENT || signal == CTRL_CLOSE_EVENT) {
        g_keep_running.store(false);
        return TRUE;
    }
    return FALSE;
}
#else
void SignalHandler(int) {
    g_keep_running.store(false);
}
#endif

int main(int argc, char** argv) {
#ifdef _WIN32
    SetConsoleCtrlHandler(ConsoleHandler, TRUE);
#else
    std::signal(SIGINT, SignalHandler);
    std::signal(SIGTERM, SignalHandler);
#endif

    const char* port = (argc >= 2) ? argv[1] : "AUTO";
    int target_fps = (argc >= 3) ? std::atoi(argv[2]) : 165;

    OscapEngineHandle* engine = oscap_create();
    const char* backend = oscap_get_backend_name(engine);

    std::printf("=== OSCAP Native C++ Engine [%s] ===\n", backend ? backend : "160x90");
    std::printf("Searching for controller (%s) @ %d FPS...\n", port, target_fps);

    OscapEngineConfig cfg{};
    cfg.baud_rate = 921600;
    cfg.target_fps = target_fps;
    cfg.monitor_idx = 0;
    cfg.brightness = 0.85f;
    cfg.smoothing = 0.35f;
    cfg.hdr_saturation = 1.45f;
    cfg.sample_depth = 0.12f;
    cfg.calibration = {1.0f, 0.92f, 0.80f, 1.0f, 1.12f, 1.08f, -6.0f, 4.0f, 8.0f, 5.0f};
    oscap_set_config(engine, &cfg);

    // Default 3-strip setup matching engine.py DEFAULT_CONFIG
    OscapStripConfig strips[3] = {
        {0, 15, 34, OSCAP_ORDER_RBG, 0, 0.0f, 0.04f, 1.0f, 0.04f},   // Top Beam
        {0, 35, 49, OSCAP_ORDER_RBG, 0, 0.97f, 0.0f, 0.97f, 1.0f},   // Right Edge
        {0, 0,  14, OSCAP_ORDER_RBG, 1, 0.03f, 0.021f, 0.03f, 1.0f}  // Left Edge (Reversed)
    };
    oscap_set_strips(engine, strips, 3);

    if (!oscap_connect(engine, port)) {
#ifdef _WIN32
        std::printf("[ERROR] No OSCAP controller found. Check USB cable or pass COM port (e.g. oscap_cli.exe COM5).\n");
#else
        std::printf("[ERROR] No OSCAP controller found. Check USB cable, dialout permissions, or pass port (e.g. ./oscap_cli /dev/ttyACM0).\n");
#endif
        oscap_destroy(engine);
        return 1;
    }

    char connected_port[128]{};
    oscap_get_connected_port(engine, connected_port, sizeof(connected_port));
    std::printf("[CONNECTED] %s — Starting live sync (Press Ctrl+C to stop)\n\n", connected_port);

    oscap_start_sync(engine);

    while (g_keep_running.load()) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
        OscapTelemetry t{};
        oscap_get_telemetry(engine, &t);
        std::printf(
            "[%s] FPS: %5.1f / %d | CPU: %5.2f%% | RAM: %5.1f MB | Frame: %5.2f ms | USB: %6.1f KB/s\n",
            oscap_get_backend_name(engine),
            t.current_fps, target_fps, t.cpu_percent, t.ram_mb, t.frame_time_ms, t.usb_kbps
        );
    }

    std::printf("\nStopping sync and turning off LEDs...\n");
    oscap_stop_sync(engine);
    oscap_disconnect(engine);
    oscap_destroy(engine);
    return 0;
}
