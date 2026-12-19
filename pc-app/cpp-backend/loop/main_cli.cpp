#include "oscap_core.h"

#ifdef _WIN32
  #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
  #endif
  #include <windows.h>
#else
  #include <csignal>
  #include <unistd.h>
#endif

#include <atomic>
#include <cctype>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

std::atomic<bool> g_keep_running{true};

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

std::string read_file_text(const std::string& path) {
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs) return {};
    std::ostringstream ss;
    ss << ifs.rdbuf();
    return ss.str();
}

size_t find_key_value_start(const std::string& json, const std::string& key) {
    std::string needle = "\"" + key + "\"";
    size_t pos = json.find(needle);
    if (pos == std::string::npos) return std::string::npos;
    pos = json.find(':', pos + needle.size());
    if (pos == std::string::npos) return std::string::npos;
    ++pos;
    while (pos < json.size() && std::isspace(static_cast<unsigned char>(json[pos]))) {
        ++pos;
    }
    return pos;
}

std::string json_get_string(const std::string& json, const std::string& key, const std::string& def_val) {
    size_t pos = find_key_value_start(json, key);
    if (pos == std::string::npos || pos >= json.size() || json[pos] != '"') return def_val;
    ++pos;
    std::string out;
    while (pos < json.size() && json[pos] != '"') {
        if (json[pos] == '\\' && (pos + 1) < json.size()) {
            ++pos;
        }
        out.push_back(json[pos++]);
    }
    return out;
}

double json_get_number(const std::string& json, const std::string& key, double def_val) {
    size_t pos = find_key_value_start(json, key);
    if (pos == std::string::npos || pos >= json.size()) return def_val;
    const char* start = json.c_str() + pos;
    char* end = nullptr;
    double val = std::strtod(start, &end);
    return (end != start) ? val : def_val;
}

bool json_get_bool(const std::string& json, const std::string& key, bool def_val) {
    size_t pos = find_key_value_start(json, key);
    if (pos == std::string::npos || pos >= json.size()) return def_val;
    if (json.compare(pos, 4, "true") == 0) return true;
    if (json.compare(pos, 5, "false") == 0) return false;
    return def_val;
}

std::string json_get_object(const std::string& json, const std::string& key) {
    size_t pos = find_key_value_start(json, key);
    if (pos == std::string::npos || pos >= json.size() || json[pos] != '{') return {};
    int depth = 0;
    size_t start = pos;
    for (size_t i = pos; i < json.size(); ++i) {
        if (json[i] == '{') ++depth;
        else if (json[i] == '}') {
            --depth;
            if (depth == 0) return json.substr(start, i - start + 1);
        }
    }
    return {};
}

std::vector<std::string> json_get_array_objects(const std::string& json, const std::string& key) {
    std::vector<std::string> items;
    size_t pos = find_key_value_start(json, key);
    if (pos == std::string::npos || pos >= json.size() || json[pos] != '[') return items;

    int arr_depth = 0;
    int obj_depth = 0;
    size_t obj_start = std::string::npos;

    for (size_t i = pos; i < json.size(); ++i) {
        char c = json[i];
        if (c == '[' && obj_depth == 0) {
            ++arr_depth;
        } else if (c == ']' && obj_depth == 0) {
            --arr_depth;
            if (arr_depth <= 0) break;
        } else if (c == '{') {
            if (obj_depth == 0) obj_start = i;
            ++obj_depth;
        } else if (c == '}') {
            --obj_depth;
            if (obj_depth == 0 && obj_start != std::string::npos) {
                items.push_back(json.substr(obj_start, i - obj_start + 1));
                obj_start = std::string::npos;
            }
        }
    }
    return items;
}

int parse_color_order_str(const std::string& s) {
    if (s == "RBG") return OSCAP_ORDER_RBG;
    if (s == "GRB") return OSCAP_ORDER_GRB;
    if (s == "GBR") return OSCAP_ORDER_GBR;
    if (s == "BRG") return OSCAP_ORDER_BRG;
    if (s == "BGR") return OSCAP_ORDER_BGR;
    return OSCAP_ORDER_RGB;
}

