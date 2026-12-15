#include "oscap_core.h"
#include <windows.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>

static std::atomic<bool> g_keep_running{true};

BOOL WINAPI ConsoleHandler(DWORD signal) {
    if (signal == CTRL_C_EVENT || signal == CTRL_CLOSE_EVENT) {
        g_keep_running.store(false);
        return TRUE;
    }
    return FALSE;
}

int main(int argc, char** argv) {
    SetConsoleCtrlHandler(ConsoleHandler, TRUE);

    const char* port = (argc >= 2) ? argv[1] : "AUTO";
    int target_fps = (argc >= 3) ? std::atoi(argv[2]) : 165;

    std::printf("=== OSCAP Native C++ Engine (GPU D3D11 Downscale 160x90) ===\n");
    std::printf("Searching for controller (%s) @ %d FPS...\n", port, target_fps);

    OscapEngineHandle* engine = oscap_create();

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
        std::printf("[ERROR] No OSCAP controller found. Check USB cable or pass COM port (e.g. oscap_cli.exe COM5).\n");
        oscap_destroy(engine);
        return 1;
    }

    char connected_port[32]{};
    oscap_get_connected_port(engine, connected_port, sizeof(connected_port));
    std::printf("[CONNECTED] %s — Starting live sync (Press Ctrl+C to stop)\n\n", connected_port);

    oscap_start_sync(engine);

    while (g_keep_running.load()) {
        Sleep(1000);
        OscapTelemetry t{};
        oscap_get_telemetry(engine, &t);
        std::printf(
            "[C++ TELEMETRY] FPS: %5.1f / %d | CPU: %5.2f%% | RAM: %5.1f MB | Frame: %5.2f ms | USB: %6.1f KB/s\n",
            t.current_fps, target_fps, t.cpu_percent, t.ram_mb, t.frame_time_ms, t.usb_kbps
        );
    }

    std::printf("\nStopping sync and turning off LEDs...\n");
    oscap_stop_sync(engine);
    oscap_disconnect(engine);
    oscap_destroy(engine);
    return 0;
}