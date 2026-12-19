#ifndef WIN32_LEAN_AND_MEAN
  #define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
  #define NOMINMAX
#endif

#include "oscap_core.h"
#include <windows.h>
#include <shellapi.h>

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace {

constexpr UINT kTrayIconId = 1001;
constexpr UINT kWmTrayCallback = WM_USER + 42;
constexpr UINT_PTR kTimerPollId = 1;

enum MenuId {
    IDM_TOGGLE_SYNC = 2001,
    IDM_OPEN_STUDIO = 2002,
    IDM_RELOAD_CFG  = 2003,
    IDM_AUTOSTART   = 2004,
    IDM_EXIT        = 2005
};

OscapEngineHandle* g_engine = nullptr;
HWND g_hwnd = nullptr;
HANDLE g_single_instance_mutex = nullptr;
HANDLE g_stop_event = nullptr;

std::string g_exe_dir;
std::string g_config_path;
std::string g_configured_port = "AUTO";
FILETIME g_last_cfg_write{};
DWORD g_last_connect_attempt = 0;

// --- Minimal Self-Contained JSON Config Reader for oscap_config.json ---

std::string get_exe_directory() {
    char buf[MAX_PATH]{};
    GetModuleFileNameA(nullptr, buf, MAX_PATH);
    std::string path(buf);
    size_t pos = path.find_last_of("\\/");
    return (pos != std::string::npos) ? path.substr(0, pos) : ".";
}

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

bool load_and_apply_config() {
    if (!g_engine) return false;
    std::string text = read_file_text(g_config_path);
    if (text.empty()) return false;

    g_configured_port = json_get_string(text, "com_port", "AUTO");

    OscapEngineConfig cfg{};
    cfg.baud_rate = static_cast<int32_t>(json_get_number(text, "baud_rate", 921600));
    cfg.target_fps = static_cast<int32_t>(json_get_number(text, "target_fps", 165));
    cfg.monitor_idx = static_cast<int32_t>(json_get_number(text, "monitor_idx", 0));
    cfg.brightness = static_cast<float>(json_get_number(text, "brightness", 0.85));
    cfg.smoothing = static_cast<float>(json_get_number(text, "smoothing", 0.35));
    cfg.hdr_saturation = static_cast<float>(json_get_number(text, "hdr_saturation", 1.45));
    cfg.sample_depth = static_cast<float>(json_get_number(text, "sample_depth", 0.12));

    std::string cal_obj = json_get_object(text, "color_calibration");
    cfg.calibration.gain_r = static_cast<float>(json_get_number(cal_obj, "gain_r", 1.0));
    cfg.calibration.gain_g = static_cast<float>(json_get_number(cal_obj, "gain_g", 0.92));
    cfg.calibration.gain_b = static_cast<float>(json_get_number(cal_obj, "gain_b", 0.80));
    cfg.calibration.gamma_r = static_cast<float>(json_get_number(cal_obj, "gamma_r", 1.0));
    cfg.calibration.gamma_g = static_cast<float>(json_get_number(cal_obj, "gamma_g", 1.12));
    cfg.calibration.gamma_b = static_cast<float>(json_get_number(cal_obj, "gamma_b", 1.08));
    cfg.calibration.hue_shift_warm = static_cast<float>(json_get_number(cal_obj, "hue_shift_warm", -6.0));
    cfg.calibration.hue_shift_cyan = static_cast<float>(json_get_number(cal_obj, "hue_shift_cyan", 4.0));
    cfg.calibration.hue_shift_purple = static_cast<float>(json_get_number(cal_obj, "hue_shift_purple", 8.0));
    cfg.calibration.black_cutoff = static_cast<float>(json_get_number(cal_obj, "black_cutoff", 5.0));

    oscap_set_config(g_engine, &cfg);

    auto strip_objs = json_get_array_objects(text, "strips");
    std::vector<OscapStripConfig> strips;
    strips.reserve(strip_objs.size());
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

    if (!strips.empty()) {
        oscap_set_strips(g_engine, strips.data(), static_cast<int32_t>(strips.size()));
    } else {
        oscap_set_strips(g_engine, nullptr, 0);
    }

    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (GetFileAttributesExA(g_config_path.c_str(), GetFileExInfoStandard, &fad)) {
        g_last_cfg_write = fad.ftLastWriteTime;
    }
    return true;
}

// --- Windows Autostart Registry Helpers ---

bool is_autostart_enabled() {
    HKEY hkey = nullptr;
    if (RegOpenKeyExA(HKEY_CURRENT_USER, "Software\\Microsoft\\Windows\\CurrentVersion\\Run", 0, KEY_READ, &hkey) != ERROR_SUCCESS) {
        return false;
    }
    DWORD type = 0;
    DWORD size = 0;
    LONG res = RegQueryValueExA(hkey, "OSCAPBackgroundService", nullptr, &type, nullptr, &size);
    RegCloseKey(hkey);
    return (res == ERROR_SUCCESS && size > 0);
}

void set_autostart_enabled(bool enable) {
    HKEY hkey = nullptr;
    if (RegOpenKeyExA(HKEY_CURRENT_USER, "Software\\Microsoft\\Windows\\CurrentVersion\\Run", 0, KEY_WRITE, &hkey) != ERROR_SUCCESS) {
        return;
    }
    if (enable) {
        char exe_path[MAX_PATH]{};
        GetModuleFileNameA(nullptr, exe_path, MAX_PATH);
        std::string cmd = std::string("\"") + exe_path + "\"";
        RegSetValueExA(hkey, "OSCAPBackgroundService", 0, REG_SZ, reinterpret_cast<const BYTE*>(cmd.c_str()), static_cast<DWORD>(cmd.size() + 1));
    } else {
        RegDeleteValueA(hkey, "OSCAPBackgroundService");
    }
    RegCloseKey(hkey);
}

// --- System Tray Icon & Context Menu ---

void update_tray_tooltip() {
    if (!g_hwnd || !g_engine) return;
    OscapTelemetry t{};
    oscap_get_telemetry(g_engine, &t);

    char port_buf[32]{};
    oscap_get_connected_port(g_engine, port_buf, sizeof(port_buf));

    char tip[128]{};
    if (!t.connected) {
        std::snprintf(tip, sizeof(tip), "OSCAP Service — Searching Controller...");
    } else if (t.sync_active) {
        std::snprintf(tip, sizeof(tip), "OSCAP (%s) — Active %.0f FPS | %.1f MB", port_buf, t.current_fps, t.ram_mb);
    } else {
        std::snprintf(tip, sizeof(tip), "OSCAP (%s) — Ready (Press Pico Button)", port_buf);
    }

    NOTIFYICONDATAA nid{};
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = kTrayIconId;
    nid.uFlags = NIF_TIP;
    std::strncpy(nid.szTip, tip, sizeof(nid.szTip) - 1);
    Shell_NotifyIconA(NIM_MODIFY, &nid);
}

void show_tray_menu() {
    POINT pt{};
    GetCursorPos(&pt);

    OscapTelemetry t{};
    oscap_get_telemetry(g_engine, &t);

    char port_buf[32]{};
    oscap_get_connected_port(g_engine, port_buf, sizeof(port_buf));

    char status_line[96]{};
    if (!t.connected) {
        std::snprintf(status_line, sizeof(status_line), "Status: Searching Controller...");
    } else if (t.sync_active) {
        std::snprintf(status_line, sizeof(status_line), "Status: %s • Active (%.0f FPS)", port_buf, t.current_fps);
    } else {
        std::snprintf(status_line, sizeof(status_line), "Status: %s • Ready", port_buf);
    }

    HMENU menu = CreatePopupMenu();
    AppendMenuA(menu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, status_line);
    AppendMenuA(menu, MF_SEPARATOR, 0, nullptr);

    AppendMenuA(
        menu,
        MF_STRING | (t.connected ? 0 : MF_GRAYED),
        IDM_TOGGLE_SYNC,
        t.sync_active ? "Stop Live Sync" : "Start Live Sync"
    );
    AppendMenuA(menu, MF_STRING, IDM_OPEN_STUDIO, "Open OSCAP Studio Editor");
    AppendMenuA(menu, MF_STRING, IDM_RELOAD_CFG, "Reload Configuration");
    AppendMenuA(menu, MF_SEPARATOR, 0, nullptr);

    UINT auto_flags = MF_STRING | (is_autostart_enabled() ? MF_CHECKED : MF_UNCHECKED);
    AppendMenuA(menu, auto_flags, IDM_AUTOSTART, "Start with Windows");
    AppendMenuA(menu, MF_SEPARATOR, 0, nullptr);
    AppendMenuA(menu, MF_STRING, IDM_EXIT, "Exit Background Service");

    SetForegroundWindow(g_hwnd);
    TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN, pt.x, pt.y, 0, g_hwnd, nullptr);
    PostMessageA(g_hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);
}