std::string resolve_default_config_path() {
    const char* candidates[] = {
        "oscap_config.json",
        "../oscap_config.json",
        "../../oscap_config.json",
        "pc-app/oscap_config.json"
    };
    for (const char* c : candidates) {
        std::ifstream f(c);
        if (f.good()) return c;
    }
    return {};
}

} // namespace

int main(int argc, char** argv) {
#ifdef _WIN32
    SetConsoleCtrlHandler(ConsoleHandler, TRUE);
#else
    std::signal(SIGINT, SignalHandler);
    std::signal(SIGTERM, SignalHandler);
#endif

    std::string port_arg;
    int fps_override = 0;
    std::string config_path;
    std::string pidfile_path;

    std::vector<std::string> positional;
    for (int i = 1; i < argc; ++i) {
        std::string a(argv[i]);
        if (a == "--config" && (i + 1) < argc) {
            config_path = argv[++i];
        } else if (a == "--fps" && (i + 1) < argc) {
            fps_override = std::atoi(argv[++i]);
        } else if (a == "--port" && (i + 1) < argc) {
            port_arg = argv[++i];
        } else if (a == "--pidfile" && (i + 1) < argc) {
            pidfile_path = argv[++i];
        } else {
            positional.push_back(a);
        }
    }

    if (positional.size() >= 1 && port_arg.empty()) port_arg = positional[0];
    if (positional.size() >= 2 && fps_override <= 0) fps_override = std::atoi(positional[1].c_str());
    if (positional.size() >= 3 && config_path.empty()) config_path = positional[2];

    if (config_path.empty()) {
        config_path = resolve_default_config_path();
    }

#ifndef _WIN32
    if (!pidfile_path.empty()) {
        std::ofstream pf(pidfile_path, std::ios::trunc);
        if (pf) {
            pf << ::getpid() << "\n";
        }
    }
#endif

    OscapEngineHandle* engine = oscap_create();

    OscapEngineConfig cfg{};
    cfg.baud_rate = 921600;
    cfg.target_fps = 60;
    cfg.monitor_idx = 0;
    cfg.brightness = 0.85f;
    cfg.smoothing = 0.35f;
    cfg.hdr_saturation = 1.45f;
    cfg.sample_depth = 0.12f;
    cfg.calibration = {1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 0.0f, 0.0f, 0.0f, 5.0f};

    std::string configured_port = "AUTO";
    std::vector<OscapStripConfig> strips;

    if (!config_path.empty()) {
        std::string text = read_file_text(config_path);
        if (!text.empty()) {
            std::printf("[CONFIG] Loaded %s\n", config_path.c_str());
            configured_port = json_get_string(text, "com_port", "AUTO");
            cfg.baud_rate = static_cast<int32_t>(json_get_number(text, "baud_rate", 921600));
            cfg.target_fps = static_cast<int32_t>(json_get_number(text, "target_fps", 60));
            cfg.monitor_idx = static_cast<int32_t>(json_get_number(text, "monitor_idx", 0));
            cfg.brightness = static_cast<float>(json_get_number(text, "brightness", 0.85));
            cfg.smoothing = static_cast<float>(json_get_number(text, "smoothing", 0.35));
            cfg.hdr_saturation = static_cast<float>(json_get_number(text, "hdr_saturation", 1.45));
            cfg.sample_depth = static_cast<float>(json_get_number(text, "sample_depth", 0.12));

            std::string cal_obj = json_get_object(text, "color_calibration");
            if (!cal_obj.empty()) {
                cfg.calibration.gain_r = static_cast<float>(json_get_number(cal_obj, "gain_r", 1.0));
                cfg.calibration.gain_g = static_cast<float>(json_get_number(cal_obj, "gain_g", 1.0));
                cfg.calibration.gain_b = static_cast<float>(json_get_number(cal_obj, "gain_b", 1.0));
                cfg.calibration.gamma_r = static_cast<float>(json_get_number(cal_obj, "gamma_r", 1.0));
                cfg.calibration.gamma_g = static_cast<float>(json_get_number(cal_obj, "gamma_g", 1.0));
                cfg.calibration.gamma_b = static_cast<float>(json_get_number(cal_obj, "gamma_b", 1.0));
                cfg.calibration.hue_shift_warm = static_cast<float>(json_get_number(cal_obj, "hue_shift_warm", 0.0));
                cfg.calibration.hue_shift_cyan = static_cast<float>(json_get_number(cal_obj, "hue_shift_cyan", 0.0));
                cfg.calibration.hue_shift_purple = static_cast<float>(json_get_number(cal_obj, "hue_shift_purple", 0.0));
                cfg.calibration.black_cutoff = static_cast<float>(json_get_number(cal_obj, "black_cutoff", 5.0));
            }

            auto strip_objs = json_get_array_objects(text, "strips");
            for (const auto& so : strip_objs) {
                OscapStripConfig sc{};
                sc.bus_id = static_cast<int32_t>(json_get_number(so, "bus_id", 0));
                sc.start_led = static_cast<int32_t>(json_get_number(so, "start_led", 0));
                sc.end_led = static_cast<int32_t>(json_get_number(so, "end_led", 0));
                sc.color_order = parse_color_order_str(json_get_string(so, "color_order", "RGB"));
                sc.reversed = json_get_bool(so, "reversed", false) ? 1 : 0;
                sc.x1 = static_cast<float>(json_get_number(so, "x1", 0.0));
                sc.y1 = static_cast<float>(json_get_number(so, "y1", 0.0));
                sc.x2 = static_cast<float>(json_get_number(so, "x2", 1.0));
                sc.y2 = static_cast<float>(json_get_number(so, "y2", 0.0));
                strips.push_back(sc);
            }
        }
    }

    if (fps_override > 0) {
        cfg.target_fps = fps_override;
    }
    std::string final_port = !port_arg.empty() ? port_arg : configured_port;

    oscap_set_config(engine, &cfg);
    if (!strips.empty()) {
        oscap_set_strips(engine, strips.data(), static_cast<int32_t>(strips.size()));
    } else {
        oscap_set_strips(engine, nullptr, 0);
    }

    const char* backend = oscap_get_backend_name(engine);
    std::printf("=== OSCAP Native C++ Engine [%s] ===\n", backend ? backend : "160x90");
    std::printf(
        "Connecting to controller (%s) | Monitor %d | %zu zones | %d FPS cap...\n",
        final_port.c_str(), cfg.monitor_idx, strips.size(), cfg.target_fps
    );

    if (!oscap_connect(engine, final_port.c_str())) {
        if (final_port != "AUTO" && final_port != "auto") {
            if (!oscap_connect(engine, "AUTO")) {
                std::printf("[ERROR] No OSCAP controller found.\n");
                oscap_destroy(engine);
#ifndef _WIN32
                if (!pidfile_path.empty()) ::unlink(pidfile_path.c_str());
#endif
                return 1;
            }
        } else {
            std::printf("[ERROR] No OSCAP controller found.\n");
            oscap_destroy(engine);
#ifndef _WIN32
            if (!pidfile_path.empty()) ::unlink(pidfile_path.c_str());
#endif
            return 1;
        }
    }

    char connected_port[128]{};
    oscap_get_connected_port(engine, connected_port, sizeof(connected_port));
    std::printf("[CONNECTED] %s — Live sync active (Press Ctrl+C to stop)\n\n", connected_port);

    oscap_start_sync(engine);

    while (g_keep_running.load()) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
        OscapTelemetry t{};
        oscap_get_telemetry(engine, &t);
        std::printf(
            "[%s] FPS: %5.1f / %d | CPU: %5.2f%% | RAM: %5.1f MB | Frame: %5.2f ms | USB: %6.1f KB/s\n",
            oscap_get_backend_name(engine),
            t.current_fps, cfg.target_fps, t.cpu_percent, t.ram_mb, t.frame_time_ms, t.usb_kbps
        );
        std::fflush(stdout);
    }

    std::printf("\nStopping sync and turning off LEDs...\n");
    oscap_stop_sync(engine);
    oscap_disconnect(engine);
    oscap_destroy(engine);

#ifndef _WIN32
    if (!pidfile_path.empty()) {
        ::unlink(pidfile_path.c_str());
    }
#endif
    return 0;
}