void launch_studio_editor() {
    // Release serial port FIRST before launching Studio so Studio connects instantly without waiting
    if (g_engine) {
        oscap_stop_sync(g_engine);
        oscap_disconnect(g_engine);
    }

    // Prefer local .venv pythonw/python if present, else system python
    std::string venv_pyw = g_exe_dir + "\\.venv\\Scripts\\pythonw.exe";
    std::string venv_py = g_exe_dir + "\\.venv\\Scripts\\python.exe";
    std::string script = "\"" + g_exe_dir + "\\visualizer_gui.py\"";

    const char* interpreter = "python";
    if (GetFileAttributesA(venv_pyw.c_str()) != INVALID_FILE_ATTRIBUTES) {
        interpreter = venv_pyw.c_str();
    } else if (GetFileAttributesA(venv_py.c_str()) != INVALID_FILE_ATTRIBUTES) {
        interpreter = venv_py.c_str();
    }

    ShellExecuteA(nullptr, "open", interpreter, script.c_str(), g_exe_dir.c_str(), SW_SHOWNORMAL);
    if (g_hwnd) {
        DestroyWindow(g_hwnd);
    }
}

LRESULT CALLBACK WindowProc(HWND hwnd, UINT msg, WPARAM wparam, LPARAM lparam) {
    switch (msg) {
        case kWmTrayCallback:
            if (lparam == WM_RBUTTONUP || lparam == WM_CONTEXTMENU) {
                show_tray_menu();
            } else if (lparam == WM_LBUTTONDBLCLK) {
                if (oscap_is_sync_active(g_engine)) {
                    oscap_stop_sync(g_engine);
                } else {
                    oscap_start_sync(g_engine);
                }
                update_tray_tooltip();
            }
            return 0;

        case WM_COMMAND:
            switch (LOWORD(wparam)) {
                case IDM_TOGGLE_SYNC:
                    if (oscap_is_sync_active(g_engine)) {
                        oscap_stop_sync(g_engine);
                    } else {
                        oscap_start_sync(g_engine);
                    }
                    update_tray_tooltip();
                    break;

                case IDM_OPEN_STUDIO:
                    launch_studio_editor();
                    break;

                case IDM_RELOAD_CFG:
                    load_and_apply_config();
                    break;

                case IDM_AUTOSTART:
                    set_autostart_enabled(!is_autostart_enabled());
                    break;

                case IDM_EXIT:
                    DestroyWindow(hwnd);
                    break;
            }
            return 0;

        case WM_TIMER:
            if (wparam == kTimerPollId) {
                // 1. Check if Studio Editor requested handoff
                if (g_stop_event && WaitForSingleObject(g_stop_event, 0) == WAIT_OBJECT_0) {
                    DestroyWindow(hwnd);
                    return 0;
                }

                // 2. Hot-reload oscap_config.json if modified on disk
                WIN32_FILE_ATTRIBUTE_DATA fad{};
                if (GetFileAttributesExA(g_config_path.c_str(), GetFileExInfoStandard, &fad)) {
                    if (CompareFileTime(&fad.ftLastWriteTime, &g_last_cfg_write) != 0) {
                        load_and_apply_config();
                    }
                }

                // 3. Auto-connect / reconnect if controller is not yet connected
                OscapTelemetry t{};
                oscap_get_telemetry(g_engine, &t);
                if (!t.connected) {
                    DWORD now = GetTickCount();
                    if ((now - g_last_connect_attempt) >= 2500) {
                        g_last_connect_attempt = now;
                        oscap_connect(g_engine, g_configured_port.c_str());
                    }
                }

                update_tray_tooltip();
            }
            return 0;

        case WM_DESTROY:
            KillTimer(hwnd, kTimerPollId);
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcA(hwnd, msg, wparam, lparam);
}

} // namespace

int WINAPI WinMain(HINSTANCE hInstance, HINSTANCE, LPSTR lpCmdLine, int) {
    g_single_instance_mutex = CreateMutexA(nullptr, TRUE, "Local\\OSCAP_Background_Daemon_Mutex");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        return 0; // Already running in tray
    }

    g_stop_event = CreateEventA(nullptr, TRUE, FALSE, "Local\\OSCAP_Stop_Daemon_Event");

    g_exe_dir = get_exe_directory();
    SetCurrentDirectoryA(g_exe_dir.c_str());
    g_config_path = g_exe_dir + "\\oscap_config.json";

    g_engine = oscap_create();
    load_and_apply_config();

    WNDCLASSA wc{};
    wc.lpfnWndProc = WindowProc;
    wc.hInstance = hInstance;
    wc.lpszClassName = "OscapDaemonHiddenWindow";
    RegisterClassA(&wc);

    g_hwnd = CreateWindowExA(
        0, wc.lpszClassName, "OSCAP Background Service",
        0, 0, 0, 0, 0, HWND_MESSAGE, nullptr, hInstance, nullptr
    );

    NOTIFYICONDATAA nid{};
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = kTrayIconId;
    nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    nid.uCallbackMessage = kWmTrayCallback;
    nid.hIcon = LoadIconA(nullptr, IDI_APPLICATION);
    std::strncpy(nid.szTip, "OSCAP Background Service", sizeof(nid.szTip) - 1);
    Shell_NotifyIconA(NIM_ADD, &nid);

    // Connect immediately on startup (sets Pico LED to Green Ready; GP22 starts sync)
    g_last_connect_attempt = GetTickCount();
    oscap_connect(g_engine, g_configured_port.c_str());

    // Optional "--autostart" command line flag to immediately start sync
    if (lpCmdLine && std::strstr(lpCmdLine, "--start") != nullptr) {
        oscap_start_sync(g_engine);
    }

    update_tray_tooltip();
    SetTimer(g_hwnd, kTimerPollId, 500, nullptr);

    bool running = true;
    while (running) {
        DWORD wait_res = g_stop_event
            ? MsgWaitForMultipleObjects(1, &g_stop_event, FALSE, INFINITE, QS_ALLINPUT)
            : (WAIT_OBJECT_0 + 1);

        if (g_stop_event && wait_res == WAIT_OBJECT_0) {
            if (g_hwnd) {
                DestroyWindow(g_hwnd);
            }
            running = false;
            break;
        }

        MSG msg{};
        while (PeekMessageA(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) {
                running = false;
                break;
            }
            TranslateMessage(&msg);
            DispatchMessageA(&msg);
        }
    }

    Shell_NotifyIconA(NIM_DELETE, &nid);

    if (g_engine) {
        oscap_stop_sync(g_engine);
        oscap_disconnect(g_engine);
        oscap_destroy(g_engine);
        g_engine = nullptr;
    }

    if (g_stop_event) CloseHandle(g_stop_event);
    if (g_single_instance_mutex) CloseHandle(g_single_instance_mutex);
    return 0;
}